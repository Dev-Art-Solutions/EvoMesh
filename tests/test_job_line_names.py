"""Found 2026-12-06: the Manager read "job 2 [b855bcf4-...] running" on
/agents, took lead-researcher's own id for a LeadCollector job id, and sent
lead-researcher after it -- twenty get_collection_status calls for a job that
never existed, and an answer to the human about a collection "still running
with 0 cycles"."""

from __future__ import annotations

from pathlib import Path

from evomesh.config import EvolutionSettings, RuntimeSettings, Settings
from evomesh.contracts import AgentDefinition
from evomesh.environment import Environment
from evomesh.harness_queue import HarnessQueue
from evomesh.models import MockProvider


async def test_a_job_line_names_its_agent_not_its_id(tmp_path: Path) -> None:
    environment = Environment(
        Settings(
            data_path=tmp_path / "state.db",
            generation_path=tmp_path / "generations",
            workspace_path=tmp_path / "workspace",
            runtime=RuntimeSettings(cycle_seconds=3600, stagger_seconds=0),
            evolution=EvolutionSettings(autonomous=False),
        ),
        {"ollama": MockProvider()},
    )
    await environment.start()
    try:
        researcher = AgentDefinition(name="lead-researcher", purpose="Leads")
        await environment.register_agent(researcher)
        job = environment.harness_queue.submit("find leads", tmp_path, agent_id=researcher.id)
        assert job.describe() == "job 1 [lead-researcher] queued: find leads"
        assert researcher.id not in job.describe()
    finally:
        await environment.stop()


async def test_asking_again_while_the_first_answer_is_worked_on_needs_no_model(
    tmp_path: Path,
) -> None:
    # Found live the same day: seven more asks in nine minutes, each answered
    # by the asked agent's tool-less reply path, which invented a status.
    provider = MockProvider()
    environment = Environment(
        Settings(
            data_path=tmp_path / "state.db",
            generation_path=tmp_path / "generations",
            workspace_path=tmp_path / "workspace",
            runtime=RuntimeSettings(cycle_seconds=3600, stagger_seconds=0),
            evolution=EvolutionSettings(autonomous=False),
        ),
        {"ollama": provider},
    )
    await environment.start()
    try:
        manager = AgentDefinition(name="Manager", purpose="Route", manager=True)
        researcher = AgentDefinition(name="lead-researcher", purpose="Leads")
        await environment.register_agent(manager)
        await environment.register_agent(researcher)
        job = environment.harness_queue.submit(
            "5 PT leads in Hoboken", tmp_path, agent_id=researcher.id, label="5 PT leads"
        )
        job.answer_to = manager.id
        ask = environment._make_ask_agent(manager.id)  # noqa: SLF001
        calls = len(provider.chats)
        reply = await ask("lead-researcher", "any news on the leads?")
        assert reply.startswith("lead-researcher is still working on your earlier question")
        assert "job 1" in reply and "5 PT leads" in reply
        assert len(provider.chats) == calls, "no model was asked"
    finally:
        await environment.stop()


def test_a_bare_queue_still_prints_the_id(tmp_path: Path) -> None:
    job = HarnessQueue().submit("x", tmp_path, agent_id="evolver")
    assert job.describe() == "job 1 [evolver] queued: x"
