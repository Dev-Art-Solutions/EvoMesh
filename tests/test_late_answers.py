"""Found 2026-12-01 in Iliya's chat with the Manager: a market report for a
site was made and stored, and the Manager kept saying it was still working.
The answer the Manager's ask_agent stopped waiting for landed in the asked
agent's own inbox; the desk's report timed out on a Manager allowed longer;
the PDF reached the human as a path. And the automation Chrome that collects
leads closed and stayed closed until a human noticed."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from evomesh import bdi
from evomesh.browser import BrowserService, ChromeManager, pid_alive
from evomesh.cognition import CycleContext, with_file_lines
from evomesh.config import BrowserSettings, EvolutionSettings, RuntimeSettings, Settings
from evomesh.contracts import AgentDefinition, Message
from evomesh.environment import Environment
from evomesh.harness import HarnessResult
from evomesh.harness_queue import HarnessGateway, HarnessQueue
from evomesh.memory import AgentMemory, MemoryBudget
from evomesh.models import MockProvider

FAKE_CHROME = str(Path(__file__).parent / "fixtures" / "fake_chrome.py")


def settings_for(tmp_path: Path) -> Settings:
    return Settings(
        data_path=tmp_path / "state.db",
        generation_path=tmp_path / "generations",
        workspace_path=tmp_path / "workspace",
        runtime=RuntimeSettings(cycle_seconds=3600, stagger_seconds=0),
        evolution=EvolutionSettings(autonomous=False),
    )


# -- a file named by path is handed over as a file ---------------------------


def test_a_deliverable_named_by_path_gets_its_file_line(tmp_path: Path) -> None:
    root = tmp_path / "playground"
    (root / "audits").mkdir(parents=True)
    pdf = root / "audits" / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    outside = tmp_path / "secret.pdf"
    outside.write_bytes(b"%PDF-1.4")
    text = f"Score 55.\n- PDF: {pdf}\n- other: {outside}\n- missing: {root / 'gone.pdf'}"
    assert with_file_lines(text, root) == f"{text}\nFILE: {pdf.resolve()}"


def test_a_file_already_named_is_not_named_twice(tmp_path: Path) -> None:
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    text = f"Done.\nFILE: {pdf}"
    assert with_file_lines(text, tmp_path) == text


# -- a late answer reaches whoever asked --------------------------------------


async def test_another_agents_ask_that_outran_its_wait_is_answered_to_it(
    tmp_path: Path,
) -> None:
    patch = pytest.MonkeyPatch()
    patch.setattr(bdi, "HARNESS_RESPOND_TIMEOUT_SECONDS", 0.2)
    patch.setattr(bdi, "HARNESS_RESPOND_POLL_SECONDS", 0.05)
    try:
        definition = AgentDefinition(name="Auditor", purpose="p", harness_root=str(tmp_path))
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
                sender_id="manager-id",
                recipient_id=definition.id,
                content="where is the PDF?",
                metadata={"reply_to": "ask:1"},
            ),
        )
        assert said.startswith(bdi.STILL_WORKING)
        assert "no need to ask again" in said
        (job,) = queue.jobs.values()
        assert job.answer_to == "manager-id"
        assert not job.notify, "not into the asked agent's own inbox"
    finally:
        patch.undo()


async def test_a_managers_late_answer_goes_to_the_human_with_the_file(tmp_path: Path) -> None:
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
        root = environment.default_harness_root(auditor)
        (root / "audits").mkdir(parents=True, exist_ok=True)
        pdf = root / "audits" / "report.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        job = environment.harness_queue.submit("where?", tmp_path, agent_id=auditor.id)
        job.notify = False
        job.answer_to = manager.id
        environment.harness_queue.finish(
            job, HarnessResult(outcome="answered", answer=f"Score 55.\nPDF: {pdf}")
        )
        await environment._deliver_harness(job)  # noqa: SLF001
        assert heard == [
            f"Auditor, on what I asked it earlier:\nScore 55.\nPDF: {pdf}\n"
            f"FILE: {pdf.resolve()}"
        ]
        mailbox = environment.bus._mailboxes.get(auditor.id)  # noqa: SLF001
        assert mailbox is None or mailbox.empty(), "not fed back to the asked agent"
    finally:
        await environment.stop()


async def test_a_late_answer_after_the_managers_promise_still_reaches_the_human(
    tmp_path: Path,
) -> None:
    # Found live 2026-12-06: the Manager closed a leads request with "I'll
    # send the list as soon as lead-researcher finishes"; the list came three
    # minutes later and went only to the Manager's inbox. Once a task was
    # assigned for the request, though, the desk reports and a side answer
    # stays the Manager's own.
    environment = Environment(settings_for(tmp_path), {"ollama": MockProvider()})
    await environment.start()
    heard: list[str] = []

    async def bot(text: str) -> None:
        heard.append(text)

    try:
        manager = AgentDefinition(name="Manager", purpose="Route", manager=True)
        researcher = AgentDefinition(name="lead-researcher", purpose="Leads")
        await environment.register_agent(manager)
        await environment.register_agent(researcher)
        await environment.add_agent_notifier(manager.id, bot)
        ledger = environment.requests

        async def late_answer(handed: bool) -> None:
            human = ledger.open(
                agent_id=manager.id, agent="Manager", asker="human", text="5 PT leads"
            )
            asked = ledger.open(
                agent_id=researcher.id, agent="lead-researcher", asker="Manager",
                text="5 PT leads?", parent=human.id,
            )
            if handed:
                ledger.open(
                    agent_id=researcher.id, agent="lead-researcher", asker="Manager",
                    text="collect PT leads", parent=human.id, kind="task",
                )
            ledger.close(human.id, "answered", "I'll send the list when it is done.")
            job = environment.harness_queue.submit("q", tmp_path, agent_id=researcher.id)
            job.notify = False
            job.answer_to = manager.id
            job.request_id = asked.id
            environment.harness_queue.finish(
                job, HarnessResult(outcome="answered", answer="Orlando PT: +12018760001")
            )
            await environment._deliver_harness(job)  # noqa: SLF001

        await late_answer(handed=False)
        assert len(heard) == 1 and "Orlando PT: +12018760001" in heard[0]
        await late_answer(handed=True)
        assert len(heard) == 1, "the desk reports an assigned task; the side answer is not"
    finally:
        await environment.stop()


async def test_a_plain_agents_late_answer_is_a_note_it_does_not_answer(
    tmp_path: Path,
) -> None:
    environment = Environment(settings_for(tmp_path), {"ollama": MockProvider()})
    await environment.start()
    try:
        asker = AgentDefinition(name="Asker", purpose="Ask")
        answerer = AgentDefinition(name="Answerer", purpose="Answer")
        await environment.register_agent(asker)
        await environment.register_agent(answerer)
        job = environment.harness_queue.submit("q", tmp_path, agent_id=answerer.id)
        job.notify = False
        job.answer_to = asker.id
        environment.harness_queue.finish(job, HarnessResult(outcome="answered", answer=""))
        await environment._deliver_harness(job)  # noqa: SLF001
        note = environment.bus._mailboxes[asker.id].get_nowait()  # noqa: SLF001
        assert note.sender_id == answerer.id
        assert note.metadata.get("broadcast") is True, "a note, never answered back"
        assert "ended without an answer" in note.content
    finally:
        await environment.stop()


# -- the automation Chrome is kept up -----------------------------------------


async def test_keep_running_starts_chrome_and_a_humans_stop_holds_it(tmp_path: Path) -> None:
    service = BrowserService(BrowserSettings(keep_running=True), tmp_path)
    service.chrome = ChromeManager(
        service.settings,
        service.state_dir,
        tmp_path / "ext",
        launch_prefix=[sys.executable, FAKE_CHROME],
    )
    try:
        started = await service.keep_once()
        assert started is not None and started["started"] is True
        assert await service.keep_once() is None, "already running"

        service.chrome.hold(True)
        await service.chrome.stop(grace_seconds=5)
        assert not pid_alive(started["pid"])
        assert await service.keep_once() is None, "a human's stop holds it down"
        assert (await service.status())["automation"]["held"] is True

        service.chrome.hold(False)
        again = await service.keep_once()
        assert again is not None and again["started"] is True
        await service.chrome.stop(grace_seconds=5)
    finally:
        leftover = service.chrome._process  # pyright: ignore[reportPrivateUsage]
        if leftover is not None and leftover.poll() is None:
            leftover.kill()
            leftover.wait()


async def test_keep_running_off_never_starts_chrome(tmp_path: Path) -> None:
    service = BrowserService(BrowserSettings(), tmp_path)
    service.chrome = ChromeManager(
        service.settings, service.state_dir, tmp_path / "ext", launch_prefix=["never-run"]
    )
    assert await service.keep_once() is None
