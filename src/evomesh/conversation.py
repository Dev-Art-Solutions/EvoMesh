"""What a human and an agent said to each other, and what was asked of whom.

Two records, both plain files a human can read while the mesh runs (rule 18):

- ``workspace/agents/<slug>/conversation.jsonl`` -- every turn on an agent's
  line: the human's message, the agent's answer, the "I'm on it" it sent
  first, the late answer that followed, a progress note. Kept across
  restarts, so an agent asked "what happened?" can read what it said.
- ``workspace/requests.jsonl`` -- every request: a human's to any agent, and
  every question or task one agent passed to another, with its progress and
  how it ended. Append-only events; the state is their fold.

Found live 2026-12-05 on the Manager's bot: an audit was done and stored six
minutes after the human asked, and for two hours the Manager and two agents
said it was not. The answer had reached the human -- but nowhere the Manager
could see it. Its conversation held only "Still working on that", it lived in
memory and died with every restart, and nothing recorded who had been asked
what. Both files exist so that the next answer starts from what happened.

The conversation's language is the human's: detected from what they write,
changed only by them writing in another one. Every line the mesh itself sends
on a conversation (acknowledgements, late-answer headers, failures) is said in
it, from the phrase table below -- never translated by a model.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

CONVERSATION_FILE = "conversation.jsonl"
REQUESTS_FILE = "requests.jsonl"
# Turns kept in memory per agent (and read back from disk at first use).
KEEP_TURNS = 200
# Past this, a late answer always says which request it answers.
LATE_CONTEXT_AFTER = timedelta(minutes=30)
KEEP_REQUESTS = 1000
DEFAULT_LANGUAGE = "en"
LANGUAGE_NAMES = {"en": "English", "bg": "Bulgarian", "ru": "Russian"}

_URL = re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)
_CYRILLIC = re.compile(r"[Ѐ-ӿ]")
_LATIN = re.compile(r"[A-Za-z]")
# Letters Russian has and Bulgarian does not.
_RUSSIAN_ONLY = re.compile(r"[ыэёЫЭЁ]")
MIN_LETTERS = 3


def detect_language(text: str) -> str | None:
    """The language a human wrote in, or None when the text cannot say (a bare
    link, "ok", a number) -- None never changes the conversation's language."""
    words = _URL.sub(" ", text)
    if words.lstrip().startswith("/"):
        return None  # a console command is not a choice of language
    if len(_CYRILLIC.findall(words)) + len(_LATIN.findall(words)) < MIN_LETTERS:
        return None
    tokens = words.split()
    cyrillic = sum(1 for token in tokens if _CYRILLIC.search(token))
    latin = sum(1 for token in tokens if _LATIN.search(token) and not _CYRILLIC.search(token))
    # Words, not letters, and Cyrillic counts double: a Bulgarian writes
    # "Провери пак в data collector", naming English things in a Bulgarian
    # sentence; an English speaker almost never does the reverse.
    if cyrillic and cyrillic * 2 >= latin:
        return "ru" if _RUSSIAN_ONLY.search(words) else "bg"
    return "en" if latin else None


def language_rule(language: str) -> str:
    """The instruction every answer to a human gets: one language, theirs."""
    name = LANGUAGE_NAMES.get(language, LANGUAGE_NAMES[DEFAULT_LANGUAGE])
    return (
        f"Answer in {name} -- the language of this conversation. Only the human "
        "changes it, by writing in another language; never switch on your own, "
        "even when a tool, a web page or another agent answered in a different one "
        "(translate what they said)."
    )


# -- what the mesh itself says on a conversation ------------------------------

PHRASES: dict[str, dict[str, str]] = {
    # The English lines are the ones the mesh always said, kept word for word --
    # except the acknowledgement: "Still working on that" was the first thing a
    # human heard about a request, before any work had been said to start.
    "ack": {
        "en": "On it -- checking now. I will send the answer here as soon as I have it.",
        "bg": "Започвам. Проверявам и ще ти пиша тук веднага щом имам отговор.",
    },
    "busy": {
        "en": "Still working on: {label}{elapsed}. I will send the answer here as soon as "
        "it is done; ask me again after that.",
        "bg": "Още работя по: {label}{elapsed}. Ще ти пиша тук, щом приключа.",
    },
    "busy_queued": {
        "en": "Still working on: {label}{elapsed}. Your new message is next: I will "
        "answer it here right after that.",
        "bg": "Още работя по: {label}{elapsed}. Новото ти съобщение е следващото -- "
        "ще ти отговоря тук веднага след това.",
    },
    "elapsed": {"en": " ({minutes} min so far, step {steps})", "bg": " ({minutes} мин досега)"},
    "late_header": {
        "en": "About what you asked {when} (“{question}”):",
        "bg": "По въпроса ти от {when} („{question}“):",
    },
    "relay_header": {
        "en": "{agent}, on what I asked it {when} for you (“{question}”):",
        "bg": "{agent} отговори на това, което го попитах {when} заради теб "
        "(„{question}“):",
    },
    "relay_plain": {
        "en": "{agent}, on what I asked it earlier:",
        "bg": "{agent} отговори на това, което го попитах:",
    },
    "no_answer": {
        "en": "it ended without an answer -- ask it again",
        "bg": "приключи, без да върне отговор. Питай ме пак и ще го възложа отново.",
    },
    "not_finished": {
        "en": "That did not finish ({outcome}): {detail}",
        "bg": "Не успях да довърша това ({outcome}): {detail}",
    },
    "agent_not_finished": {
        "en": "it did not finish ({outcome}): {detail}",
        "bg": "не успя да довърши ({outcome}): {detail}",
    },
    "timed_out": {
        "en": "Timed out waiting for {agent}.",
        "bg": "{agent} не отговори навреме. Ще ти пиша, щом отговори.",
    },
    "task_done": {"en": "{agent} finished: {request}", "bg": "{agent} приключи: {request}"},
    "task_failed": {
        "en": "{agent} could not finish: {request}",
        "bg": "{agent} не успя да приключи: {request}",
    },
    "task_stopped": {"en": "{agent} stopped: {request}", "bg": "{agent} спря: {request}"},
    "task_file": {
        "en": "{agent} wrote this for your task: {request}",
        "bg": "{agent} подготви това по задачата ти: {request}",
    },
    "task_stalled": {
        "en": "{agent} is stuck on your task: {request}\n{why}\nIt will try again on "
        "its own; say if I should drop it.",
        "bg": "{agent} засече на задачата ти: {request}\n{why}\nЩе опита пак сам; "
        "кажи, ако да я спра.",
    },
    "nothing_reported": {"en": "(it reported nothing)", "bg": "(не върна нищо)"},
    "just_now": {"en": "just now", "bg": "току-що"},
    "minutes_ago": {"en": "{n} min ago", "bg": "преди {n} мин"},
    "hours_ago": {"en": "{n} h ago", "bg": "преди {n} ч"},
    "days_ago": {"en": "{n} days ago, on {date}", "bg": "преди {n} дни, на {date}"},
}


def say(language: str, key: str, **values: Any) -> str:
    table = PHRASES[key]
    template = table.get(language) or table[DEFAULT_LANGUAGE]
    return template.format(**values)


def is_ack(text: str) -> bool:
    """Whether a reply is only "I'm on it" -- in any language the mesh speaks."""
    head = text.strip()
    return any(
        head.startswith(variant.split("{", 1)[0].rstrip(" .:-"))
        for key in ("ack", "busy", "busy_queued")
        for variant in PHRASES[key].values()
    ) or head.startswith("Still working on")


def ago(when: datetime, language: str, now: datetime | None = None) -> str:
    """How long ago, the way a person would say it -- with the date once it is
    days, because "3 days ago" alone is a riddle on the day after."""
    now = now or datetime.now(UTC)
    seconds = max(0.0, (now - when).total_seconds())
    if seconds < 90:
        return say(language, "just_now")
    if seconds < 3600 * 1.5:
        return say(language, "minutes_ago", n=round(seconds / 60))
    if seconds < 86400:
        return say(language, "hours_ago", n=round(seconds / 3600))
    local = when.astimezone()
    return say(
        language, "days_ago", n=int(seconds // 86400), date=local.strftime("%d.%m %H:%M")
    )


def clip(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


# -- the conversation ----------------------------------------------------------


@dataclass(frozen=True)
class Turn:
    at: datetime
    who: str  # "human" or the agent's name
    text: str
    kind: str = "answer"  # human | answer | ack | late | note
    request: str = ""


class ConversationBook:
    """Every agent's conversation with its human, on disk and in memory."""

    def __init__(self, workspace: Path) -> None:
        self.root = workspace / "agents"
        self._turns: dict[str, list[Turn]] = {}
        self._languages: dict[str, str] = {}

    def _path(self, slug: str) -> Path:
        return self.root / slug / CONVERSATION_FILE

    def _load(self, slug: str) -> list[Turn]:
        if slug in self._turns:
            return self._turns[slug]
        turns: list[Turn] = []
        path = self._path(slug)
        try:
            lines = path.read_text(encoding="utf-8").splitlines()[-KEEP_TURNS:]
        except OSError:
            lines = []
        for line in lines:
            try:
                raw = json.loads(line)
                turns.append(
                    Turn(
                        at=datetime.fromisoformat(raw["at"]),
                        who=str(raw["who"]),
                        text=str(raw["text"]),
                        kind=str(raw.get("kind") or "answer"),
                        request=str(raw.get("request") or ""),
                    )
                )
            except (ValueError, KeyError, TypeError):
                continue
        self._turns[slug] = turns
        for turn in reversed(turns):
            if turn.kind == "human" and (found := detect_language(turn.text)):
                self._languages.setdefault(slug, found)
                break
        return turns

    def record(
        self, slug: str, who: str, text: str, *, kind: str = "answer", request: str = ""
    ) -> Turn:
        turns = self._load(slug)
        turn = Turn(at=datetime.now(UTC), who=who, text=text, kind=kind, request=request)
        turns.append(turn)
        del turns[:-KEEP_TURNS]
        if kind == "human" and (found := detect_language(text)):
            self._languages[slug] = found
        try:
            path = self._path(slug)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(
                        {
                            "at": turn.at.isoformat(timespec="seconds"),
                            "who": who,
                            "kind": kind,
                            "text": text,
                            **({"request": request} if request else {}),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        except OSError:
            logger.exception("could not append to %s's conversation", slug)
        return turn

    def needs_context(self, slug: str, request: Request, now: datetime | None = None) -> bool:
        """Whether an answer to `request` must say what it answers: it is old,
        or the conversation has moved on since. Found live 2026-12-06: the
        Manager's very next message, five minutes on, opened with "About what
        you asked 5 min ago" -- noise where nothing else had been said."""
        now = now or datetime.now(UTC)
        if now - request.opened_at > LATE_CONTEXT_AFTER:
            return True
        return any(
            turn.at > request.opened_at + timedelta(seconds=2)
            and turn.request != request.id
            and turn.kind in ("human", "late", "answer")
            for turn in self._load(slug)
        )

    def turns(self, slug: str, limit: int = 16) -> list[Turn]:
        return list(self._load(slug)[-limit:])

    def recent(self, slug: str, limit: int = 16) -> list[tuple[str, str]]:
        return self.render(self.turns(slug, limit))

    @staticmethod
    def render(turns: list[Turn]) -> list[tuple[str, str]]:
        """(who, text) for a prompt, oldest first, each dated -- an answer to
        something asked days ago must be able to see that it was."""
        out: list[tuple[str, str]] = []
        for turn in turns:
            stamp = turn.at.astimezone().strftime("%d.%m %H:%M")
            label = {"ack": " (acknowledged)", "late": " (late answer)", "note": " (note)"}.get(
                turn.kind, ""
            )
            out.append((f"{turn.who} [{stamp}]{label}", turn.text))
        return out

    def language(self, slug: str) -> str:
        self._load(slug)
        return self._languages.get(slug, DEFAULT_LANGUAGE)

    def has_language(self, slug: str) -> bool:
        self._load(slug)
        return slug in self._languages


# -- the requests ---------------------------------------------------------------

OPEN = "open"
WORKING = "working"
ANSWERED = "answered"
FAILED = "failed"
CANCELLED = "cancelled"
CLOSED = (ANSWERED, FAILED, CANCELLED)


@dataclass
class Request:
    id: str
    agent_id: str
    agent: str
    asker: str  # "human" or the asking agent's name
    text: str
    opened_at: datetime
    status: str = OPEN
    parent: str = ""  # the human request this one was made for
    kind: str = "question"  # question | task
    updates: list[tuple[datetime, str]] = field(default_factory=list)
    answer: str = ""
    closed_at: datetime | None = None

    @property
    def open(self) -> bool:
        return self.status not in CLOSED

    def line(self, now: datetime | None = None) -> str:
        who = "the human" if self.asker == "human" else self.asker
        head = (
            f"#{self.id} [{self.status}] {who} -> {self.agent}, "
            f"{ago(self.opened_at, 'en', now)}: {clip(self.text, 140)}"
        )
        if self.answer:
            head += f"\n    answer ({ago(self.closed_at or self.opened_at, 'en', now)}): " + clip(
                self.answer, 260
            )
        elif self.updates:
            at, note = self.updates[-1]
            head += f"\n    latest ({ago(at, 'en', now)}): {clip(note, 200)}"
        return head


class RequestLedger:
    """Every request and how it went, folded from an append-only file."""

    def __init__(self, workspace: Path) -> None:
        self.path = workspace / REQUESTS_FILE
        self.requests: dict[str, Request] = {}
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        for line in lines:
            try:
                self._apply(json.loads(line))
            except (ValueError, KeyError, TypeError):
                continue
        self._trim()

    def _apply(self, event: dict[str, Any]) -> None:
        at = datetime.fromisoformat(event["at"])
        kind = event["event"]
        if kind == "open":
            self.requests[event["id"]] = Request(
                id=event["id"],
                agent_id=event["agent_id"],
                agent=event["agent"],
                asker=event["asker"],
                text=event["text"],
                opened_at=at,
                parent=event.get("parent", ""),
                kind=event.get("kind", "question"),
            )
            return
        request = self.requests.get(event["id"])
        if request is None:
            return
        if kind == "progress":
            if request.status == OPEN:
                request.status = WORKING
            request.updates.append((at, event["text"]))
        elif kind == "close":
            request.status = event["status"]
            request.answer = event.get("text", "")
            request.closed_at = at

    def _trim(self) -> None:
        if len(self.requests) > KEEP_REQUESTS:
            for key in list(self.requests)[: len(self.requests) - KEEP_REQUESTS]:
                del self.requests[key]

    def _write(self, event: dict[str, Any]) -> None:
        self._apply(event)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
        except OSError:
            logger.exception("could not append to the request ledger")

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    def open(
        self,
        *,
        agent_id: str,
        agent: str,
        asker: str,
        text: str,
        parent: str = "",
        kind: str = "question",
    ) -> Request:
        self._load()
        request_id = uuid4().hex[:6]
        self._write(
            {
                "at": self._now(),
                "event": "open",
                "id": request_id,
                "agent_id": agent_id,
                "agent": agent,
                "asker": asker,
                "text": text,
                "parent": parent,
                "kind": kind,
            }
        )
        self._trim()
        return self.requests[request_id]

    def get(self, request_id: str) -> Request | None:
        self._load()
        return self.requests.get(request_id) if request_id else None

    def progress(self, request_id: str, text: str) -> None:
        request = self.get(request_id)
        if request is None or not request.open:
            return
        self._write({"at": self._now(), "event": "progress", "id": request_id, "text": text})

    def close(self, request_id: str, status: str, text: str = "") -> None:
        request = self.get(request_id)
        if request is None:
            return
        if not request.open and status != ANSWERED:
            return  # an answer may correct a failure; nothing un-answers an answer
        self._write(
            {"at": self._now(), "event": "close", "id": request_id, "status": status, "text": text}
        )

    def handed_over(self, request_id: str) -> bool:
        """Whether work was assigned as a task for this request -- the desk
        then reports its outcome, so a side question's late answer is stale."""
        self._load()
        return any(
            request.parent == request_id and request.kind == "task"
            for request in self.requests.values()
        )

    def latest(self, limit: int = 20) -> list[Request]:
        self._load()
        return list(self.requests.values())[-limit:]

    def involving(self, agent_id: str, agent_name: str, *, limit: int = 12) -> list[Request]:
        """What this agent was asked, and what it asked others -- newest last."""
        self._load()
        mine = [
            request
            for request in self.requests.values()
            if request.agent_id == agent_id or request.asker == agent_name
        ]
        return mine[-limit:]

    def render(self, agent_id: str, agent_name: str, *, limit: int = 10) -> str:
        now = datetime.now(UTC)
        recent = [
            request
            for request in self.involving(agent_id, agent_name, limit=limit * 3)
            if request.open or (now - (request.closed_at or request.opened_at)) < timedelta(days=7)
        ][-limit:]
        return "\n".join(request.line(now=now) for request in recent)
