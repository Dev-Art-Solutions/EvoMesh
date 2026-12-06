"""Found 2026-12-06, asking the Manager for a marketing audit of a website: it
asked the Marketing Auditor whether one already existed, and that question ran
104 steps -- nothing was found at step 3, so it kept looking -- while the audit
the Manager then assigned waited behind it. The plan step for the audit could
have taken the question's job as its own, the human heard "the audit has
started" and then, from the same bot, "there is no audit", the task was not
linked to the human's request, and the Manager's next line opened with "About
what you asked 5 min ago" though nothing else had been said."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from evomesh.bdi import BDIBehavior
from evomesh.cognition import CycleContext
from evomesh.config import EvolutionSettings, RuntimeSettings, Settings
from evomesh.contracts import AgentDefinition, AgentPhase, PlanStep
from evomesh.environment import Environment
from evomesh.harness import ANSWER_NOW_NOTE, HarnessResult, build_runner
from evomesh.harness_queue import HarnessGateway, HarnessQueue
from evomesh.manager import made_since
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


async def test_a_reply_is_told_to_answer_with_what_it_has(tmp_path: Path) -> None:
    (tmp_path / "audits.txt").write_text("kremena.studio 47\n", encoding="utf-8")
    look = ChatTurn(tool_calls=[ToolCall(name="read", arguments={"path": "audits.txt"})])
    grep = ChatTurn(
        tool_calls=[ToolCall(name="grep", arguments={"pattern": "dev-smart", "path": "."})]
    )
    provider = MockProvider(turns=[look, grep, ChatTurn(text="No, there is none.")])
    runner = build_runner(provider, tmp_path, answer_by=2)
    result = await runner.run("is there an audit for dev-smart.academy?")
    assert result.answer == "No, there is none."
    told = [
        m for m in provider.chats[-1] if m.role == "user" and "somebody is waiting" in m.content
    ]
    assert [m.content for m in told] == [ANSWER_NOW_NOTE.format(step=3)], "said once"

    quiet = MockProvider(turns=[look, grep, ChatTurn(text="none")])
    await build_runner(quiet, tmp_path).run("q")
    assert not any("somebody is waiting" in m.content for m in quiet.chats[-1])


async def test_a_plan_step_does_not_take_another_jobs_answer(tmp_path: Path) -> None:
    definition = AgentDefinition(name="Auditor", purpose="Audit", harness_root=str(tmp_path))
    memory = AgentMemory(tmp_path / "workspace", definition)
    await memory.ensure()
    queue = HarnessQueue()
    question = queue.submit(
        "is there an audit?", tmp_path, agent_id=definition.id, label="is there an audit?"
    )
    context = CycleContext(
        definition=definition,
        provider=MockProvider(),
        memory=memory,
        budget=MemoryBudget(),
        services={"harness": HarnessGateway(queue, {})},
    )
    step = PlanStep(description="check the site and create the audit")
    held = await BDIBehavior().through_harness(context, step)
    assert held is not None and held.hold and held.phase is AgentPhase.AWAITING_HARNESS
    assert step.job == 0, "the question's job is not this step's"

    queue.finish(question, HarnessResult(outcome="answered", answer="No audit exists."))
    started = await BDIBehavior().through_harness(context, step)
    assert started is not None and started.hold
    assert step.job and step.job != question.number, "now its own job"


async def test_a_quick_late_answer_needs_no_header_but_a_moved_on_one_does(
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

        async def late(question: str, answer: str, moved_on: bool) -> str:
            environment.conversations.record(manager.slug, "human", question, kind="human")
            request = environment.requests.open(
                agent_id=manager.id, agent="Manager", asker="human", text=question
            )
            if moved_on:
                request.opened_at -= timedelta(minutes=1)
                environment.conversations.record(manager.slug, "human", "още ли?", kind="human")
            job = environment.harness_queue.submit("q", tmp_path, agent_id=manager.id)
            job.to_human, job.request_id = True, request.id
            environment.harness_queue.finish(job, HarnessResult(outcome="answered", answer=answer))
            await environment._deliver_harness(job)  # noqa: SLF001
            return heard[-1]

        assert await late("одит на сайта", "Пуснах одита.", moved_on=False) == "Пуснах одита."
        said = await late("одит на kremena", "Готов е: 47%.", moved_on=True)
        assert said.startswith("По въпроса ти от") and "одит на kremena" in said
        assert said.endswith("Готов е: 47%.")
    finally:
        await environment.stop()


async def test_an_answer_the_manager_no_longer_needs_stays_with_it(tmp_path: Path) -> None:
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
        human = environment.requests.open(
            agent_id=manager.id, agent="Manager", asker="human", text="audit dev-smart"
        )
        asked = environment.requests.open(
            agent_id=auditor.id, agent="Auditor", asker="Manager", text="any?", parent=human.id
        )
        # The audit the Manager then assigned: the desk reports that one.
        environment.requests.open(
            agent_id=auditor.id, agent="Auditor", asker="Manager", text="audit dev-smart",
            parent=human.id, kind="task",
        )
        environment.requests.close(human.id, "answered", "The audit has started.")
        job = environment.harness_queue.submit("q", tmp_path, agent_id=auditor.id)
        job.notify, job.answer_to, job.request_id = False, manager.id, asked.id
        environment.harness_queue.finish(
            job, HarnessResult(outcome="answered", answer="There is no audit.")
        )
        await environment._deliver_harness(job)  # noqa: SLF001
        assert heard == [], "the human already has the Manager's answer"
        inbox = environment.bus._mailboxes[manager.id]  # noqa: SLF001
        note = inbox.get_nowait()
        assert "There is no audit." in note.content and note.metadata.get("broadcast")
        closed = environment.requests.get(asked.id)
        assert closed is not None and closed.status == "answered"
    finally:
        await environment.stop()


async def test_a_task_the_manager_hands_out_is_linked_to_the_humans_request(
    tmp_path: Path,
) -> None:
    environment = Environment(settings_for(tmp_path), {"ollama": MockProvider()})
    await environment.start()
    try:
        manager = AgentDefinition(name="Manager", purpose="Route", manager=True)
        auditor = AgentDefinition(name="Auditor", purpose="Audit")
        await environment.register_agent(manager)
        await environment.register_agent(auditor)
        human = environment.requests.open(
            agent_id=manager.id, agent="Manager", asker="human", text="audit dev-smart"
        )
        environment.manager.current_request[manager.id] = human.id
        tracked = await environment.manager.assign(manager, "Auditor", "audit dev-smart")
        task = environment.requests.get(tracked.request_id)
        assert task is not None and task.parent == human.id and task.kind == "task"

        # The PDF the auditor wrote for it shows under the task while the
        # auditor is still busy; what was there before the task does not.
        root = environment.default_harness_root(auditor)
        (root / "audits" / "old").mkdir(parents=True)
        old = root / "audits" / "old" / "report.pdf"
        old.write_bytes(b"%PDF")
        before = tracked.created_at.timestamp() - 60
        os.utime(old, (before, before))
        (root / "audits" / "new").mkdir()
        pdf = root / "audits" / "new" / "report.pdf"
        pdf.write_bytes(b"%PDF")
        (root / "audits" / "new" / "audit.json").write_text("{}", encoding="utf-8")
        listing = "\n".join(environment.manager.listing(manager.id))
        assert f"made since it was asked (just now): FILE: {pdf}" in listing
        assert str(old) not in listing and "audit.json" not in listing
    finally:
        await environment.stop()


def test_made_since_lists_the_newest_deliverables_first(tmp_path: Path) -> None:
    for number, name in enumerate(["a.pdf", "b.xlsx", "c.csv", "notes.txt"]):
        path = tmp_path / name
        path.write_bytes(b"x")
        os.utime(path, (1_000_000 + number, 1_000_000 + number))
    since = datetime.fromtimestamp(1_000_000, UTC)
    assert [path.name for _, path in made_since(tmp_path, since, limit=2)] == [
        "c.csv",
        "b.xlsx",
    ]
    assert made_since(tmp_path / "missing", since) == []


async def test_a_busy_agent_that_already_wrote_the_file_is_not_said_to_be_not_done(
    tmp_path: Path,
) -> None:
    environment = Environment(settings_for(tmp_path), {"ollama": MockProvider()})
    await environment.start()
    try:
        manager = AgentDefinition(name="Manager", purpose="Route", manager=True)
        auditor = AgentDefinition(name="Auditor", purpose="Audit")
        await environment.register_agent(manager)
        await environment.register_agent(auditor)
        await environment.manager.assign(manager, "Auditor", "audit dev-smart")
        environment.harness_queue.submit(
            "read audit.json again", tmp_path, agent_id=auditor.id, label="reading audit.json"
        )
        ask = environment._make_ask_agent(manager.id)  # noqa: SLF001
        assert "Tell the human that" in await ask("Auditor", "is it done?")

        pdf = environment.default_harness_root(auditor) / "report.pdf"
        pdf.parent.mkdir(parents=True, exist_ok=True)
        pdf.write_bytes(b"%PDF")
        said = await ask("Auditor", "is it done?")
        assert said.startswith("Auditor is still busy (reading audit.json")
        assert f"FILE: {pdf} (written just now)" in said
        assert "the work is done" in said and "Tell the human that" not in said
    finally:
        await environment.stop()


async def test_a_model_failure_is_not_passed_on_as_the_agents_answer(tmp_path: Path) -> None:
    from evomesh.models import ModelUnavailableError

    class Down(MockProvider):
        async def generate(self, *args: object, **kwargs: object) -> str:
            raise ModelUnavailableError("500 Internal Server Error")

    environment = Environment(settings_for(tmp_path), {"ollama": Down()})
    await environment.start()
    try:
        auditor = AgentDefinition(name="Auditor", purpose="Audit")
        await environment.register_agent(auditor)
        await environment.start_agent(auditor.id, start_delay=3600)
        said = await environment._make_ask_agent("manager")("Auditor", "done?")  # noqa: SLF001
        assert said.startswith("No answer from Auditor: its model server failed")
        assert "not about Auditor's work" in said
    finally:
        await environment.stop()


async def test_a_step_whose_job_the_stop_cancelled_runs_again(tmp_path: Path) -> None:
    definition = AgentDefinition(name="Auditor", purpose="Audit", harness_root=str(tmp_path))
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
    step = PlanStep(description="check the audit and compile the report")
    await BDIBehavior().through_harness(context, step)
    first = queue.jobs[step.job]
    queue.cancel(first, "the mesh stopped while this job was running")
    again = await BDIBehavior().through_harness(context, step)
    assert again is not None and again.hold, "not a result"
    assert step.job and step.job != first.number

    # After a restart the old number can name another agent's job.
    other = HarnessQueue()
    stranger = other.submit("news", tmp_path, agent_id="newswatcher", label="fetch news")
    step.job = stranger.number
    context.services["harness"] = HarnessGateway(other, {})
    await BDIBehavior().through_harness(context, step)
    assert step.job != stranger.number


async def test_a_file_written_for_a_task_goes_to_the_human_once(tmp_path: Path) -> None:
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
        task = await environment.manager.assign(manager, "Auditor", "audit dev-smart")
        await environment.manager.check(task)
        assert heard == [], "nothing written yet"

        folder = environment.default_harness_root(auditor) / "audits" / "a802584e"
        folder.mkdir(parents=True)
        (folder / "report.pdf").write_bytes(b"%PDF")
        (folder / "report.html").write_text("<html>", encoding="utf-8")
        await environment.manager.check(task)
        await environment.manager.check(task)
        (said,) = heard
        assert said.startswith("📎 Auditor wrote this for your task: audit dev-smart")
        assert said.endswith(f"FILE: {folder / 'report.pdf'}") and "report.html" not in said
        turns = environment.conversations.turns(manager.slug)
        assert "report.pdf" in turns[-1].text, "the Manager can read it back"
    finally:
        await environment.stop()


async def test_a_report_cut_off_by_a_restart_leaves_the_task_open(tmp_path: Path) -> None:
    import asyncio

    import pytest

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
        desk = environment.manager
        task = await desk.assign(manager, "Auditor", "audit dev-smart")

        async def stopped(manager_id: str, prompt: str) -> str:
            raise asyncio.CancelledError

        desk.report = stopped
        with pytest.raises(asyncio.CancelledError):
            await desk._close(task, "done", "59/100")  # noqa: SLF001
        assert task.status == "running" and heard == [], "still to be reported"

        async def written(manager_id: str, prompt: str) -> str:
            return "Overall 59/100."

        desk.report = written
        await desk._close(task, "done", "59/100")  # noqa: SLF001
        assert task.status == "done" and len(heard) == 1 and heard[0].endswith("Overall 59/100.")

        # No report and no result: what it wrote for the task, not "nothing".
        other = await desk.assign(manager, "Auditor", "audit kremena")
        other.delivered = ["D:/audits/kremena/report.pdf"]
        desk.report = None
        await desk._close(other, "done", "")  # noqa: SLF001
        assert heard[-1].endswith("FILE: D:/audits/kremena/report.pdf")
    finally:
        await environment.stop()
