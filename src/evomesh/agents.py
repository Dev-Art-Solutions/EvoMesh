from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from evomesh.bdi import ReflectiveBehavior
from evomesh.cognition import AgentBehavior, CycleContext, CycleOutcome, strip_reasoning
from evomesh.cognitive_services import (
    CognitiveModelService,
    CognitiveServiceType,
    ModelInvocationReason,
)
from evomesh.contracts import (
    AgentDefinition,
    AgentPhase,
    AgentRuntimeState,
    AgentStatus,
    Autonomy,
    Goal,
    GoalStatus,
    MemoryEpisode,
    Message,
    StepStatus,
    now_utc,
)
from evomesh.conversation import (
    ANSWERED,
    FAILED,
    ConversationBook,
    RequestLedger,
    is_ack,
)
from evomesh.coordination import (
    DELEGATED_GOAL_KIND,
    Performative,
    WorkItem,
    semantic_message,
)
from evomesh.events import Event, EventBus, EventType
from evomesh.goal_manager import TERMINAL_GOAL_STATUSES, GoalManager
from evomesh.memory import AgentMemory, MemoryBudget
from evomesh.messaging import MessageBus
from evomesh.models import ModelProvider, ModelUnavailableError
from evomesh.progress import ProgressTracker
from evomesh.rules import RuntimeEvent
from evomesh.storage import SQLiteRepository

# How a reply that is only a model failure starts (Environment ask_agent).
MODEL_ERROR_PREFIX = "Model error for "
logger = logging.getLogger(__name__)

MAX_INBOX_HISTORY = 6
# Turns of the human conversation an agent keeps (both sides).
MAX_CONVERSATION = 16
MAX_PENDING_EVENTS = 64
DELEGATED_GOAL_PRIORITY = 2

# How long a cycle can run before it counts as stuck rather than merely slow.
# The validate stage hands a multi-minute suite off to a background task and
# returns the same cycle (see INSTANT_VALIDATION in behaviors.py), so a
# healthy cycle -- evolution's included -- returns in well under a minute
# even while a real suite is still running. A cycle still in flight past this
# is not "a slow one", it is one caught on a blocking call nothing times out
# on its own -- exactly what left a hung mesh answering /ping for twenty
# minutes with no supervisor any the wiser.
STUCK_CYCLE_MULTIPLE = 3.0
STUCK_CYCLE_FLOOR = 600.0
# The shortest gap between two cycles an early wake (AgentRuntime.wake) may
# leave: a behavior that asks again every time still cannot spin the loop.
WAKE_MIN_GAP = 2.0

# `through_harness` in bdi.py substitutes this filler whenever a harness job's
# own answer was empty, so a human reading a status line never sees a bare
# blank. Right for status; wrong for a notify announcement -- a recurring
# goal whose whole point is that most cycles find nothing to say (see
# NewsAnalyzer's news-impact-analysis skill: "silence is correct") should not
# get a Telegram message every cycle just because this filler is non-empty.
_HARNESS_EMPTY_ANSWER = re.compile(r"^harness job \d+ found nothing to report$")


def _is_silent_outcome(summary: str) -> bool:
    """Whether a recurring goal's outcome is genuinely nothing to announce."""
    text = summary.strip()
    return not text or bool(_HARNESS_EMPTY_ANSWER.fullmatch(text))


def _apply_report_pattern(summary: str, pattern: str) -> str:
    """Keep only the lines of a goal's report that match its report_pattern.

    A skill can ask a model for a strict per-line format and tell it, in
    plain language, never to narrate what it just did -- but that is a
    request, not an enforcement. A model that ignores it (e.g. NewsAnalyzer
    reporting "appended this cycle's assessment to the scratch log as the
    Nth entry" instead of a headline-impact line) would otherwise reach the
    human verbatim. This is the deterministic backstop: anything that is not
    a line the goal's own pattern recognizes as its report format is dropped
    silently rather than announced.
    """
    try:
        # Case carries no meaning in any report_pattern this project ships
        # (bullish/bearish/neutral, low/medium/high) -- found live: 106 of
        # 106 "matched nothing" cycles for NewsAnalyzer, several of them a
        # well-formed report line dropped for nothing but "Bullish" where
        # the pattern wanted "bullish". A model capitalizing the first word
        # of a sentence is a formatting tic, not a sign it ignored the
        # format contract, and treating it as one meant every genuinely
        # good report from that model was silently thrown away forever.
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error:
        logger.warning("goal has an invalid report_pattern, skipping filter: %r", pattern)
        return summary
    kept = [
        normal
        for line in summary.splitlines()
        if compiled.fullmatch(normal := _normalize_report_line(line))
    ]
    return "\n".join(kept)


def _normalize_report_line(line: str) -> str:
    """A report line with the formatting tics a model adds taken back out.

    Found live 2026-09-25: 209 NewsAnalyzer cycles "matched nothing", and
    the well-formed signals among them (``EURUSD bearish (medium): "..." —
    a hike supports the dollar``) were dropped for an em dash where the
    pattern wants ``--``, or for a Markdown bullet or bold around the line.
    """
    line = line.strip()
    line = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", line)
    line = line.replace("**", "").replace("__", "")
    line = re.sub(r"\s+[—–]\s+", " -- ", line)
    return line.strip()


def _loose(name: str) -> str:
    """A name with case, spaces, hyphens and underscores taken out."""
    return re.sub(r"[\s_\-]+", "", name).lower()


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, AgentDefinition] = {}

    def register(self, definition: AgentDefinition) -> None:
        if definition.id in self._agents:
            raise ValueError(f"Agent id already registered: {definition.id}")
        if any(item.name.lower() == definition.name.lower() for item in self._agents.values()):
            raise ValueError(f"Agent name already registered: {definition.name}")
        self._agents[definition.id] = definition

    def all(self) -> list[AgentDefinition]:
        return list(self._agents.values())

    def get(self, agent_id_or_name: str) -> AgentDefinition:
        if agent_id_or_name in self._agents:
            return self._agents[agent_id_or_name]
        for agent in self._agents.values():
            if agent.name.lower() == agent_id_or_name.lower():
                return agent
        # "DataKeeper", "data-keeper", "data_keeper" all mean "Data Keeper":
        # found live, a Manager wrote the name without its space and the
        # lookup failed. Only taken when exactly one agent matches.
        wanted = _loose(agent_id_or_name)
        if wanted:
            loose = [agent for agent in self._agents.values() if _loose(agent.name) == wanted]
            if len(loose) == 1:
                return loose[0]
        raise KeyError(agent_id_or_name)

    def unregister(self, agent_id: str) -> None:
        self._agents.pop(agent_id, None)


@dataclass
class AgentRuntime:
    """One live agent: a reactive mailbox loop and a proactive goal cycle.

    Both loops share a lock. A small local model handling two concurrent
    requests for the same agent is how you get an agent that answers a chat
    message with half of its own deliberation, so they take turns.
    """

    definition: AgentDefinition
    provider: ModelProvider
    bus: MessageBus
    repository: SQLiteRepository
    memory: AgentMemory
    behavior: AgentBehavior = field(default_factory=ReflectiveBehavior)
    budget: MemoryBudget = field(default_factory=MemoryBudget)
    cycle_seconds: float = 60.0
    # Resolved once at start_agent(), same as cycle_seconds: a model swap or a
    # num_ctx change restarts the runtime, so re-resolving mid-life would only
    # ever return what this already holds.
    num_ctx: int | None = None
    cognitive: CognitiveModelService = field(default_factory=CognitiveModelService)
    events: EventBus = field(default_factory=EventBus)
    start_delay: float = 0.0
    services: Callable[[], dict[str, Any]] = dict
    world_context: Callable[[], str] = lambda: ""
    on_response: Callable[[Message], None] | None = None
    # Set from Environment.announce at start_agent() -- the same fan-out a
    # restart or a promotion already uses, so a goal's summary reaches every
    # channel listening for one (Telegram today, the control port's pull-based
    # /notifications for the desktop Control Center) without a second path.
    announce: Callable[[str], Awaitable[None]] | None = None
    # Environment.tell_human bound to this agent: the answer to a message the
    # human sent while the agent was busy goes out on its line.
    tell_human: Callable[..., Awaitable[None]] | None = None
    state: AgentRuntimeState = field(init=False)
    _tasks: list[asyncio.Task[None]] = field(default_factory=list, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
    _inbox: list[Message] = field(default_factory=list, init=False)
    _conversation: list[tuple[str, str]] = field(default_factory=list, init=False)
    # -inf is "never", and a runtime that never cycled is due at once. It was
    # 0.0, which on time.monotonic()'s own clock means "at boot": found
    # 2026-09-24 when CI (a VM up for under ten minutes) never gave a
    # cycle_seconds=600 agent its first cycle -- and the same would hold back
    # every agent on a machine that just booted (the NSSM service) until the
    # uptime passed its own interval.
    _last_cycle_started: float = field(default=-math.inf, init=False)
    _last_cycle_finished: float = field(default=0.0, init=False)
    _wake: asyncio.Event = field(default_factory=asyncio.Event, init=False)
    _progress: ProgressTracker = field(default_factory=ProgressTracker, init=False)
    # Events addressed to this agent since its last cycle, for its rules.
    _pending_events: deque[RuntimeEvent] = field(
        default_factory=lambda: deque(maxlen=MAX_PENDING_EVENTS), init=False
    )

    def __post_init__(self) -> None:
        self.state = AgentRuntimeState(
            agent_id=self.definition.id, name=self.definition.name, phase=AgentPhase.OFFLINE
        )

    # -- lifecycle ------------------------------------------------------

    async def start(self) -> None:
        self.state.phase = AgentPhase.STARTING
        self.definition.status = AgentStatus.ACTIVE
        self.definition.touch()
        await self.memory.ensure()
        await self.repository.save_agent(self.definition)
        self.bus.register(self.definition.id)
        for event_type in EventType:
            self.events.subscribe(
                event_type,
                self._collect_event,
                predicate=self._event_is_relevant,
            )
        self._tasks = [
            asyncio.create_task(self._message_loop(), name=f"agent:{self.definition.slug}:inbox"),
            asyncio.create_task(self._cycle_loop(), name=f"agent:{self.definition.slug}:cycle"),
        ]
        self.state.phase = AgentPhase.IDLE
        self._refresh_goal()

    async def stop(self, *, persist_status: bool = True) -> None:
        """Stop the loops. Only persist STOPPED when a human actually asked.

        A process shutdown is not a decision to disable the agent; persisting it
        as STOPPED is what made every agent come back dead after a restart.
        """
        if persist_status:
            self.definition.status = AgentStatus.STOPPED
            self.definition.touch()
        await self.repository.save_agent(self.definition)
        for event_type in EventType:
            self.events.unsubscribe(event_type, self._collect_event)
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._tasks = []
        self.state.phase = AgentPhase.OFFLINE
        self.state.goal = None

    def _collect_event(self, event: Event) -> None:
        """Keep an event addressed to this agent for its next cycle's rules.
        A rule matches ``value``: the goal the event is about, unless the
        event carries a value of its own."""
        if event.agent_id != self.definition.id or event.source in {"bdi", "rules"}:
            # What this agent's own reasoner published it already reacted to
            # within that cycle; feeding it back would re-fire it forever.
            return
        payload = {"value": event.goal_id or True, **event.payload, "source": event.source}
        kind = str(event.payload.get("type")) if event.type is EventType.RULE_EVENT else ""
        self._pending_events.append(RuntimeEvent(kind or event.type.value, payload))

    def _structure(self, goal: Goal) -> tuple[object, ...]:
        """The goal's structural progress: steps done across its intentions,
        children and conditions satisfied, delegated work closed."""
        mind = self.definition.mind
        steps_done = sum(
            step.status is StepStatus.DONE
            for intention in mind.intentions
            if intention.goal_id == goal.id
            for step in intention.steps
        )
        children_done = sum(
            1
            for child_id in goal.child_goal_ids
            for child in mind.goals
            if child.id == child_id and child.status is GoalStatus.DONE
        )
        return (steps_done, children_done, len(goal.artifacts), goal.progress)

    def _event_is_relevant(self, event: Event) -> bool:
        return (
            event.agent_id == self.definition.id
            and event.source not in {"bdi", "rules"}
        )

    # -- reactive path --------------------------------------------------

    async def _message_loop(self) -> None:
        while True:
            incoming = await self.bus.receive(self.definition.id)
            try:
                await self._handle(incoming)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # a bad message must not kill the agent
                logger.exception("Agent %s failed to handle a message", self.definition.name)
                self.state.last_error = str(exc)
                self.state.phase = AgentPhase.ERROR

    async def _handle(self, incoming: Message) -> None:
        self._inbox = [*self._inbox, incoming][-MAX_INBOX_HISTORY:]
        await self.events.publish(
            Event(
                EventType.HUMAN_FEEDBACK_RECEIVED
                if incoming.sender_id == "human"
                else EventType.MESSAGE_RECEIVED,
                source=incoming.sender_id,
                agent_id=self.definition.id,
                payload={"message_id": incoming.id},
            )
        )
        if incoming.type == "acl" and incoming.performative:
            if await self._handle_acl(incoming):
                return
        if incoming.metadata.get("broadcast") and incoming.sender_id != "human":
            # Ambient chatter informs the next cycle; it does not deserve a reply.
            return
        incoming = self._admit_request(incoming)
        async with self._lock:
            self.state.phase = AgentPhase.THINKING
            error = False
            try:
                response = await self.behavior.respond(self._context(), incoming)
            except (ModelUnavailableError, RuntimeError, ValueError) as exc:
                error = True
                response = (
                    f"{MODEL_ERROR_PREFIX}{self.definition.provider}:"
                    f"{self.definition.model_name}: {exc}"
                )
                self.state.last_error = str(exc)
            self.state.phase = AgentPhase.ERROR if error else AgentPhase.IDLE
        self._settle_request(incoming, response, error=error)
        if incoming.sender_id == "human":
            self._conversation = [
                *self._conversation,
                ("human", incoming.content),
                (self.definition.name, response),
            ][-MAX_CONVERSATION:]
            if (book := self._book()) is not None:
                book.record(
                    self.definition.slug,
                    self.definition.name,
                    response,
                    kind="ack" if is_ack(response) else "answer",
                    request=str(incoming.metadata.get("request_id") or ""),
                )
        if incoming.metadata.get("deferred") and self.tell_human is not None:
            # A message held while the agent was busy: whoever sent it is no
            # longer waiting on a reply mailbox, so the answer goes on its line.
            # (Already in the conversation, recorded just above.)
            await self.tell_human(response, record=False)
            return
        outgoing = Message(
            sender_id=self.definition.id,
            # A plain message replies to its sender's own mailbox -- but that
            # mailbox is also this agent's own _message_loop's, for a human
            # asking through the console. An agent asking another agent (see
            # harness_tools.tool_ask_agent) is a second listener on its own
            # mailbox at the same time (its _message_loop never stops), so a
            # bare reply-to-sender there would race the tool call for the
            # very reply it is waiting on. reply_to opts into a private,
            # one-shot mailbox nothing else is listening on instead.
            recipient_id=incoming.metadata.get("reply_to") or incoming.sender_id,
            conversation_id=incoming.conversation_id,
            correlation_id=incoming.id,
            content=response,
            metadata={"error": error},
        )
        await self.bus.send(outgoing)
        if self.on_response:
            self.on_response(outgoing)

    def _book(self) -> ConversationBook | None:
        book = self.services().get("conversations")
        return book if isinstance(book, ConversationBook) else None

    def _ledger(self) -> RequestLedger | None:
        ledger = self.services().get("requests")
        return ledger if isinstance(ledger, RequestLedger) else None

    def _admit_request(self, incoming: Message) -> Message:
        """Write a human's message, or another agent's question, down as a
        request before anything answers it -- and carry its id and the
        conversation's language with the message, so whatever answers it,
        however late, knows what it answers and in which language."""
        book, ledger = self._book(), self._ledger()
        metadata = dict(incoming.metadata)
        slug = self.definition.slug
        if incoming.sender_id == "human":
            if book is not None:
                if not metadata.get("deferred"):
                    book.record(slug, "human", incoming.content, kind="human")
                metadata.setdefault("language", book.language(slug))
            if ledger is not None and not metadata.get("request_id"):
                metadata["request_id"] = ledger.open(
                    agent_id=self.definition.id,
                    agent=self.definition.name,
                    asker="human",
                    text=incoming.content,
                ).id
        elif metadata.get("reply_to") and ledger is not None:
            registry = self.services().get("registry")
            try:
                # Only an agent's question is a request; the desk asking the
                # Manager to word a report is the Manager's own bookkeeping.
                asker = (
                    registry.get(incoming.sender_id).name
                    if isinstance(registry, AgentRegistry)
                    else incoming.sender_id
                )
            except KeyError:
                return incoming
            metadata["request_id"] = ledger.open(
                agent_id=self.definition.id,
                agent=self.definition.name,
                asker=asker,
                text=incoming.content,
                parent=str(metadata.get("parent_request") or ""),
            ).id
        if metadata == incoming.metadata:
            return incoming
        return incoming.model_copy(update={"metadata": metadata})

    def _settle_request(self, incoming: Message, response: str, *, error: bool) -> None:
        ledger = self._ledger()
        request_id = str(incoming.metadata.get("request_id") or "")
        if ledger is None or not request_id:
            return
        if error:
            ledger.close(request_id, FAILED, response)
        elif is_ack(response):
            ledger.progress(request_id, response)
        else:
            ledger.close(request_id, ANSWERED, response)

    async def _handle_acl(self, incoming: Message) -> bool:
        """Handle runtime coordination envelopes without language interpretation."""
        try:
            performative = Performative(incoming.performative or "")
        except ValueError:
            return False
        if performative is Performative.DELEGATE:
            try:
                item = WorkItem.model_validate(incoming.payload)
            except ValueError:
                reply, detail = Performative.REJECT, "invalid work item"
            else:
                missing = set(item.required_capabilities) - set(
                    self.definition.capabilities
                )
                if missing:
                    reply = Performative.REJECT
                    detail = "missing capabilities: " + ", ".join(sorted(missing))
                else:
                    reply, detail = await self._accept(item, incoming.sender_id)
            await self.bus.send(
                semantic_message(
                    reply,
                    sender_id=self.definition.id,
                    recipient_id=incoming.sender_id,
                    task_id=incoming.task_id or "",
                    goal_id=incoming.goal_id or "",
                    payload={"detail": detail},
                    content=detail,
                )
            )
            return True
        accept_proposal = getattr(self.behavior, "accept_proposal", None)
        if performative is Performative.PROPOSE and accept_proposal is not None:
            # An idea for the backlog, to the one agent that files them. The
            # answer is an ACCEPT, which the sender's own ACL handling absorbs
            # -- never a chat reply its respond() would try to answer.
            detail = accept_proposal(dict(incoming.payload), incoming.sender_id)
            if incoming.sender_id != "human":
                # A human's mailbox is the console's reply channel: an ACCEPT
                # left there would be read as the answer to its next question.
                await self.bus.send(
                    semantic_message(
                        Performative.ACCEPT,
                        sender_id=self.definition.id,
                        recipient_id=incoming.sender_id,
                        task_id=incoming.task_id or "",
                        payload={"detail": detail},
                        content=detail,
                    )
                )
            self.wake()
            return True
        if performative in {
            Performative.ACCEPT,
            Performative.REJECT,
            Performative.RESULT,
            Performative.FAILURE,
            Performative.HELP_REQUEST,
            Performative.INFORM,
        }:
            if performative in {
                Performative.RESULT,
                Performative.FAILURE,
                Performative.HELP_REQUEST,
            }:
                self.wake()
            return True
        return False

    async def _accept(self, item: WorkItem, requester_id: str) -> tuple[Performative, str]:
        """One goal per WorkItem, ever, and never an acceptance without it.

        The ledger entry and the agent holding the new goal are written in one
        transaction (``accept_work``): a replayed DELEGATE after the child
        finished and its goal was pruned finds the entry and runs nothing, and
        a crash or a failed write leaves neither, so the replay recovers the
        work instead of being refused as a duplicate of something lost. A real
        new attempt arrives as a new WorkItem id.

        Until storage decides, the goal exists only on a scratch copy of the
        mind, and admission holds the agent's lock: no cycle can run it and no
        other save of this agent can persist it, so a duplicate or a failed
        write never becomes work, not even for a moment. The goal joins the
        live mind only once committed."""
        marker = f"delegation.accepted:{self.definition.id}:{item.id}"
        async with self._lock:
            mind = self.definition.mind
            if any(goal.parameters.get("work_item_id") == item.id for goal in mind.goals):
                return Performative.ACCEPT, "already accepted"
            goal = self._staged_goal(item, requester_id)

            def render() -> str:
                staged = self.definition.model_copy(deep=True)
                staged.mind.adopt_goal(goal.model_copy(deep=True))
                return staged.model_dump_json()

            commit = asyncio.ensure_future(
                self.repository.accept_work(
                    marker,
                    {"requester": requester_id, "goal_id": goal.id},
                    self.definition.id,
                    render,
                )
            )
            try:
                # Shielded: cancelling admission must not cancel a transaction
                # whose outcome would then be a guess.
                first = await asyncio.shield(commit)
            except asyncio.CancelledError:
                commit.add_done_callback(lambda done: self._install_committed(done, goal))
                raise
            except Exception as exc:  # noqa: BLE001 - reported to the requester instead
                logger.warning("could not record accepting work %s: %s", item.id, exc)
                return Performative.REJECT, f"could not record the acceptance: {exc}"[:300]
            if not first:
                recovered = await self._recover_admission(item, goal)
                if recovered is None:
                    return Performative.ACCEPT, "already accepted"
                if isinstance(recovered, str):
                    logger.warning("accepted work %s cannot be recovered: %s", item.id, recovered)
                    return Performative.REJECT, recovered
                goal = recovered
            mind.adopt_goal(goal)
            # Any save of this agent that landed while the transaction waited
            # was written without the goal; this one puts it back.
            await self.repository.save_agent(self.definition)
        await self._announce_admitted(goal, item)
        return Performative.ACCEPT, "accepted"

    async def _announce_admitted(self, goal: Goal, item: WorkItem) -> None:
        """A goal that just joined the mind: new work to run -- or, for a
        recovered one whose execution had already ended, that ending, so the
        parent is settled from the existing result instead of a second run."""
        if goal.status is GoalStatus.DONE:
            event = Event(
                EventType.GOAL_COMPLETED,
                source="delegation",
                agent_id=self.definition.id,
                goal_id=goal.id,
                payload={"summary": "recovered: the child had already completed"},
            )
        elif goal.status is GoalStatus.FAILED:
            event = Event(
                EventType.TASK_FAILED,
                source="delegation",
                agent_id=self.definition.id,
                goal_id=goal.id,
                payload={"reason": goal.last_error or "the child had already failed"},
            )
        else:
            event = Event(
                EventType.GOAL_CREATED,
                source="delegation",
                agent_id=self.definition.id,
                goal_id=goal.id,
                payload={"work_item_id": item.id, "kind": goal.kind},
            )
        await self.events.publish(event)
        self.wake()

    async def _recover_admission(self, item: WorkItem, staged: Goal) -> Goal | str | None:
        """The ledger says accepted, but no goal in this mind holds the work.

        ``None``: nothing to recover -- the parent already has its result, or
        the work is not typed delegation to this agent (a duplicate, refused).
        A goal: the one the acceptance recorded, rebuilt with its original id
        and occurrence, so the typed execution it already has is resumed --
        cursor, receipts and spent budget included -- or, if that execution
        ended, its ending is replayed rather than the work. A string: the
        records cannot say what is safe, so a human reconciles it; a waiting
        parent alone never authorizes a new run."""
        row = await self.repository.load_procedure_operation(f"delegate:{item.id}")
        if row is None:
            return None
        record = json.loads(row[1])
        child = record.get("child") or {}
        if record.get("state") != "waiting" or child.get("assignee") != self.definition.id:
            return None
        marker = await self.repository.load_state(
            f"delegation.accepted:{self.definition.id}:{item.id}"
        )
        original = str(marker.get("goal_id") or "") if isinstance(marker, dict) else ""
        if not original:
            return (
                f"work {item.id} was accepted but its goal is gone and the acceptance "
                "does not say which goal it was; it needs a human to reconcile"
            )
        executions = [
            json.loads(payload)
            for _, payload in await self.repository.list_procedure_executions()
        ]
        mine = [
            execution
            for execution in executions
            if execution.get("agent_id") == self.definition.id
            and execution.get("goal_id") == original
        ]
        goal = staged.model_copy(update={"id": original})
        if not mine:
            return goal  # accepted, never started: the same goal, from the start
        latest = mine[-1]
        occurrence = str(latest.get("occurrence_id") or "")
        goal.occurrence = int(occurrence.rsplit("#", 1)[1]) if "#" in occurrence else 0
        status = str(latest.get("status") or "")
        if status == "completed":
            goal.status = GoalStatus.DONE
        elif status in {"failed", "cancelled"}:
            goal.status = GoalStatus.FAILED
            goal.last_error = f"{status}: {latest.get('status_reason') or ''}".strip(": ")
        return goal

    def _install_committed(self, commit: asyncio.Future[bool], goal: Goal) -> None:
        """Admission was cancelled while its transaction ran on: install the
        goal if -- and only if -- the transaction committed it."""
        if commit.cancelled() or commit.exception() is not None or not commit.result():
            return
        self.definition.mind.adopt_goal(goal)

    def _staged_goal(self, item: WorkItem, requester_id: str) -> Goal:
        """The goal a WorkItem becomes, built on a scratch copy of the mind so
        creating it changes nothing anyone else can see."""
        scratch = self.definition.mind.model_copy(deep=True)
        return scratch.add_goal(
            item.objective,
            kind=DELEGATED_GOAL_KIND,
            parameters={
                "work_item_id": item.id,
                "work_type": item.type,
                "requester_id": requester_id,
                "inputs": dict(item.inputs),
                # Loop and depth guards travel with the work so a typed child
                # can delegate further only inside the root's envelope.
                "causation_chain": list(item.causation_chain),
                "delegation_depth": item.delegation_depth,
            },
            owner_agent_id=self.definition.id,
            requested_by=requester_id,
            # Ahead of a standing goal (3): someone is waiting on this, and a
            # recurring goal that is always runnable would otherwise starve it.
            priority=DELEGATED_GOAL_PRIORITY,
        )

    # -- proactive path -------------------------------------------------

    async def _cycle_loop(self) -> None:
        # Stagger the first tick so a mesh of agents does not stampede one
        # small model on boot, but still run immediately rather than sleeping
        # a full interval before the agent ever touches its goal.
        await asyncio.sleep(self.start_delay)
        while True:
            # A manual /cycle counts as this tick's work, so re-check rather than
            # firing a second deliberation the moment the sleep ends.
            if self._due_in() <= 0:
                try:
                    await self.run_cycle()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # one bad cycle must not end the agent's life
                    logger.exception("Cycle failed for %s", self.definition.name)
                    self.state.last_error = str(exc)
                    self.state.phase = AgentPhase.ERROR
            await self._nap(max(0.5, min(self._due_in(), self.cycle_seconds)))

    def wake(self) -> None:
        """Run the next cycle now rather than at the end of this interval.

        For work that just stopped waiting: a harness job or a validation run
        finishing, or a cycle whose next step waits on nothing. Found
        2026-09-24: generation 1382's edit took 37 seconds and the generation
        fourteen minutes, most of it five stages each waiting out a 120-second
        interval for work that had already finished. Still one cycle at a
        time, never sooner than WAKE_MIN_GAP after the last one started.
        """
        self._wake.set()

    async def _nap(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except TimeoutError:
            return
        self._wake.clear()
        since = time.monotonic() - self._last_cycle_started
        if since < WAKE_MIN_GAP:
            await asyncio.sleep(WAKE_MIN_GAP - since)
        # Due now: the loop's own _due_in() check is what runs the cycle.
        self._last_cycle_started = time.monotonic() - max(1.0, self.cycle_seconds)

    def _due_in(self) -> float:
        return self._last_cycle_started + max(1.0, self.cycle_seconds) - time.monotonic()

    async def run_cycle(self) -> CycleOutcome:
        self._last_cycle_started = time.monotonic()
        try:
            if self.definition.autonomy is Autonomy.REACTIVE and not self._has_assigned_goal():
                self._refresh_goal()
                return CycleOutcome.idle("Reactive agent: cycles only when messaged.")
            async with self._lock:
                goal = self.definition.mind.next_goal()
                self.state.phase = AgentPhase.THINKING
                context = self._context()
                context.events = tuple(self._pending_events)
                self._pending_events.clear()
                outcome = await self.behavior.cycle(context)
                await self._apply(outcome, goal)
                if outcome.again:
                    self.wake()
                return outcome
        finally:
            # Recorded even on a raised exception: an agent that failed its
            # cycle came back and is not the mesh this exists to catch --
            # only one still inside behavior.cycle() past all reason is.
            self._last_cycle_finished = time.monotonic()

    def stuck_for(self) -> float | None:
        """Seconds a cycle has been running past its own budget, or None if healthy."""
        if self._last_cycle_started <= self._last_cycle_finished:
            return None
        running_for = time.monotonic() - self._last_cycle_started
        threshold = max(STUCK_CYCLE_FLOOR, self.cycle_seconds * STUCK_CYCLE_MULTIPLE)
        return running_for if running_for > threshold else None

    async def _apply(self, outcome: CycleOutcome, goal: Goal | None) -> None:
        if goal is not None and goal.status in TERMINAL_GOAL_STATUSES and not outcome.goal_done:
            # Closed while this cycle was running (a human's /goal drop or
            # done during a minute-long model call): the cycle's result must
            # not reopen it. Found live: a dropped goal came back ACTIVE.
            goal = None
        worked_before = (bool(goal.notes) or outcome.evidence_backed) if goal else False
        self.state.cycles += 1
        self.state.last_cycle_at = now_utc()
        self.state.last_outcome = outcome.summary
        self.state.phase = outcome.phase
        self.state.last_error = outcome.error
        if goal is not None:
            manager = GoalManager(self.definition.mind)
            if outcome.error:
                manager.record_failure(goal, outcome.error)
                await self.events.publish(
                    Event(
                        EventType.TASK_FAILED,
                        source=self.behavior.name,
                        agent_id=self.definition.id,
                        goal_id=goal.id,
                        payload={"reason": outcome.error},
                    )
                )
            elif outcome.worked:
                manager.activate(goal)
                goal.last_error = None
            progress = self._progress.observe(goal, outcome, self._structure(goal))
            if progress.stalled:
                manager.mark_stalled(goal, progress.reason)
                # Counting restarts after the pause, so the same goal can be
                # recognised as stalled again rather than never again.
                self._progress.clear(goal.id)
                await self.events.publish(
                    Event(
                        EventType.AGENT_STALLED,
                        source="progress_tracker",
                        agent_id=self.definition.id,
                        goal_id=goal.id,
                        payload={
                            "reason": progress.reason,
                            "error": outcome.error or "",
                            "signature": progress.signature,
                            "repeats": progress.repeats,
                        },
                    )
                )
            if outcome.step:
                # Intentions belong to the BDI reasoner; recording one here
                # would drop the agent's commitment on every single cycle.
                goal.note(outcome.step)
            if outcome.goal_done and goal.recurring:
                manager.complete(goal)
            if outcome.goal_done and not goal.recurring:
                if worked_before:
                    changes = manager.complete(goal)
                    self._progress.clear(goal.id)
                    for change in changes:
                        # complete() refreshes the mind itself, so the
                        # environment's handler would find nothing left to
                        # unblock: the dependants' event is dispatched here.
                        if (
                            change.before is GoalStatus.BLOCKED
                            and change.after is GoalStatus.RUNNABLE
                            and goal.id in change.goal.dependency_goal_ids
                        ):
                            await self.events.publish(
                                Event(
                                    EventType.GOAL_UNBLOCKED,
                                    source="goal_manager",
                                    agent_id=self.definition.id,
                                    goal_id=change.goal.id,
                                    payload={"dependency_goal_id": goal.id},
                                )
                            )
                    intention = next(
                        (
                            item
                            for item in reversed(self.definition.mind.intentions)
                            if item.goal_id == goal.id
                        ),
                        None,
                    )
                    await self.events.publish(
                        Event(
                            EventType.GOAL_COMPLETED,
                            source=self.behavior.name,
                            agent_id=self.definition.id,
                            goal_id=goal.id,
                            payload={
                                "model_calls": sum(
                                    call.goal_id == goal.id
                                    for call in self.cognitive.metrics.records
                                ),
                                "plan": intention.plan if intention else "",
                                "summary": outcome.summary,
                            },
                        )
                    )
                else:
                    # Small models rubber-stamp DONE the first time they read a
                    # goal. Make one show its work twice before the goal closes.
                    goal.note("claimed complete on the first cycle; re-checking")
            if goal.notify and self.announce:
                # A one-shot goal's first goal_done is the rubber stamp above,
                # not a real finish -- only a genuine completion (or any
                # completion of a recurring goal, which has no such stamp) is
                # worth reporting as done rather than as one more step.
                genuinely_done = outcome.goal_done and (goal.recurring or worked_before)
                # A goal whose skill says "silence is the correct, common
                # outcome" (news-impact-analysis, news-triage, ...) means it
                # literally: a recurring cycle that found nothing to say
                # should send nothing, not a "found nothing to report" filler
                # every single cycle forever.
                summary = outcome.summary
                # Only worth running -- and only meaningful to run -- on the
                # cycle that actually finished. Every earlier cycle's summary
                # is mid-plan chatter ("called news_fetch", "still reading
                # headline 3 of 8"), never the report itself, so filtering it
                # here only ever produced empty and _sanitize_report's extra
                # model call was spent for nothing on every single tick a
                # cron goal was in progress -- found live: NewsAnalyzer,
                # which runs 3-4 cycles per cron window before finishing,
                # paying for the sanitizer 3-4 times as often as it needed to.
                if genuinely_done and goal.recurring and goal.report_pattern:
                    filtered = _apply_report_pattern(summary, goal.report_pattern)
                    if not filtered.strip() and not _is_silent_outcome(summary):
                        # The regex found nothing to keep, but the model did
                        # not report genuine silence either -- it said
                        # something, just not shaped the way the pattern
                        # wants (mixed narration, wrapped lines, drifted
                        # punctuation). Ask the model to pull its own report
                        # back out, then re-apply the same regex to whatever
                        # it returns -- never trust that pass unfiltered.
                        try:
                            distilled = await self._sanitize_report(
                                summary, goal.report_pattern
                            )
                        except (ModelUnavailableError, RuntimeError, ValueError):
                            logger.exception(
                                "%s: report sanitizer call failed, staying silent",
                                self.definition.name,
                            )
                            distilled = ""
                        filtered = _apply_report_pattern(distilled, goal.report_pattern)
                    if not filtered.strip() and summary.strip():
                        # A human who never sees this agent announce anything
                        # has no way to tell "it never found anything" from
                        # "the pattern is silently eating everything it
                        # finds" -- this is the one place that distinction is
                        # still knowable, so it goes to the log even though
                        # it never reaches chat.
                        logger.info(
                            "%s: report_pattern %r matched nothing in this cycle's "
                            "raw answer, staying silent -- raw answer was: %r",
                            self.definition.name,
                            goal.report_pattern,
                            summary,
                        )
                    summary = filtered
                silent = goal.recurring and _is_silent_outcome(summary)
                if genuinely_done and not silent and goal.recurring:
                    # The journal a human asks for "your last 10 analyses"
                    # (/reports, the recent_reports tool): exactly what was
                    # announced, written by code, not recalled by the model.
                    try:
                        await asyncio.to_thread(
                            self.memory.reports.append, summary, goal=goal.description
                        )
                    except OSError:
                        logger.warning(
                            "%s: could not write reports.md", self.definition.name, exc_info=True
                        )
                if genuinely_done and not silent:
                    # A recurring goal "finishes" every cycle by design, so
                    # re-quoting its whole description (often a paragraph,
                    # e.g. NewsAnalyzer's) ahead of the actual answer on every
                    # single notification is pure noise repeated forever --
                    # the human already knows what their standing goal is.
                    # Only a genuine one-shot completion is worth naming.
                    await self.announce(
                        f"{self.definition.name}: {summary}"
                        if goal.recurring
                        else f'{self.definition.name} finished "{goal.description}": '
                        f"{outcome.summary}"
                    )
                elif outcome.error:
                    await self.announce(
                        f'{self.definition.name} hit an error on "{goal.description}": '
                        f"{outcome.error}"
                    )
                elif outcome.step:
                    # Mid-flight chatter ("harness job N is looking into...",
                    # "still working") is mechanics, not the answer a human
                    # asked a recurring goal to produce -- worth having in the
                    # logs, not worth interrupting someone over. Only the
                    # goal's actual finish (or an error) reaches announce().
                    logger.info(
                        '%s progress on "%s": %s',
                        self.definition.name,
                        goal.description,
                        outcome.step,
                    )
        if outcome.fact:
            # Beliefs come from perception; a cycle's takeaway is durable memory.
            # Writing it into the belief base too stacks a keyless near-duplicate
            # beside the structured belief the behavior already perceives.
            await self.memory.remember(outcome.fact, source=self.behavior.name)
        self.definition.mind.record_episode(
            MemoryEpisode(
                kind="cycle",
                summary=outcome.summary,
                goal_id=goal.id if goal else "",
                agent_id=self.definition.id,
                outcome=(
                    "failed"
                    if outcome.error
                    else "completed" if outcome.goal_done else "progress"
                ),
                metadata={"step": outcome.step, "worked": outcome.worked},
            )
        )
        await self._write_context(outcome, goal)
        await self.memory.compact(self._summarize)
        self.definition.touch()
        await self.repository.save_agent(self.definition)
        self._refresh_goal()

    async def _write_context(self, outcome: CycleOutcome, goal: Goal | None) -> None:
        mind = self.definition.mind
        remaining = [
            f"- [{item.priority}] {item.description} ({item.status})"
            for item in mind.open_goals()
        ]
        beliefs = [
            f"- {item.key}: {item.statement}"
            for item in sorted(mind.beliefs, key=lambda item: item.updated_at)[-10:]
        ]
        intention = mind.current_intention()
        await self.memory.write_context(
            {
                "Current goal": goal.description if goal else "none",
                "Committed plan": (
                    f"{intention.plan} ({intention.cursor}/{len(intention.steps)} done)\n"
                    f"{intention.render()}"
                    if intention
                    else "none"
                ),
                "Beliefs": "\n".join(beliefs) or "none",
                "Last cycle": outcome.summary,
                "Next step": outcome.step or "decide on the next step",
                "Open goals": "\n".join(remaining) or "none",
                "Recent inbox": "\n".join(
                    f"- {item.sender_id}: {' '.join(item.content.split())[:200]}"
                    for item in self._inbox[-3:]
                ),
                "Status": self.state.describe(),
            }
        )

    async def _sanitize_report(self, raw: str, report_pattern: str) -> str:
        """LLM fallback for when a regex line-filter finds nothing to keep.

        _apply_report_pattern() is the cheap, deterministic filter and stays
        the first line of defense, but it only ever keeps a line that already
        matches the goal's report_pattern exactly -- a model that runs its
        report and its narration together on one line, wraps a "why" clause
        across two lines, or drifts slightly off the punctuation the pattern
        expects (an em dash for "--", a smart quote) leaves every line
        rejected and the regex filter alone would announce silence even
        though the model actually found something to say. This asks the same
        model, in a fresh call with no goal/tool context to narrate about, to
        pull just the report out of its own raw answer -- then the raw regex
        filter still runs on *that* output before anything is announced, so
        this step only ever narrows what gets sent, never bypasses the format
        contract.
        """
        # Rewrite, not extract. Found live 2026-09-25: NewsAnalyzer's reports
        # came as Markdown blocks ("Instrument: GOLD / Direction: Bearish /
        # Confidence: Medium"), so "extract the lines that already match"
        # found none, every cycle, and real signals never reached a human.
        # The regex still filters whatever comes back.
        goal = self.definition.mind.next_goal()
        raw = await self.cognitive.generate(
            self.provider,
            "The TEXT below is an agent's report. Rewrite each item it says it is "
            "REPORTING as exactly one line matching FORMAT. Leave out anything it "
            "held back, skipped, rated below its bar, or had already reported, and "
            "never add an item the TEXT does not contain. Output only those lines, "
            "no introduction.\n\n"
            f"FORMAT (regex): {report_pattern}\n\n"
            f"TEXT:\n{raw}\n\n"
            "If TEXT reports nothing, output nothing.",
            service=CognitiveServiceType.FORMAT_REPORT,
            reason=ModelInvocationReason.DETERMINISTIC_FORMAT_REJECTED,
            provider_name=self.definition.provider,
            agent_id=self.definition.id,
            goal_id=goal.id if goal else "",
            system=(
                "You are a strict reformatter, not an assistant. You never explain, "
                "apologize, or add commentary -- you output only report lines in the "
                "given format, or nothing at all."
            ),
            model=self.definition.model_name,
            num_ctx=self.num_ctx,
        )
        return strip_reasoning(raw)

    async def _summarize(self, text: str) -> str:
        goal = self.definition.mind.next_goal()
        raw = await self.cognitive.generate(
            self.provider,
            f"Compress these notes into at most 5 short bullet facts. Keep only what is "
            f"still true and useful.\n\n{text}",
            service=CognitiveServiceType.SUMMARIZE_MEMORY,
            reason=ModelInvocationReason.MEMORY_BUDGET_EXCEEDED,
            provider_name=self.definition.provider,
            agent_id=self.definition.id,
            goal_id=goal.id if goal else "",
            system="You compress an agent's long-term memory. Output bullets only.",
            model=self.definition.model_name,
            num_ctx=self.num_ctx,
        )
        return strip_reasoning(raw)

    # -- helpers --------------------------------------------------------

    def _context(self) -> CycleContext:
        return CycleContext(
            definition=self.definition,
            provider=self.provider,
            memory=self.memory,
            budget=self.budget,
            world=self.world_context(),
            inbox=list(self._inbox),
            conversation=self._conversation_turns(),
            services=self.services(),
            work=self._work_summary(),
            num_ctx=self.num_ctx,
            cognitive=self.cognitive,
        )

    def _conversation_turns(self) -> list[tuple[str, str]]:
        """The conversation from disk when there is a book -- dated, with the
        late answers and notes the agent sent in between, and surviving a
        restart -- else what this runtime heard itself. A human message being
        answered right now is the question, not history, so a trailing one
        is left out."""
        book = self._book()
        if book is None:
            return list(self._conversation)
        turns = book.turns(self.definition.slug, MAX_CONVERSATION + 1)
        if turns and turns[-1].kind == "human":
            turns = turns[:-1]
        return book.render(turns[-MAX_CONVERSATION:])

    def _work_summary(self) -> str:
        """What this agent is doing right now, in the runtime's own words.

        A human who asks "what are you working on?" is asking about the live
        loop, not about what the model remembers, so the answer is assembled
        from state the runtime owns and only phrased by the model.
        """
        lines = [f"phase: {self.state.phase}", f"cycles completed: {self.state.cycles}"]
        if goal := self.definition.mind.next_goal():
            lines.append(f"goal in hand: {goal.description}")
        intention = self.definition.mind.current_intention()
        if intention is not None and (step := intention.current) is not None:
            lines.append(f"step in hand: {step.description}")
        if self.state.last_outcome:
            lines.append(f"last finished step: {self.state.last_outcome}")
        if self.state.last_error:
            lines.append(f"last error: {self.state.last_error}")
        if self.definition.autonomy is Autonomy.CYCLIC:
            # max() before round(): before its first cycle _due_in() is -inf,
            # and round(-inf) raises -- inside the reply path of every message.
            lines.append(f"next cycle in about {round(max(0.0, self._due_in()))}s")
        return "\n".join(lines)

    def _has_assigned_goal(self) -> bool:
        # A reactive agent waits for messages, but a goal someone else handed
        # it (assign_task, a delegation, /goal add) is a request too. Found
        # live: Manager assigned the Marketing Auditor an audit that sat
        # runnable with zero cycles. Its own standing goal still never runs.
        goal = self.definition.mind.next_goal()
        return goal is not None and goal.requested_by not in (None, self.definition.id)

    def _refresh_goal(self) -> None:
        goal = self.definition.mind.next_goal()
        self.state.goal = goal.description if goal else None


SYSTEM_AGENTS: tuple[tuple[str, str, str, str, Autonomy], ...] = (
    (
        "architect",
        "Agent Architect",
        "Turn a human's description into a working agent definition in one pass.",
        "Produce a complete agent definition from whatever the human already said, "
        "asking at most one question.",
        Autonomy.REACTIVE,
    ),
    (
        "guardian",
        "Guardian",
        "Validate definitions, permissions, and environment health.",
        "Keep a current picture of mesh health and report anything degraded.",
        Autonomy.CYCLIC,
    ),
    (
        "evaluator",
        "Evaluator",
        "Run deterministic checks and scenario evaluations.",
        "Report the validation verdict of the newest candidate generation.",
        Autonomy.CYCLIC,
    ),
    (
        "evolver",
        "Environment Evolver",
        "Create and validate isolated candidate generations.",
        "Improve EvoMesh by one validated candidate generation at a time.",
        Autonomy.CYCLIC,
    ),
    (
        "ideas",
        "Idea Scout",
        "Propose improvements for a human to approve; the only agent that adds to "
        "the improvement backlog.",
        "Keep a steady supply of vetted ideas in ideas.md and move each one a human "
        "approves to improvements.md.",
        Autonomy.CYCLIC,
    ),
)

SYSTEM_CAPABILITIES: dict[str, list[str]] = {
    "architect": ["design.architecture", "work.decompose", "agent.define"],
    "guardian": ["runtime.observe", "improvement.propose", "health.verify"],
    "evaluator": ["diff.review", "acceptance.verify", "tests.run", "validation.report"],
    "evolver": ["improvement.coordinate", "code.read", "code.edit", "tests.write"],
    "ideas": ["idea.propose", "code.read"],
}


def system_agent_definitions(
    provider: str,
    model: str,
    overrides: dict[str, tuple[str, str, int | None]] | None = None,
) -> list[AgentDefinition]:
    """Bootstrap the built-in agents, each already carrying its standing goal.

    The goal is seeded here rather than left for a human to type, because an
    agent with no goal has nothing to do on its first cycle -- which is how the
    Evolver ended up never starting.
    """
    overrides = overrides or {}
    definitions: list[AgentDefinition] = []
    for agent_id, name, purpose, goal, autonomy in SYSTEM_AGENTS:
        chosen = overrides.get(agent_id, (provider, model, None))
        definition = AgentDefinition(
            id=agent_id,
            name=name,
            type="system",
            created_by="bootstrap",
            identity=name,
            purpose=purpose,
            provider=chosen[0],
            model_name=chosen[1],
            num_ctx=chosen[2],
            autonomy=autonomy,
            capabilities=SYSTEM_CAPABILITIES[agent_id],
            status=AgentStatus.ACTIVE,
        )
        definition.mind.add_goal(goal, priority=3, recurring=True)
        definitions.append(definition)
    return definitions
