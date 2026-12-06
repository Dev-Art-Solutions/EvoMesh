"""Found 2026-12-05 in Iliya's chat with the Manager: a site audit was done and
stored six minutes after he asked, and for two hours the Manager, the Marketing
Auditor and Data Keeper told him it was not. The answer had reached him -- but
nowhere the Manager could read it back; its conversation lived in memory and
held only "Still working on that". Late answers arrived without saying what
they answered, system lines came in English into a Bulgarian chat, a message
sent while the Manager was busy was dropped, a misspelt agent name ended a
whole job with a KeyError, and Data Keeper could not see the audit collection
at all."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from evomesh import bdi
from evomesh.agents import AgentRegistry
from evomesh.cognition import CycleContext
from evomesh.config import EvolutionSettings, RuntimeSettings, Settings
from evomesh.contracts import AgentDefinition, Message
from evomesh.conversation import (
    ConversationBook,
    RequestLedger,
    ago,
    detect_language,
    is_ack,
    say,
)
from evomesh.datacollector import compact_records, flat_filter
from evomesh.environment import Environment
from evomesh.harness import EMPTY_ANSWER_NOTE, HarnessResult, build_runner
from evomesh.harness_queue import HarnessGateway, HarnessQueue
from evomesh.harness_tools import Tool, ToolContext, ToolRegistry
from evomesh.memory import AgentMemory, MemoryBudget
from evomesh.models import ChatTurn, MockProvider, ToolCall


def settings_for(tmp_path: Path) -> Settings:
    return Settings(
        data_path=tmp_path / "state.db",
        generation_path=tmp_path / "generations",
        workspace_path=tmp_path / "workspace",
        runtime=RuntimeSettings(cycle_seconds=3600, stagger_seconds=0),
        evolution=EvolutionSettings(autonomous=False),
    )


# -- the conversation's language is the human's ------------------------------------


def test_the_language_is_read_from_what_the_human_wrote() -> None:
    assert detect_language("Провери пак в data collector") == "bg"
    assert detect_language("https://kremena.studio/ направи ми одит") == "bg"
    assert detect_language("check the collector again") == "en"
    assert detect_language("Это ты видишь?") == "ru"
    # Nothing to go on: the conversation keeps the language it has.
    assert detect_language("https://kremena.studio/") is None
    assert detect_language("ok") is None
    assert detect_language("/status") is None


def test_only_the_human_changes_the_language(tmp_path: Path) -> None:
    book = ConversationBook(tmp_path)
    assert book.language("manager") == "en"
    book.record("manager", "human", "направи ми одит", kind="human")
    assert book.language("manager") == "bg"
    # The agent answering in English changes nothing; a bare link neither.
    book.record("manager", "Manager", "The audit is done.", kind="answer")
    book.record("manager", "human", "https://kremena.studio/", kind="human")
    assert book.language("manager") == "bg"
    book.record("manager", "human", "now in English please", kind="human")
    assert book.language("manager") == "en"
    # And it is read back from disk after a restart.
    assert ConversationBook(tmp_path).language("manager") == "en"


def test_system_lines_are_said_in_the_conversations_language() -> None:
    assert say("bg", "ack").startswith("Започвам")
    assert say("en", "ack").startswith("On it -- checking now")
    assert say("ru", "ack") == say("en", "ack"), "no table entry: English, never a guess"
    assert is_ack(say("bg", "ack")) and is_ack(say("en", "ack"))
    assert is_ack(say("bg", "busy_queued", label="x", elapsed=""))
    assert not is_ack("Одитът е готов: 47%.")


def test_ago_names_the_date_once_it_is_days() -> None:
    now = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    assert ago(now - timedelta(seconds=20), "bg", now) == "току-що"
    assert ago(now - timedelta(minutes=25), "bg", now) == "преди 25 мин"
    three_days = ago(now - timedelta(days=3, hours=1), "bg", now)
    assert three_days.startswith("преди 3 дни, на ")


# -- every request is written down, with how it went ----------------------------------


def test_the_ledger_folds_back_from_its_file(tmp_path: Path) -> None:
    ledger = RequestLedger(tmp_path)
    first = ledger.open(agent_id="m", agent="Manager", asker="human", text="одит на kremena")
    asked = ledger.open(
        agent_id="a", agent="Marketing Auditor", asker="Manager", text="audit it", parent=first.id
    )
    ledger.progress(asked.id, "Still working on that (harness job 221)")
    ledger.close(asked.id, "answered", "Done: 47%. FILE: report.pdf")
    again = RequestLedger(tmp_path)
    kept = again.get(asked.id)
    assert kept is not None and kept.status == "answered" and kept.parent == first.id
    assert kept.updates and "47%" in kept.answer
    rendered = again.render("m", "Manager")
    assert "kremena" in rendered and "47%" in rendered, "what it asked others shows too"


async def test_a_humans_message_and_its_answer_are_kept(tmp_path: Path) -> None:
    environment = Environment(settings_for(tmp_path), {"ollama": MockProvider(["Готово."])})
    await environment.start()
    try:
        agent = AgentDefinition(name="Reader", purpose="Read")
        await environment.register_agent(agent)
        await environment.start_agent(agent.id, start_delay=3600)
        from evomesh.console import ConsoleChannel

        console = ConsoleChannel(environment)
        await console.route("/chat Reader")
        await console.route("дай ми новините")
        (request,) = environment.requests.latest()
        assert request.asker == "human" and request.status == "answered"
        assert request.answer == "Готово."
        lines = (
            tmp_path / "workspace" / "agents" / agent.slug / "conversation.jsonl"
        ).read_text(encoding="utf-8").splitlines()
        kinds = [json.loads(line)["kind"] for line in lines]
        assert kinds == ["human", "answer"]
        assert "/requests" in await console.route("/help")
        assert "дай ми новините" in await console.route("/requests Reader")
    finally:
        await environment.stop()


# -- a late answer says what it answers -------------------------------------------


async def test_a_late_answer_names_the_question_and_when_and_is_remembered(
    tmp_path: Path,
) -> None:
    environment = Environment(settings_for(tmp_path), {"ollama": MockProvider()})
    await environment.start()
    heard: list[str] = []

    async def bot(text: str) -> None:
        heard.append(text)

    try:
        manager = AgentDefinition(name="Manager", purpose="Route", manager=True)
        await environment.register_agent(manager)
        await environment.add_agent_notifier(manager.id, bot)
        environment.conversations.record(manager.slug, "human", "одит на kremena", kind="human")
        request = environment.requests.open(
            agent_id=manager.id, agent="Manager", asker="human", text="одит на kremena"
        )
        request.opened_at -= timedelta(hours=2)
        job = environment.harness_queue.submit("q", tmp_path, agent_id=manager.id)
        job.to_human = True
        job.request_id = request.id
        environment.harness_queue.finish(
            job, HarnessResult(outcome="answered", answer="Одитът е готов: 47%.")
        )
        await environment._deliver_harness(job)  # noqa: SLF001
        (said,) = heard
        assert said.startswith("По въпроса ти от преди 2 ч")
        assert "(„одит на kremena“):" in said
        assert said.endswith("Одитът е готов: 47%.")
        closed = environment.requests.get(request.id)
        assert closed is not None and closed.status == "answered"
        turns = environment.conversations.turns(manager.slug)
        assert turns[-1].kind == "late" and "47%" in turns[-1].text, "it can read it back"
    finally:
        await environment.stop()


async def test_a_relayed_answer_names_the_humans_question(tmp_path: Path) -> None:
    environment = Environment(settings_for(tmp_path), {"ollama": MockProvider()})
    await environment.start()
    heard: list[str] = []

    async def bot(text: str) -> None:
        heard.append(text)

    try:
        manager = AgentDefinition(name="Manager", purpose="Route", manager=True)
        auditor = AgentDefinition(name="Auditor", purpose="Audit")
        await environment.register_agent(manager)
        await environment.register_agent(auditor)
        await environment.add_agent_notifier(manager.id, bot)
        environment.conversations.record(manager.slug, "human", "одит на kremena", kind="human")
        human = environment.requests.open(
            agent_id=manager.id, agent="Manager", asker="human", text="одит на kremena"
        )
        asked = environment.requests.open(
            agent_id=auditor.id, agent="Auditor", asker="Manager", text="audit", parent=human.id
        )
        job = environment.harness_queue.submit("q", tmp_path, agent_id=auditor.id)
        job.notify = False
        job.answer_to = manager.id
        job.request_id = asked.id
        environment.harness_queue.finish(job, HarnessResult(outcome="answered", answer="47%."))
        await environment._deliver_harness(job)  # noqa: SLF001
        (said,) = heard
        assert said.startswith("Auditor отговори на това, което го попитах току-що")
        assert "одит на kremena" in said and said.endswith("47%.")
        done = environment.requests.get(asked.id)
        assert done is not None and done.status == "answered"
    finally:
        await environment.stop()


# -- the human hears at once, and nothing they say is dropped -----------------------------


async def test_the_acknowledgement_is_in_the_humans_language(tmp_path: Path) -> None:
    patch = pytest.MonkeyPatch()
    patch.setattr(bdi, "HUMAN_ACK_SECONDS", 0.1)
    patch.setattr(bdi, "HARNESS_RESPOND_POLL_SECONDS", 0.05)
    try:
        definition = AgentDefinition(name="Manager", purpose="p", harness_root=str(tmp_path))
        memory = AgentMemory(tmp_path / "workspace", definition)
        await memory.ensure()
        queue = HarnessQueue()
        context = CycleContext(
            definition=definition,
            provider=MockProvider(),
            memory=memory,
            budget=MemoryBudget(),
            services={"harness": HarnessGateway(queue, {})},
        )
        said = await bdi.BDIBehavior().respond(
            context,
            Message(
                sender_id="human",
                recipient_id=definition.id,
                content="провери пак",
                metadata={"language": "bg", "request_id": "abc123"},
            ),
        )
        assert said == say("bg", "ack")
        (job,) = queue.jobs.values()
        assert job.to_human and job.request_id == "abc123"
        assert "Bulgarian" in job.objective, "the answer itself is told the language"

        # Asked again while that runs: kept for after it, not dropped.
        again = Message(
            sender_id="human", recipient_id=definition.id, content="какво стана",
            metadata={"language": "bg"},
        )
        busy = await bdi.BDIBehavior().respond(context, again)
        assert busy.startswith("Още работя по: провери пак")
        assert job.follow_ups == [again]
    finally:
        patch.undo()


async def test_a_message_held_while_busy_is_answered_on_the_humans_line(tmp_path: Path) -> None:
    environment = Environment(
        settings_for(tmp_path), {"ollama": MockProvider(["Ето го отговорът."])}
    )
    await environment.start()
    heard: list[str] = []

    async def bot(text: str) -> None:
        heard.append(text)

    try:
        agent = AgentDefinition(name="Reader", purpose="Read")
        await environment.register_agent(agent)
        await environment.add_agent_notifier(agent.id, bot)
        await environment.start_agent(agent.id, start_delay=3600)
        job = environment.harness_queue.submit("q", tmp_path, agent_id=agent.id)
        job.notify = False
        job.follow_ups.append(
            Message(sender_id="human", recipient_id=agent.id, content="какво стана")
        )
        environment.harness_queue.finish(job, HarnessResult(outcome="answered", answer="x"))
        await environment._deliver_harness(job)  # noqa: SLF001
        for _ in range(100):
            if heard:
                break
            await asyncio.sleep(0.05)
        assert heard == ["Ето го отговорът."]
        human_box = environment.bus._mailboxes.get("human")  # noqa: SLF001
        assert human_box is None or human_box.empty(), (
            "never into the console's reply mailbox, where the next question would read it"
        )
    finally:
        await environment.stop()


# -- a wrong name is the model's to fix, not the end of the job ---------------------------


def test_an_agent_name_without_its_space_still_finds_it() -> None:
    registry = AgentRegistry()
    keeper = AgentDefinition(name="Data Keeper", purpose="p")
    registry.register(keeper)
    assert registry.get("DataKeeper") is keeper
    assert registry.get("data-keeper") is keeper
    with pytest.raises(KeyError):
        registry.get("Keeper")


async def test_a_lookup_error_in_a_tool_comes_back_as_a_result(tmp_path: Path) -> None:
    async def explode(context: ToolContext, args: dict[str, object]) -> str:
        raise KeyError("DataKeeper")

    tool = Tool(name="mesh_command", description="d", parameters={}, run=explode)
    registry = ToolRegistry((tool,))
    result = await registry.invoke(ToolContext(root=tmp_path), "mesh_command", {})
    assert result.startswith("DENIED: mesh_command found nothing called 'DataKeeper'")


async def test_an_empty_final_answer_is_asked_for_once(tmp_path: Path) -> None:
    (tmp_path / "audit.json").write_text('{"overall": 47}', encoding="utf-8")
    provider = MockProvider(
        turns=[
            ChatTurn(tool_calls=[ToolCall(name="read", arguments={"path": "audit.json"})]),
            ChatTurn(text=""),
            ChatTurn(text="The audit scored 47."),
        ]
    )
    result = await build_runner(provider, tmp_path).run("how did the audit score?")
    assert result.outcome == "answered" and result.answer == "The audit scored 47."
    assert any(
        message.role == "user" and message.content == EMPTY_ANSWER_NOTE
        for message in provider.chats[-1]
    )


# -- the Data Collector answer fits, and says what it can filter on -----------------------


def test_a_query_answer_does_not_carry_the_pdf() -> None:
    record = {"items": [{"data": {"business": "Kremena Studio", "pdf_base64": "A" * 540_000}}]}
    compact = compact_records(record)
    assert compact["items"][0]["data"]["business"] == "Kremena Studio"
    assert compact["items"][0]["data"]["pdf_base64"] == "[540000 chars, not shown]"


def test_a_filter_copied_from_an_answer_addresses_the_record() -> None:
    assert flat_filter({"field": "data.business", "op": "eq", "value": "x"})["field"] == "business"
    assert flat_filter({"field": "payload.feed", "op": "eq", "value": "x"})["field"] == "feed"
