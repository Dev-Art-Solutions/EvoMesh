from __future__ import annotations

import asyncio
import json
import re
import shlex
import shutil
import threading
from contextlib import suppress
from pathlib import Path

import httpx

from evomesh import cron
from evomesh.agent_label import agent_label
from evomesh.agent_templates import InvalidAgentTemplateError, MissingAgentTemplateError
from evomesh.architect import ArchitectInterview
from evomesh.capabilities import State, check_python_requirements, tool_capability
from evomesh.channels import Output
from evomesh.contracts import (
    AgentDefinition,
    AgentStatus,
    FilesystemGrant,
    Message,
    TelegramSettings,
)
from evomesh.conversation import say
from evomesh.coordination import WorkStatus
from evomesh.environment import Environment
from evomesh.git import GitError, GitRepository
from evomesh.goal_manager import PAUSED, GoalManager
from evomesh.harness import build_runner
from evomesh.harness_session import HarnessSession, next_session_path
from evomesh.harness_tools import ToolLimits, custom_tool_program
from evomesh.improvements import ImprovementStatus
from evomesh.manager import coordinates, requester_of
from evomesh.models import describe
from evomesh.ops_commands import OPS_HELP, OperationsCommands
from evomesh.procedural_learning import ProcedureLearner
from evomesh.procedure_host import ProcedureOperator
from evomesh.rules import rule_from_config
from evomesh.skills import InvalidSkillError, MissingSkillError
from evomesh.tools import InvalidToolError, MissingToolError

HELP = (
    """Commands:
  /help                         Show this help
  /status                       Environment and provider health
  /agents [agent]               Agents with desired status and live phase
  /requests [agent] [n]         What was asked of whom, and how it went
  /skills [query]                Search installed skills by name or description
  /skill show <name>             Preview a skill's instructions
  /skill install <path-or-url-or-directory>  A SKILL.md, or a bundle with scripts beside it
  /tools [query]                  Search installed custom tools by name or description
  /tool show <name>               Preview a custom tool's TOOL.md
  /tool install <path-or-url-or-directory>  A named, described tool over one allow-listed command
                                    (staged and validated; the replaced version is kept)
  /tool refresh                   Rescan tools/: a tool copied or edited on disk goes live
  /tool validate <dir-or-name>    Check a bundle and its dependencies without installing it
  /tool rollback <name>           Put back the version the last install replaced
  /tool grant|revoke <agent> <tool>  Edit the tools an agent's jobs are offered
  /capabilities [tools|skills|mcp|check|refresh|grants|pin <agent>]
                                    What is installed, what is usable, and why not
  /agent-templates [query]         Search installed agent templates
  /agent-template show <name>      Preview a template's AGENT.md
  /agent-template install <directory>  A bundle: AGENT.md, plus skills/*, tools/*
  /agent-template spawn <template> [name] [--provider p] [--model m] [--telegram token]
                                    Instantiate a template into a live, running agent
  /models [provider]            List models exposed by a provider
  /chat <agent-name>            Select an agent
  /attach <path>                Send the selected agent a file (lands in its
                                own workspace, or the mesh directory for a
                                system agent); its reply follows, same as chat
  /model <agent> <model> [prov] Change one agent's provider/model
  /num-ctx <agent> <n>|clear    Override (or clear) one agent's context window
  /agent start|stop <agent>     Control an individual agent loop
  /agent mute|unmute <agent>    Silence (or restore) its unprompted announcements
  /agent delete <agent> [wipe]  Remove it for good (system agents refuse this);
                                "wipe" also deletes its memory/context/playground
  /agent project <agent> <path>|clear  Work in a real project instead of its
                                own playground (then /harness grant to apply)
  /agent self-check <agent> "<command>"|clear  Override (or clear) this
                                agent's own self-check, instead of the mesh-wide one
  /cycle <agent>                Run one deliberation cycle now
  /beliefs <agent>              What the agent currently holds true
  /goals <agent>                Its goals (desires), by priority
  /intentions <agent>           What it committed to, and the plan it is running
  /goal add <agent> "<text>" [priority] [interval_seconds|"cron expr"]
  /goal done|drop <agent> <goal-id>
  /goal pause|resume <agent> <goal-id>  Hold a goal (kept, not run) or put it back on schedule
  /goal notify <agent> <goal-id> [on|off]  Announce this goal's progress and finish
  /goal pattern <agent> <goal-id> [<regex>|clear]  Only announce report lines
                                matching this regex (a deterministic backstop for a
                                skill's own strict-format rule); clear removes it
  /goal text <agent> <goal-id> "<text>"  Reword a goal in place (a template's text is
                                copied at spawn time and never follows it later)
  /notifications [since-id]     What the mesh has announced on its own, and their ids
  /memory <agent>               Show the agent's memory.md
  /procedures <agent> [approve <pattern>|forget <name>]
                                Learned procedures and repeated plans; approve one early
  /improvements [release <id>|depend <id> <on-id>|epic <id> <name>|verify <id> <reason>]
                                The evidence-backed backlog steering evolution;
                                verify records your own check of work no observer measures
  /ideas                        Ideas waiting for your review (the Idea Scout's ideas.md)
  /idea approve|reject <n> [why]  Move one idea to improvements.md, or set it aside
  /idea show <n>                One idea in full
  /idea <text>                  Your own idea: the Scout rewrites it and asks you to approve it
  /idea now <text>              The same, straight into improvements.md once rewritten
  /typed [list|show|validate|approve|degrade|retire|explain|executions|execution|
          cancel|pause|resume|reconcile|disable|enable]
                                Typed procedures: admission, executions, reconciliation
                                (/typed help for the arguments)
  /rules <agent> [add '<json>'|remove <name>|clear]
                                The agent's own forward-chaining rules
  /context <agent>|world        Show context.md
  /grant <agent> <path> <mode>  Grant read or write access
  /revoke <agent> <path>        Revoke access
  /confirm                      Activate the Architect draft
  /cancel                       Discard the Architect draft
  /evolution status             Show the generation and pipeline state
  /evolution start <objective>  Give the Evolver a new objective
  /evolution promote|discard [n]
  /evolution rollback           Return to the last known good generation
  /harness ask "<question>"     Let the model read the project before answering
  /harness do "<objective>" [path]  Let it change files, if harness.allow_write
  /harness status               Queue, workers, and what the last jobs did
  /harness grant <agent> [path] Let it use the harness; no path defaults to
                                its own playground (the project root for system agents)
  /harness revoke <agent>       Take it away
  /learn grant <agent>           Let it write its own skills/*/SKILL.md as it
                                works things out (needs /harness grant too)
  /learn revoke <agent>          Take that away
  /learn status <agent>          Whether it currently has this
  /learn review                  List learn_skill/patch_skill calls awaiting
                                approval (only when harness.skill_write_approval)
  /learn approve|reject <n>      Commit or discard one
  /telegram status [agent]       Whether the bot is connected, and who may use it
  /telegram test [agent]         Ask Telegram whether the configured token works
  /telegram allow|revoke <id> [agent]  Manage which chats may talk to it
  /telegram set <agent> <token>  Give one agent its own private Telegram bot
  /telegram unset <agent>        Take that agent's private bot away
"""
    + OPS_HELP
    + """  /restart                      Restart the mesh into the code now in the tree
  /exit                         Stop EvoMesh
"""
)


def _expanded(raw: str) -> Path:
    """``~`` expansion, kept as its own sync helper for the same reason as
    ``_directory`` below: a ``Path`` call made directly inside an ``async
    def`` is what ASYNC240 objects to."""
    return Path(raw).expanduser()


def _directory(raw: str) -> Path | None:
    """The job root a human typed, or None if it is not a directory.

    Sync on purpose: touching the filesystem from inside the async command
    handler is what ASYNC240 objects to, and the check is one stat call.
    """
    path = Path(raw).expanduser()
    return path if path.is_dir() else None


# Telegram's own bot-download ceiling for getFile -- matched here so the same
# limit is honest on both channels, not a surprise a human only hits from one.
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024

# Kept in sync with document_read's own dispatch (tools/document_read/scripts/
# document_read.py) by hand -- the tool is a subprocess this module never
# imports, so there is no shared source to import this from instead.
DOCUMENT_READ_EXTENSIONS = frozenset({".docx", ".pdf", ".xlsx", ".xlsm", ".csv"})


def _file_size_or_none(path: Path) -> int | None:
    """Sync, called under ``asyncio.to_thread`` -- same reasoning as
    ``_directory`` above. ``None`` for anything that is not a real file,
    covering both "does not exist" and "exists but is a directory" with one
    check the caller does not have to make twice."""
    return path.stat().st_size if path.is_file() else None


def _copy_attachment(source: Path, dest_dir: Path) -> Path:
    """Copy a file into an agent's directory, never overwriting what is
    already there.

    Sync and file-system only, called under ``asyncio.to_thread`` -- same
    reasoning as ``_directory`` above. ``source.name`` (not the raw path
    text) is what gets used as the destination filename: a filename is never
    trusted to *be* a bare filename, whether it came from a Telegram
    document's own name or a path a human typed, so any directory component
    it carries is dropped rather than joined onto ``dest_dir``.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = Path(source.name).name or "attachment"
    stem, suffix = Path(name).stem, Path(name).suffix
    destination = dest_dir / name
    counter = 2
    while destination.exists():
        destination = dest_dir / f"{stem}-{counter}{suffix}"
        counter += 1
    shutil.copy2(source, destination)
    return destination


class ConsoleChannel(OperationsCommands):
    def __init__(
        self,
        environment: Environment,
        output: Output | None = None,
        *,
        locked_agent_id: str | None = None,
    ) -> None:
        self.environment = environment
        self.output = output or Output()
        # A private per-agent bot passes its own agent id here: the
        # conversation can never be pointed at a different agent, and there is
        # no Architect draft flow -- the agent already exists.
        self.locked_agent_id = locked_agent_id
        # Who a /goal add here is for: "human" at a console, an agent's id
        # when a manager runs the command (Goal.requested_by).
        self.actor_id = "human"
        self.selected_agent = locked_agent_id or "architect"
        self.architect = ArchitectInterview()
        self.running = True

    async def run(self) -> None:
        self._banner()
        inputs: asyncio.Queue[str] = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def read_input() -> None:
            while self.running:
                try:
                    text = input("evomesh> ")
                except (EOFError, KeyboardInterrupt):
                    text = "/exit"
                try:
                    loop.call_soon_threadsafe(inputs.put_nowait, text)
                except RuntimeError:
                    return
                if text.strip().lower() == "/exit":
                    return

        threading.Thread(target=read_input, name="evomesh-console-input", daemon=True).start()
        while self.running:
            text = await inputs.get()
            try:
                response = await self.route(text)
            except Exception as exc:  # noqa: BLE001 - a failed command never ends the console
                response = f"Error: {describe(exc)}"
            if response:
                self.output.write(response)

    async def route(self, text: str) -> str:
        text = text.strip()
        if not text:
            return ""
        if not text.startswith("/"):
            return await self._talk(text)
        parts = shlex.split(text)
        command = parts[0].lower()
        handler = getattr(self, f"_command_{command[1:].replace('-', '_')}", None)
        if handler is None:
            return "Unknown command. Type /help."
        result = handler(parts)
        return await result if asyncio.iscoroutine(result) else str(result)

    # -- conversation ---------------------------------------------------

    async def _talk(self, text: str) -> str:
        if self.selected_agent == "architect" and not self.locked_agent_id:
            if not self.architect.answers:
                provider, model = self._default_model()
                self.architect.available_skills = {
                    skill.name: skill.description for skill in self.environment.skills.discover()
                }
                return await self.architect.draft(text, provider, model, self._infer)
            return self.architect.refine(text)
        agent = self.environment.registry.get(self.selected_agent)
        desk = self.environment.manager
        if agent.manager or coordinates(agent):
            # Words, not a model: a "yes" to a waiting command, or "stop" while
            # its repeats keep running -- both answered before any model reads.
            if (answered := await desk.answer_pending(agent.id, text)) is not None:
                return self._reply(agent, answered)
            if stopped := await desk.stop_on_word(agent.id, text):
                return self._reply(agent, stopped)
            # What the human asks for in their own message is theirs to ask:
            # work commands run without approval for this turn only.
            desk.human_turn[agent.id] = True
        try:
            await self.environment.send_message(
                Message(sender_id="human", recipient_id=agent.id, content=text)
            )
            try:
                response = await self.environment.bus.receive("human", wait_seconds=300)
            except TimeoutError:
                language = self.environment.conversations.language(agent.slug)
                return say(language, "timed_out", agent=agent.name)
        finally:
            desk.human_turn.pop(agent.id, None)
        return self._reply(agent, response.content)

    def _reply(self, agent: AgentDefinition, text: str) -> str:
        """An agent's answer. Named where the conversation can be with any
        agent; an agent's own private bot only ever talks to that one, so
        "Manager> " in front of every line there is noise."""
        text = self._resolve_file_references(agent, text)
        return text if self.locked_agent_id else f"{agent.name}> {text}"

    def _resolve_file_references(self, agent: AgentDefinition, text: str) -> str:
        """Rewrite each ``FILE: <relative>`` line an agent's reply carries
        into ``FILE: <absolute>``, resolved against that agent's own
        ``default_harness_root`` -- the one place this mapping is made, so
        neither the desktop chat panel nor anything else reading this text
        has to know the resolution rule (system agent -> project root,
        project_path -> there, otherwise the agent's own playground) to
        find the file the agent meant.
        """
        return self.environment.resolve_files(agent, text)

    async def _infer(self, prompt: str, system: str) -> str:
        if not self.environment.provider_health[0]:
            raise RuntimeError("provider not ready")
        return await self.environment.request_model_inference(prompt, system=system)

    async def attach(self, source: Path) -> str:
        """Land a file in the selected agent's own directory and let it
        react to having received it, the same reactive round trip ``_talk``
        already uses for plain text.

        The destination is whatever ``Environment.default_harness_root``
        already resolves for this agent: a system agent's own project root,
        a human-set ``project_path``, or the agent's own playground --
        exactly "the agent's workspace, or the mesh directory if it has
        none" with no separate resolution rule to keep in sync with that
        one.

        Public (unlike ``_talk``) and takes a real ``Path`` rather than a
        command string on purpose: Telegram already has the file on disk
        once it downloads it, and shelling that back out through
        ``/attach <path>`` would mean round-tripping a Windows path through
        ``shlex.split`` a second time for no reason -- ``_command_attach``
        below is the only caller that still needs the text form, for a
        human typing the path directly.
        """
        if self.selected_agent == "architect" and not self.locked_agent_id:
            return "Select an agent first with /chat <agent>."
        size = await asyncio.to_thread(_file_size_or_none, source)
        if size is None:
            return f"No such file: {source}"
        if size > MAX_ATTACHMENT_BYTES:
            limit_mb = MAX_ATTACHMENT_BYTES // (1024 * 1024)
            return f"{source.name} is too large ({size // (1024 * 1024)} MB, limit {limit_mb} MB)."
        agent = self.environment.registry.get(self.selected_agent)
        dest_dir = self.environment.default_harness_root(agent)
        destination = await asyncio.to_thread(_copy_attachment, source, dest_dir)
        content = f"Human attached a file: {destination.name}"
        if destination.suffix.lower() in DOCUMENT_READ_EXTENSIONS:
            # A nudge, not a command: document_read only reaches the model
            # at all through _respond_through_harness (bdi.py), and even
            # then nothing else here ties "a file arrived" to "read it" --
            # left to inference alone, a small local model is exactly the
            # kind of thing that answers "thanks, got your file" instead of
            # actually opening it. The filename alone is enough for the
            # call: the harness job answering this message is rooted at
            # dest_dir, the same directory the file was just copied into.
            content += (
                f". Use document_read with {{\"path\": \"{destination.name}\"}} "
                "to see its contents before replying."
            )
        await self.environment.send_message(
            Message(
                sender_id="human",
                recipient_id=agent.id,
                content=content,
                metadata={"attachment_path": str(destination)},
            )
        )
        try:
            response = await self.environment.bus.receive("human", wait_seconds=300)
        except TimeoutError:
            return f"Sent {destination.name} to {agent.name}, but it did not respond in time."
        return self._reply(agent, response.content)

    # -- commands -------------------------------------------------------

    def _command_help(self, parts: list[str]) -> str:
        return HELP

    def _command_exit(self, parts: list[str]) -> str:
        self.running = False
        return "Stopping EvoMesh."

    def _command_status(self, parts: list[str]) -> str:
        status = self.environment.status()
        return "\n".join(f"{key}: {value}" for key, value in status.items())

    def _command_agents(self, parts: list[str]) -> str:
        states = self.environment.runtime_states()
        rows: list[str] = []
        agents = self.environment.registry.all()
        if len(parts) > 1:
            # "/agents Marketing Auditor": that one. The name was ignored and
            # the whole roster came back -- found live, a Manager asked three
            # times for one agent, got everyone, and its job was capped.
            agents = [self.environment.registry.get(" ".join(parts[1:]))]
        for agent in agents:
            state = states[agent.id]
            detail = state.last_error or state.last_outcome
            muted = " (muted)" if agent.muted else ""
            rows.append(
                f"{agent.name} [{agent_label(agent.type)}] {agent.status}/{state.phase}{muted} "
                f"{agent.provider}:{agent.model_name} cycles={state.cycles}\n"
                f"    goal: {state.goal or 'none'}\n"
                f"    last: {detail or 'nothing yet'}"
            )
        return "\n".join(rows)

    def _command_requests(self, parts: list[str]) -> str:
        """/requests [agent] [n]: what was asked of whom, and how it went."""
        ledger = self.environment.requests
        limit = 20
        if len(parts) > 1 and parts[-1].isdigit():
            limit, parts = int(parts[-1]), parts[:-1]
        if len(parts) > 1:
            agent = self.environment.registry.get(" ".join(parts[1:]))
            text = ledger.render(agent.id, agent.name, limit=limit)
        else:
            text = "\n".join(request.line() for request in ledger.latest(limit))
        return text or "No requests yet."

    def _command_skills(self, parts: list[str]) -> str:
        query = " ".join(parts[1:])
        found = self.environment.skills.discover(query)
        if not found:
            return "No skills match." if query else "No skills installed."
        return "\n".join(f"{skill.name}: {skill.description}" for skill in found)

    async def _command_skill(self, parts: list[str]) -> str:
        usage = 'Usage: /skill show <name>  |  /skill install <path-or-url-or-directory>'
        if len(parts) < 3:
            return usage
        action, target = parts[1].lower(), parts[2]
        if action == "show":
            try:
                return await self.environment.skills.read(target)
            except MissingSkillError:
                return f"There is no skill called {target}."
        if action == "install":
            try:
                source = Path(target)
                if target.startswith(("http://", "https://")):
                    async with httpx.AsyncClient(timeout=15) as client:
                        response = await client.get(target)
                        response.raise_for_status()
                        text = response.text
                    definition = await self.environment.skills.install(text, created_by="console")
                elif await asyncio.to_thread(source.is_dir):
                    # A group of commands, not only a description: the whole
                    # directory -- SKILL.md and whatever scripts it names --
                    # is installed as one unit.
                    definition = await self.environment.skills.install_directory(
                        source, created_by="console"
                    )
                elif await asyncio.to_thread(source.is_file):
                    text = await asyncio.to_thread(source.read_text, encoding="utf-8")
                    definition = await self.environment.skills.install(text, created_by="console")
                else:
                    return f"{target} is not a file or directory."
            except (httpx.HTTPError, InvalidSkillError, OSError, UnicodeDecodeError) as exc:
                return f"Could not install the skill: {describe(exc)}"
            return f"Installed '{definition.name}': {definition.description} ({definition.path})"
        return usage

    async def _command_learn(self, parts: list[str]) -> str:
        usage = (
            "Usage: /learn grant <agent>  |  /learn revoke <agent>  |  "
            "/learn status <agent>  |  /learn review  |  /learn approve <n>  |  "
            "/learn reject <n>"
        )
        action = parts[1].lower() if len(parts) > 1 else ""
        if action == "review":
            pending = self.environment.pending_skill_writes
            if not pending:
                return "Nothing is staged for review."
            rows = [
                f"#{write.number} [{write.kind}] {write.summary} "
                f"(by {self.environment.registry.get(write.agent_id).name})"
                for write in sorted(pending.values(), key=lambda w: w.number)
            ]
            return "\n".join(rows) + "\n\n/learn approve <n>  |  /learn reject <n>"
        if action in ("approve", "reject") and len(parts) > 2 and parts[2].isdigit():
            number = int(parts[2])
            if action == "approve":
                try:
                    definition = await self.environment.approve_skill_write(number)
                except MissingSkillError as exc:
                    return str(exc)
                except (InvalidSkillError, ValueError) as exc:
                    return f"Could not approve #{number}: {describe(exc)}"
                return f"Approved #{number}: '{definition.name}' ({definition.path})"
            try:
                discarded = self.environment.reject_skill_write(number)
            except MissingSkillError as exc:
                return str(exc)
            return f"Rejected #{number}: {discarded.summary}."
        if len(parts) < 3:
            return usage
        agent = self.environment.registry.get(parts[2])
        if action == "grant":
            agent.can_learn_skills = True
            await self.environment.repository.save_agent(agent)
            note = "" if agent.harness_root else " (it also needs /harness grant to use it)"
            return f"{agent.name} may now write its own skills with learn_skill{note}."
        if action == "revoke":
            agent.can_learn_skills = False
            await self.environment.repository.save_agent(agent)
            return f"{agent.name} may no longer write its own skills."
        if action == "status":
            state = "granted" if agent.can_learn_skills else "not granted"
            return f"{agent.name}: skill-authoring access is {state}."
        return usage

    def _command_tools(self, parts: list[str]) -> str:
        query = " ".join(parts[1:])
        found = self.environment.tools.discover(query)
        if not found:
            return "No custom tools match." if query else "No custom tools installed."
        allow = self.environment.settings.harness.shell_programs()
        rows = []
        for tool in found:
            try:
                active = custom_tool_program(tool) in allow
            except ValueError:
                active = False
            flag = "" if active else " (inactive: its command is not in harness.shell_allow)"
            rows.append(f"{tool.name}: {tool.description}{flag}")
        return "\n".join(rows)

    async def _command_tool(self, parts: list[str]) -> str:
        usage = (
            "Usage: /tool show <name>  |  /tool install <path-or-url-or-directory>  |  "
            "/tool refresh  |  /tool validate <directory-or-name>  |  /tool rollback <name>  |  "
            "/tool grant|revoke <agent> <tool>"
        )
        if len(parts) == 2 and parts[1].lower() == "refresh":
            report = await self.environment.tools.refresh()
            return report.render("tools")
        if len(parts) == 4 and parts[1].lower() in ("grant", "revoke"):
            return await self._tool_grant(parts[1].lower(), parts[2], parts[3])
        if len(parts) < 3:
            return usage
        action, target = parts[1].lower(), parts[2]
        if action == "validate":
            return await self._tool_validate(target)
        if action == "rollback":
            try:
                definition = await self.environment.tools.rollback(target)
            except (InvalidToolError, OSError, UnicodeDecodeError) as exc:
                return f"Could not roll back {target}: {describe(exc)}"
            return f"Rolled back '{definition.name}' to its previous version ({definition.path})."
        if action == "show":
            try:
                return await self.environment.tools.read(target)
            except MissingToolError:
                return f"There is no tool called {target}."
        if action == "install":
            try:
                source = Path(target)
                if target.startswith(("http://", "https://")):
                    async with httpx.AsyncClient(timeout=15) as client:
                        response = await client.get(target)
                        response.raise_for_status()
                        text = response.text
                    definition = await self.environment.tools.install(text, created_by="console")
                elif await asyncio.to_thread(source.is_dir):
                    definition = await self.environment.tools.install_directory(
                        source, created_by="console"
                    )
                elif await asyncio.to_thread(source.is_file):
                    text = await asyncio.to_thread(source.read_text, encoding="utf-8")
                    definition = await self.environment.tools.install(text, created_by="console")
                else:
                    return f"{target} is not a file or directory."
            except (httpx.HTTPError, InvalidToolError, OSError, UnicodeDecodeError) as exc:
                return f"Could not install the tool: {describe(exc)}"
            allow = self.environment.settings.harness.shell_programs()
            try:
                active = custom_tool_program(definition) in allow
            except ValueError:
                active = False
            note = "" if active else " -- add its program to harness.shell_allow to activate it"
            capability = tool_capability(
                definition, self.environment.tools.directory(definition), allow
            )
            if capability.state == State.MISSING_DEPENDENCY:
                note += " -- not usable yet: " + "; ".join(capability.problems)
            return (
                f"Installed '{definition.name}': {definition.description} "
                f"({definition.path}){note}"
            )
        return usage

    async def _tool_validate(self, target: str) -> str:
        """Check a bundle directory -- or an installed tool by name -- the
        way install would, plus its dependencies, without installing it."""
        tools = self.environment.tools
        source = Path(target)
        try:
            if await asyncio.to_thread(source.is_dir):
                definition = await tools.validate_directory(source)
                tool_dir = source
            else:
                definition = tools.get(target)
                tool_dir = tools.directory(definition)
        except MissingToolError:
            return f"{target} is neither a tool directory nor an installed tool."
        except (InvalidToolError, OSError, UnicodeDecodeError) as exc:
            return f"Invalid: {describe(exc)}"
        allow = self.environment.settings.harness.shell_programs()
        capability = tool_capability(definition, tool_dir, allow)
        problems = [
            *capability.problems,
            *await check_python_requirements(definition, tool_dir),
        ]
        verdict = "valid" if not problems else "valid, with problems"
        lines = [f"{definition.name}: {verdict} ({capability.state})"]
        lines += [f"  - {problem}" for problem in problems]
        return "\n".join(lines)

    async def _tool_grant(self, action: str, agent_name: str, tool: str) -> str:
        """Edit one agent's explicit tool list. An agent on the legacy
        default (tools unset: every tool) is first given that default
        written out, so a grant never narrows and a revoke removes one."""
        environment = self.environment
        agent = environment.registry.get(agent_name)
        installed = [definition.name for definition in environment.tools.discover()]
        if action == "grant" and tool not in installed:
            return f"There is no tool called {tool}."
        if agent.tools is None:
            names = [] if agent.type == "system" else sorted(installed)
        else:
            names = list(agent.tools)
        if action == "grant" and tool not in names:
            names.append(tool)
        if action == "revoke":
            names = [name for name in names if name != tool]
        agent.tools = names
        await environment.repository.save_agent(agent)
        return f"{agent.name} may use tools: {', '.join(names) or 'none'}."

    def _command_agent_templates(self, parts: list[str]) -> str:
        query = " ".join(parts[1:])
        found = self.environment.agent_templates.discover(query)
        if not found:
            return "No agent templates match." if query else "No agent templates installed."
        return "\n".join(f"{item.name}: {item.description}" for item in found)

    async def _command_agent_template(self, parts: list[str]) -> str:
        usage = (
            "Usage: /agent-template show <name>  |  /agent-template install <directory>  |  "
            "/agent-template spawn <template> [name] [--provider p] [--model m] "
            "[--telegram token] [--project path]"
        )
        if len(parts) < 3:
            return usage
        action, target = parts[1].lower(), parts[2]
        if action == "show":
            try:
                template = self.environment.agent_templates.get(target)
            except MissingAgentTemplateError:
                return f"There is no agent template called {target}."
            return await asyncio.to_thread(
                (self.environment.agent_templates.root / template.path).read_text, encoding="utf-8"
            )
        if action == "install":
            source = Path(target)
            if not await asyncio.to_thread(source.is_dir):
                return f"{target} is not a directory."
            try:
                template = await self.environment.agent_templates.install_directory(
                    source, created_by="console"
                )
            except (InvalidAgentTemplateError, OSError, UnicodeDecodeError) as exc:
                return f"Could not install the agent template: {describe(exc)}"
            return f"Installed template '{template.name}': {template.description} ({template.path})"
        if action == "spawn":
            options = {"provider": None, "model": None, "telegram": "", "project": None}
            positional: list[str] = []
            index = 3
            while index < len(parts):
                token = parts[index]
                if (
                    token in {"--provider", "--model", "--telegram", "--project"}
                    and index + 1 < len(parts)
                ):
                    options[token[2:]] = parts[index + 1]
                    index += 2
                else:
                    positional.append(token)
                    index += 1
            agent_name = positional[0] if positional else None
            if options["project"] is not None and _directory(options["project"]) is None:
                return f"{options['project']} is not a directory."
            try:
                definition = await self.environment.agent_templates.instantiate(
                    self.environment,
                    target,
                    agent_name=agent_name,
                    provider=options["provider"],
                    model=options["model"],
                    telegram_token=options["telegram"] or "",
                    project_path=options["project"],
                )
            except MissingAgentTemplateError:
                return f"There is no agent template called {target}."
            started = definition.id in self.environment.runtimes
            bot = " with its own Telegram bot" if definition.telegram else ""
            project = f", working in {definition.project_path}" if definition.project_path else ""
            return (
                f"Agent '{definition.name}' spawned from template '{target}'{bot}{project}, "
                f"using {definition.provider}:{definition.model_name}. "
                f"{'Its cycle loop is running.' if started else 'It is not running yet.'}"
            )
        return usage

    async def _command_models(self, parts: list[str]) -> str:
        provider = parts[1] if len(parts) > 1 else self._default_model()[0]
        models = await self.environment.available_models(provider)
        return f"Models on {provider}:\n" + "\n".join(models)

    def _command_chat(self, parts: list[str]) -> str:
        if self.locked_agent_id:
            agent = self.environment.registry.get(self.locked_agent_id)
            return f"This bot only talks to {agent.name}."
        if len(parts) != 2:
            return "Usage: /chat <agent>"
        agent = self.environment.registry.get(parts[1])
        self.selected_agent = agent.id
        return f"Talking to {agent.name}."

    async def _command_attach(self, parts: list[str]) -> str:
        if len(parts) != 2:
            return "Usage: /attach <path>"
        return await self.attach(_expanded(parts[1]))

    async def _command_confirm(self, parts: list[str]) -> str:
        definition = self.architect.confirm()
        await self.environment.register_agent(definition)
        started = ""
        if definition.provider in self.environment.providers:
            await self.environment.start_agent(definition.id)
            started = " Its cycle loop is running."
        self.selected_agent = definition.id
        goal = definition.mind.goals[0].description if definition.mind.goals else "none"
        return (
            f"Agent '{definition.name}' activated with "
            f"{definition.provider}:{definition.model_name}.{started}\n"
            f"First goal: {goal}"
        )

    def _command_cancel(self, parts: list[str]) -> str:
        self.architect = ArchitectInterview()
        return "Draft discarded."

    async def _command_model(self, parts: list[str]) -> str:
        if len(parts) not in {3, 4}:
            return "Usage: /model <agent> <model> [provider]"
        agent_name, model = parts[1], parts[2]
        current = self.environment.registry.get(agent_name)
        provider = parts[3] if len(parts) == 4 else current.provider
        definition = await self.environment.configure_agent_model(agent_name, provider, model)
        return (
            f"Agent '{definition.name}' now uses "
            f"{definition.provider}:{definition.model_name}."
        )

    async def _command_num_ctx(self, parts: list[str]) -> str:
        if len(parts) != 3:
            return "Usage: /num-ctx <agent> <n>|clear"
        agent_name, value = parts[1], parts[2]
        if value.lower() == "clear":
            definition = await self.environment.configure_agent_num_ctx(agent_name, None)
            resolved = self.environment.num_ctx_for(definition)
            return (
                f"Agent '{definition.name}' no longer overrides its context window "
                f"(now {resolved or 'unset'}, from {definition.provider}'s own setting)."
            )
        if not value.isdigit() or int(value) <= 0:
            return "num_ctx must be a positive integer, or 'clear'."
        definition = await self.environment.configure_agent_num_ctx(agent_name, int(value))
        return f"Agent '{definition.name}' now uses a context window of {definition.num_ctx}."

    async def _command_agent(self, parts: list[str]) -> str:
        usage = (
            "Usage: /agent start|stop|mute|unmute|delete <agent> [wipe]  |  "
            "/agent project <agent> <path>|clear  |  "
            '/agent self-check <agent> "<command>"|clear'
        )
        if len(parts) not in (3, 4):
            return usage
        action, agent_name = parts[1].lower(), parts[2]
        if action == "delete":
            wipe = len(parts) == 4 and parts[3].lower() == "wipe"
            try:
                definition = await self.environment.delete_agent(
                    agent_name, wipe_workspace=wipe
                )
            except ValueError as exc:
                return str(exc)
            suffix = " and its workspace deleted" if wipe else " (workspace kept on disk)"
            return f"Agent '{definition.name}' deleted{suffix}."
        if action == "project":
            if len(parts) != 4:
                return usage
            definition = self.environment.registry.get(agent_name)
            value = parts[3]
            if value.lower() == "clear":
                definition.project_path = ""
                definition.touch()
                await self.environment.repository.save_agent(definition)
                return (
                    f"Agent '{definition.name}' no longer has a configured project -- "
                    "/harness grant (with no path) will use its own playground again."
                )
            target = _directory(value)
            if target is None:
                return f"{value} is not a directory."
            definition.project_path = str(target)
            definition.touch()
            await self.environment.repository.save_agent(definition)
            return (
                f"Agent '{definition.name}' now works in {target}. This does not by itself "
                f'move an existing harness grant -- run /harness grant "{definition.name}" '
                "to (re-)grant it there."
            )
        if action == "self-check":
            if len(parts) != 4:
                return usage
            definition = self.environment.registry.get(agent_name)
            value = parts[3]
            if value.lower() == "clear":
                definition.self_check_command = None
                definition.touch()
                await self.environment.repository.save_agent(definition)
                mesh_wide = self.environment.settings.harness.self_check_command
                return (
                    f"Agent '{definition.name}' now follows the mesh-wide self-check "
                    f"({mesh_wide or 'off'}) again instead of its own."
                )
            definition.self_check_command = value
            definition.touch()
            await self.environment.repository.save_agent(definition)
            state = f'"{value}"' if value else "off (empty command)"
            return (
                f"Agent '{definition.name}' now self-checks its own writing jobs with "
                f"{state}, regardless of the mesh-wide setting."
            )
        if len(parts) != 3:
            return usage
        definition = self.environment.registry.get(agent_name)
        if action == "start":
            definition.status = AgentStatus.ACTIVE
            await self.environment.start_agent(definition.id)
        elif action == "stop":
            await self.environment.stop_agent(definition.id)
        elif action in ("mute", "unmute"):
            definition = await self.environment.configure_agent_muted(
                definition.id, action == "mute"
            )
            state = "muted" if definition.muted else "unmuted"
            return f"Agent '{definition.name}' {state}; it keeps running, just stays quiet."
        else:
            return usage
        return f"Agent '{definition.name}' {action}ed."

    async def _command_cycle(self, parts: list[str]) -> str:
        if len(parts) != 2:
            return "Usage: /cycle <agent>"
        outcome = await self.environment.cycle_agent(parts[1])
        lines = [f"cycle: {outcome.summary}"]
        if outcome.step:
            lines.append(f"step: {outcome.step}")
        if outcome.fact:
            lines.append(f"remembered: {outcome.fact}")
        return "\n".join(lines)

    def _command_goals(self, parts: list[str]) -> str:
        if len(parts) != 2:
            return "Usage: /goals <agent>"
        definition = self.environment.registry.get(parts[1])
        if not definition.mind.goals:
            return f"{definition.name} has no goals."
        rows = []
        for goal in definition.mind.goals:
            flag = " (recurring)" if goal.recurring else ""
            if (asker := requester_of(goal)) and asker != definition.id:
                flag += f" (from {self._agent_name(asker)})"
            rows.append(
                f"{goal.id} [{'paused' if goal.blocked_reason == PAUSED else goal.status}]"
                f" p{goal.priority}{flag} {goal.description}"
                + (f"\n    last: {goal.notes[-1]}" if goal.notes else "")
            )
        return "\n".join(rows)

    def _agent_name(self, agent_id: str) -> str:
        if agent_id == "human":
            return "you"
        try:
            return self.environment.registry.get(agent_id).name
        except KeyError:
            return agent_id

    async def _command_goal(self, parts: list[str]) -> str:
        if len(parts) < 4:
            return (
                'Usage: /goal add <agent> "<text>" [priority] [interval_seconds|"cron expr"]'
                "  |  /goal done|drop|pause|resume <agent> <id>"
                "  |  /goal notify <agent> <id> [on|off]"
                "  |  /goal pattern <agent> <id> [<regex>|clear]"
                '  |  /goal text <agent> <id> "<new text>"'
            )
        action, agent_name = parts[1].lower(), parts[2]
        definition = self.environment.registry.get(agent_name)
        if action == "add":
            priority = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 5
            interval: int | None = None
            cron_expression: str | None = None
            if len(parts) > 5:
                schedule = parts[5]
                if schedule.isdigit():
                    interval = int(schedule)
                else:
                    try:
                        cron.parse(schedule)
                    except cron.InvalidCronError as error:
                        return f"Bad schedule: {error}"
                    cron_expression = schedule
            # An interval or a cron schedule implies recurring: a standing
            # check that permanently gives up after max_attempts failures
            # defeats the reason it was given a schedule in the first place.
            # Drop it by hand with /goal drop if it should stop.
            goal = GoalManager(definition.mind).create(
                parts[3],
                priority=priority,
                interval_seconds=interval,
                cron_expression=cron_expression,
                recurring=bool(interval or cron_expression),
                requested_by=self.actor_id,
            )
            message = f"Added goal {goal.id} to {definition.name}."
            if interval:
                message += (
                    f" Re-checked every {interval}s, independent of the agent's own "
                    f"cycle_seconds -- everything else it does keeps its normal pace."
                )
            elif cron_expression:
                next_at = goal.next_attempt_at
                when = f"{next_at:%Y-%m-%d %H:%M} UTC" if next_at else "unknown"
                message += (
                    f" Triggers on schedule '{cron_expression}', next at {when} -- "
                    f"independent of the agent's own cycle_seconds."
                )
        elif action in {"pause", "resume"}:
            goal = definition.mind.goal(parts[3])
            manager = GoalManager(definition.mind)
            if action == "pause":
                changed = manager.pause(goal)
                message = (
                    f"Goal {goal.id} is paused: kept with its schedule, but it will not "
                    f"run until /goal resume {definition.name} {goal.id}."
                    if changed
                    else f"Goal {goal.id} is {goal.status} and cannot be paused."
                )
            else:
                changed = manager.resume(goal)
                message = (
                    f"Goal {goal.id} is back on its schedule ({goal.status})."
                    if changed
                    else f"Goal {goal.id} is not paused."
                )
        elif action in {"done", "drop"}:
            goal = definition.mind.goal(parts[3])
            manager = GoalManager(definition.mind)
            if action == "done":
                goal.recurring = False
                manager.complete(goal, human_override=True)
            else:
                manager.cancel(goal, "dropped by human")
            message = f"Goal {goal.id} marked {goal.status}."
        elif action == "notify":
            goal = definition.mind.goal(parts[3])
            goal.notify = not (len(parts) > 4 and parts[4].lower() in {"off", "false", "0"})
            state = "will" if goal.notify else "will no longer"
            message = f"Goal {goal.id} {state} announce its progress and when it finishes."
        elif action == "pattern":
            # See Goal.report_pattern (contracts.py): a recurring goal spawned
            # from a template picks this up at instantiate() time, but a goal
            # added ad hoc (this very command) or one that existed before its
            # template gained a report_pattern has no way back to one without
            # this -- the same gap /goal notify closes for the notify flag.
            goal = definition.mind.goal(parts[3])
            if len(parts) <= 4 or parts[4].lower() in {"clear", "none", "off"}:
                goal.report_pattern = None
                message = f"Goal {goal.id} no longer filters its report through a pattern."
            else:
                pattern = parts[4]
                try:
                    re.compile(pattern)
                except re.error as error:
                    return f"Bad pattern: {error}"
                goal.report_pattern = pattern
                message = f"Goal {goal.id} will only announce report lines matching {pattern!r}."
        elif action == "text":
            # A template's goal text is copied at spawn time, so an agent
            # keeps the old wording forever once its template changes -- found
            # 2026-10-31: NewsAnalyzer's goal still told it to keep its own
            # "already assessed" list after news_fetch learned "unseen".
            goal = definition.mind.goal(parts[3])
            if len(parts) <= 4 or not parts[4].strip():
                return f'Usage: /goal text {definition.name} {goal.id} "<new text>"'
            goal.description = parts[4].strip()
            message = f"Goal {goal.id} now reads: {goal.description}"
        else:
            return "Goal action must be add, done, drop, pause, resume, notify, pattern, or text."
        definition.touch()
        await self.environment.repository.save_agent(definition)
        return message

    def _command_notifications(self, parts: list[str]) -> str:
        """Pull what Telegram gets pushed, for a channel with no push of its
        own -- the desktop Control Center polls this with the last id it
        saw, same as it already polls /ping."""
        since = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
        entries = [item for item in self.environment.announcement_log if item[0] > since]
        if not entries:
            return f"No new notifications since {since}."
        return "\n".join(
            f"{item_id}\t{when.isoformat()}\t{text}" for item_id, when, text in entries
        )

    def _command_beliefs(self, parts: list[str]) -> str:
        if len(parts) != 2:
            return "Usage: /beliefs <agent>"
        definition = self.environment.registry.get(parts[1])
        beliefs = sorted(definition.mind.beliefs, key=lambda item: item.updated_at)
        if not beliefs:
            return f"{definition.name} holds no beliefs yet."
        return "\n".join(
            f"{item.key}: {item.statement}"
            + (f"  ({item.source})" if item.source != "self" else "")
            for item in beliefs
        )

    def _command_intentions(self, parts: list[str]) -> str:
        if len(parts) != 2:
            return "Usage: /intentions <agent>"
        definition = self.environment.registry.get(parts[1])
        if not definition.mind.intentions:
            return f"{definition.name} has committed to nothing yet."
        rows: list[str] = []
        for item in definition.mind.intentions[-4:]:
            try:
                goal = definition.mind.goal(item.goal_id).description
            except KeyError:
                goal = "(goal no longer exists)"
            rows.append(
                f"[{item.status}] plan '{item.plan}' for: {goal}\n"
                + "\n".join(f"    {step.render()}" for step in item.steps)
            )
        return "\n".join(rows)

    async def _command_memory(self, parts: list[str]) -> str:
        if len(parts) != 2:
            return "Usage: /memory <agent>"
        definition = self.environment.registry.get(parts[1])
        memory = self.environment.memory_for(definition)
        await memory.ensure()
        return f"{memory.memory_path}\n\n{await memory.read_memory(4000)}"

    async def _command_procedures(self, parts: list[str]) -> str:
        """What an agent learned to do without a planning call, and the
        repeated plans a human may approve before they earn it on their own."""
        if len(parts) not in {2, 4} or (len(parts) == 4 and parts[2] not in {"approve", "forget"}):
            return "Usage: /procedures <agent> [approve <pattern>|forget <name>]"
        definition = self.environment.registry.get(parts[1])
        mind = definition.mind
        if len(parts) == 4:
            if parts[2] == "forget":
                if mind.procedures.pop(parts[3], None) is None:
                    return f"{definition.name} has no procedure named {parts[3]}."
                message = f"{definition.name} forgot {parts[3]}."
            else:
                procedure = ProcedureLearner().promote(mind, parts[3], human_approved=True)
                if procedure is None:
                    return f"No successful trace with pattern {parts[3]} to approve."
                message = f"Approved {procedure.name}: {len(procedure.steps)} step(s)."
            definition.touch()
            await self.environment.repository.save_agent(definition)
            return message
        learned = [
            f"  {item.name}{' (approved)' if item.approved else ''}: "
            f"{item.successes} ok / {item.failures} failed -- {item.trigger}"
            for item in mind.procedures.values()
        ]
        counts: dict[str, tuple[int, int, str]] = {}
        for trace in mind.execution_traces:
            ok, bad, _ = counts.get(trace.pattern, (0, 0, ""))
            counts[trace.pattern] = (
                ok + trace.succeeded,
                bad + (not trace.succeeded),
                trace.context_signature,
            )
        known = {item.pattern for item in mind.procedures.values()}
        pending = [
            f"  {pattern}: {ok} ok / {bad} failed -- {signature}"
            for pattern, (ok, bad, signature) in counts.items()
            if pattern not in known
        ]
        return (
            f"{definition.name} learned procedures:\n"
            + ("\n".join(learned) or "  none")
            + "\nrepeated plans not yet learned:\n"
            + ("\n".join(pending) or "  none")
        )

    async def _command_ideas(self, parts: list[str]) -> str:
        book = self.environment.ideas
        pending = book.pending()
        if not pending:
            return f"No ideas wait for review. ({book.path})"
        lines = [f"{len(pending)} idea(s) wait for review -- /idea approve|reject <n>:"]
        for idea in pending:
            steps = f", {len(idea.item.steps)} step(s)" if idea.item.steps else ""
            lines.append(f"  #{idea.number} {idea.title} (from {idea.source}{steps})")
            if idea.preview:
                lines.append(f"      tried: {idea.preview}")
        return "\n".join(lines)

    async def _command_idea(self, parts: list[str]) -> str:
        """Decide an idea, read one, or hand the Scout one of your own."""
        book = self.environment.ideas
        usage = "Usage: /idea approve|reject <n> [why] | /idea show <n> | /idea [now] <text>"
        action = parts[1].lower() if len(parts) > 1 else ""
        if action in {"approve", "reject", "show"}:
            if len(parts) < 3 or not parts[2].lstrip("#").isdigit():
                return usage
            number = int(parts[2].lstrip("#"))
            if action == "show":
                idea = book.get(number)
                return idea.chat_text() if idea is not None else f"There is no idea #{number}."
            actor = "human:console"
            if action == "approve":
                reply = await book.approve(number, actor)
            else:
                reply = await book.reject(number, actor, " ".join(parts[3:]))
            self.environment.wake_ideas()
            return reply
        direct = action == "now"
        text = " ".join(parts[2:] if direct else parts[1:]).strip()
        if len(text) < 12:
            return usage
        if not await self.environment.submit_idea(
            text, source="human", direct=direct, sender_id="human"
        ):
            return "There is no Idea Scout running to write it up."
        where = "straight into improvements.md" if direct else "back to you for approval"
        return f"Sent to the Idea Scout: it will rewrite it and put it {where}."

    async def _command_improvements(self, parts: list[str]) -> str:
        """The evidence-backed improvement backlog that steers evolution."""
        control = self.environment.improvements
        if len(parts) == 3 and parts[1] == "release":
            item = control.backlog.items.get(parts[2])
            if item is None:
                return f"No improvement {parts[2]}."
            # A human looked at it: it may be worked again, with a fresh budget.
            item.status = ImprovementStatus.READY
            item.rejection_reason = ""
            for work_id in item.work_item_ids:
                if (work := control.backlog.work_items.get(work_id)) is not None:
                    work.status = WorkStatus.CANCELLED
            await control.save()
            return f"Improvement {item.id} is ready to be worked again."
        if len(parts) == 4 and parts[1] in {"depend", "epic"}:
            item = control.backlog.items.get(parts[2])
            if item is None:
                return f"No improvement {parts[2]}."
            if parts[1] == "epic":
                item.epic = parts[3]
                message = f"Improvement {item.id} is part of epic {parts[3]}."
            else:
                try:
                    control.set_dependency(item.id, parts[3])
                except ValueError as exc:
                    return f"Refused: {exc}"
                message = f"Improvement {item.id} now waits for {parts[3]} to be verified."
            await control.save()
            return message
        if len(parts) >= 4 and parts[1] == "verify":
            if parts[2] not in control.backlog.items:
                return f"No improvement {parts[2]}."
            try:
                item = await control.verify(
                    parts[2], actor="operator:console", reason=" ".join(parts[3:])
                )
            except ValueError as exc:
                return f"Refused: {exc}"
            return f"Improvement {item.id} is verified by {item.verified_by}."
        if len(parts) != 1:
            return (
                "Usage: /improvements [release <id>|depend <id> <on-id>|epic <id> <name>"
                "|verify <id> <reason>]"
            )
        return control.summary()

    async def _command_typed(self, parts: list[str]) -> str:
        """Typed procedures: admission, executions and reconciliation, as the
        human at this console (closure plan 21)."""
        return await ProcedureOperator(self.environment).run(parts)

    async def _command_rules(self, parts: list[str]) -> str:
        """An agent's own forward-chaining rules: list, add one (JSON in
        rules.rule_from_config's shape, refused if malformed), or clear."""
        usage = "Usage: /rules <agent> [add '<json>'|remove <name>|clear]"
        if len(parts) < 2:
            return usage
        definition = self.environment.registry.get(parts[1])
        if len(parts) == 2:
            return "\n".join(
                f"{item.get('name')}: {json.dumps(item, ensure_ascii=False)}"
                for item in definition.rules
            ) or f"{definition.name} has no rules of its own."
        action = parts[2]
        if action == "add" and len(parts) > 3:
            try:
                raw = json.loads(" ".join(parts[3:]))
                rule = rule_from_config(raw)
            except (json.JSONDecodeError, ValueError, AttributeError) as exc:
                return f"Rule refused: {exc}"
            definition.rules = [
                item for item in definition.rules if item.get("name") != rule.name
            ] + [raw]
            message = f"{definition.name} now runs rule {rule.name!r}."
        elif action == "remove" and len(parts) == 4:
            kept = [item for item in definition.rules if item.get("name") != parts[3]]
            if len(kept) == len(definition.rules):
                return f"{definition.name} has no rule named {parts[3]}."
            definition.rules = kept
            message = f"Removed rule {parts[3]!r}."
        elif action == "clear" and len(parts) == 3:
            definition.rules = []
            message = f"Cleared {definition.name}'s rules."
        else:
            return usage
        definition.touch()
        await self.environment.repository.save_agent(definition)
        return message

    async def _command_context(self, parts: list[str]) -> str:
        if len(parts) != 2:
            return "Usage: /context <agent>|world"
        if parts[1].lower() == "world":
            await self.environment.refresh_world()
            return f"{self.environment.world.path}\n\n{await self.environment.world.read(4000)}"
        definition = self.environment.registry.get(parts[1])
        memory = self.environment.memory_for(definition)
        await memory.ensure()
        return f"{memory.context_path}\n\n{await memory.read_context(4000)}"

    async def _command_grant(self, parts: list[str]) -> str:
        if len(parts) < 4:
            return "Usage: /grant <agent> <path> read|write"
        agent = self.environment.registry.get(parts[1])
        mode = parts[-1].lower()
        path = " ".join(parts[2:-1])
        if mode not in {"read", "write"}:
            return "Mode must be read or write."
        await self.environment.grant_access(
            FilesystemGrant(agent_id=agent.id, path=path, read=True, write=mode == "write")
        )
        return f"Granted {mode} access to {self.environment.permissions.normalize(path)}."

    async def _command_revoke(self, parts: list[str]) -> str:
        if len(parts) < 3:
            return "Usage: /revoke <agent> <path>"
        agent = self.environment.registry.get(parts[1])
        path = " ".join(parts[2:])
        await self.environment.revoke_access(agent.id, path)
        return f"Revoked access to {self.environment.permissions.normalize(path)}."

    async def _command_harness(self, parts: list[str]) -> str:
        settings = self.environment.settings.harness
        if not settings.enabled:
            return (
                "The harness is off. Set harness.enabled: true in evomesh.yaml "
                "and restart the mesh."
            )
        action = parts[1].lower() if len(parts) > 1 else ""
        if action == "status":
            queue = self.environment.harness_queue
            workers = sum(1 for w in self.environment.harness_workers if w.lane == "background")
            priority_workers = sum(
                1 for w in self.environment.harness_workers if w.lane == "priority"
            )
            rows = [job.describe() for job in queue.recent()]
            return (
                f"workers: {workers} (+{priority_workers} priority), "
                f"open jobs: {len(queue.open_jobs())}\n"
                + ("\n".join(f"  {row}" for row in rows) if rows else "  no jobs yet")
                + "\nThe queue is not durable: stopping the mesh cancels what is in it."
            )
        if action in ("grant", "revoke") and len(parts) > 2:
            agent = self.environment.registry.get(parts[2])
            if action == "revoke":
                agent.harness_root = ""
                await self.environment.repository.save_agent(agent)
                return f"{agent.name} may no longer submit harness jobs."
            if len(parts) > 3:
                root = _directory(parts[3])
                if root is None:
                    return f"{parts[3]} is not a directory."
            elif agent.type == "system":
                root = self.environment.project_root
            elif agent.project_path:
                # A human pointed this agent at a real project (/agent
                # project) -- that beats its own mesh-managed playground the
                # same way an explicit path above would.
                root = Path(agent.project_path)
            else:
                # No path named, and this is not a system agent: its own
                # playground, never this project's own source tree, is what
                # "let it use the harness" should default to.
                root = await self.environment.memory_for(agent).ensure_playground()
            agent.harness_root = str(root)
            await self.environment.repository.save_agent(agent)
            await self.environment.grant_access(
                FilesystemGrant(
                    agent_id=agent.id,
                    path=str(root),
                    read=True,
                    write=settings.allow_write,
                )
            )
            return f"{agent.name} may now submit harness jobs in {root}."
        if action == "job" and len(parts) > 2 and parts[2].isdigit():
            job = self.environment.harness_queue.jobs.get(int(parts[2]))
            return job.describe() if job else f"There is no job {parts[2]}."
        if action not in ("ask", "do") or len(parts) < 3:
            return (
                'Usage: /harness ask "<question>"  |  /harness do "<objective>" [path]'
                "  |  /harness status  |  /harness job <n>"
            )
        if action == "do" and not settings.allow_write:
            return (
                "The harness may not change files. Set harness.allow_write: true "
                "in evomesh.yaml and restart the mesh."
            )
        provider_name = self.environment.settings.models.default_provider
        provider = self.environment.providers.get(provider_name)
        if provider is None:
            return f"Provider '{provider_name}' is not configured."
        provider_settings = self.environment.settings.models.providers.get(provider_name)
        model_name = provider_settings.model if provider_settings else None
        num_ctx = self.environment.resolve_num_ctx(provider_name, model_name)
        writing = action == "do"
        root = self.environment.project_root
        task = parts[2]
        if writing and len(parts) > 3:
            chosen = _directory(parts[3])
            if chosen is None:
                return f"{parts[3]} is not a directory."
            root = chosen
        elif not writing:
            task = " ".join(parts[2:])
        runner = build_runner(
            provider,
            root,
            session=HarnessSession(next_session_path(settings.session_path)),
            limits=ToolLimits(
                result_chars=settings.tool_result_chars,
                result_lines=settings.tool_result_lines,
                grep_matches=settings.grep_matches,
            ),
            max_steps=settings.max_steps,
            max_seconds=settings.max_seconds,
            transcript_chars=settings.transcript_chars,
            shell_allow=settings.shell_programs(),
            shell_seconds=settings.shell_seconds,
            read_only=not writing,
            allow_write=writing,
            num_ctx=num_ctx,
            scraping_executable=(
                self.environment.settings.scraping.executable
                if self.environment.settings.scraping.enabled
                else ""
            ),
            scraping_timeout=self.environment.settings.scraping.timeout_seconds,
            custom_tools=self.environment.active_custom_tools()
            + await self.environment.active_mcp_tools(""),
            skills_root=self.environment.skills.root,
            structured_fallback=settings.structured_fallback,
        )
        catalog = self.environment.skills.render_catalog()
        result = await runner.run(f"{catalog}\n\n{task}" if catalog else task)
        # Every tool call is printed, not just the answer: the point of the
        # harness phases is watching what a small model actually does with the
        # tools, and a summary line hides exactly that. A change prints its
        # diff, because that is the part a human has to check.
        trace = "\n".join(
            f"  {entry['name']} {json.dumps(entry['args'], ensure_ascii=False)}"
            if entry["kind"] == "tool"
            else f"  {entry['kind']} {entry['path']}\n{entry['diff']}"
            for entry in runner.session.entries
            if entry["kind"] in ("tool", "edit", "write")
        )
        body = (
            result.answer
            if result.outcome == "answered"
            else f"[{result.outcome}] {result.detail}"
        )
        tail = f"{body}\n  {result.summary()}"
        return f"{trace}\n{tail}" if trace else tail

    async def _command_evolution(self, parts: list[str]) -> str:
        evolver = self.environment.evolver
        supervisor = evolver.workspace.supervisor
        action = parts[1].lower() if len(parts) > 1 else "status"
        if action == "status":
            state = await evolver.pipeline_state()
            metadata = supervisor.metadata()
            candidates = "\n".join(
                f"  {item.number} [{item.status}] {item.path}"
                for item in supervisor.candidates()
            )
            applied = str(metadata.get("active_commit") or "")
            restart = (
                "\nRESTART REQUIRED: the tree holds a newer generation than this "
                "process is running"
                if metadata.get("restart_required")
                else ""
            )
            awaiting = (
                f"\nWAITING ON YOU: {state['awaiting']}"
                if state.get("stage") == "await-human" and state.get("awaiting")
                else ""
            )
            checkout = await self._checkout_line(evolver.workspace.repository_root, applied)
            outcomes = metadata.get("recent_outcomes") or []
            recent = (
                f"recent: {outcomes.count('promoted')} promoted, "
                f"{outcomes.count('discarded')} discarded "
                f"of the last {len(outcomes)}"
            )
            return (
                f"active generation: {metadata['active']}"
                f"{f' ({applied[:8]})' if applied else ''}\n"
                f"{checkout}"
                f"last known good: {metadata['last_known_good']}\n"
                f"published: {self._publish_state(metadata)}\n"
                f"pipeline stage: {state.get('stage', 'plan')}\n"
                f"self-repairs on this candidate: {state.get('repairs', 0)}\n"
                f"candidates:\n{candidates or '  none'}{restart}{awaiting}\n{recent}"
            )
        if action == "start" and len(parts) > 2:
            definition = self.environment.registry.get("evolver")
            goal = definition.mind.add_goal(" ".join(parts[2:]), priority=1)
            definition.touch()
            await self.environment.repository.save_agent(definition)
            await evolver.reset_pipeline()
            return f"Evolver objective set ({goal.id}). It starts on its next cycle."
        if action in {"promote", "discard"} and len(parts) <= 3:
            latest = evolver.latest_candidate()
            number = int(parts[2]) if len(parts) == 3 else (latest.number if latest else 0)
            if not number:
                return "There is no candidate generation."
            if action == "promote":
                commit = await evolver.promote_candidate(number)
                await evolver.reset_pipeline()
                return (
                    f"Generation {number} promoted and applied as {commit[:8]}, "
                    f"{evolver.last_publish}. {self._restart_note()} "
                    "The pipeline is free for the next objective."
                )
            # Its harness job would otherwise run to its own step cap and hold
            # the background lane while the next generation waits.
            with suppress(Exception):
                self.environment.harness_queue.cancel_under(
                    evolver.candidate(number).path, f"generation {number} was discarded"
                )
            supervisor.discard(number)
            await evolver.reset_pipeline()
            return f"Generation {number} discarded. The pipeline is free for the next objective."
        if action == "rollback":
            supervisor.rollback()
            restored = await evolver.revert_tree()
            where = f" and the tree to {restored[:8]}" if restored else ""
            return (
                f"Rolled back to generation {supervisor.metadata()['active']}{where}. "
                "Restart the mesh to run it."
            )
        return "Usage: /evolution status|start <objective>|promote [n]|discard [n]|rollback"

    async def _command_telegram(self, parts: list[str]) -> str:
        """Report and manage Telegram bots without opening a config file.

        The Control Center drives this, because the two questions a human
        actually has -- is my token any good, and who can talk to the mesh --
        cannot be answered by the settings file. A chat adopted at runtime is
        stored in the database, and a token is only good if Telegram says so.

        With no agent named, every subcommand acts on the mesh-wide bot, same
        as always. Naming an agent (as the last word) acts on that agent's own
        private bot instead -- `/telegram status trader`, `/telegram set
        trader <token>`, `/telegram allow 123456 trader`.
        """
        action = parts[1].lower() if len(parts) > 1 else "status"

        if action == "set":
            if len(parts) != 4:
                return "Usage: /telegram set <agent> <token>"
            definition = self.environment.registry.get(parts[2])
            await self.environment.stop_agent_telegram(definition.id)
            definition.telegram = (definition.telegram or TelegramSettings()).model_copy(
                update={"enabled": True, "token": parts[3]}
            )
            definition.touch()
            await self.environment.repository.save_agent(definition)
            if definition.id in self.environment.runtimes:
                await self.environment.start_agent_telegram(definition)
            return f"{definition.name} now has its own Telegram bot."

        if action == "unset":
            if len(parts) != 3:
                return "Usage: /telegram unset <agent>"
            definition = self.environment.registry.get(parts[2])
            await self.environment.stop_agent_telegram(definition.id)
            definition.telegram = None
            definition.touch()
            await self.environment.repository.save_agent(definition)
            return f"{definition.name} no longer has a private Telegram bot."

        agent_name = parts[-1] if action in {"status", "test", "allow", "revoke"} and (
            (action in {"status", "test"} and len(parts) == 3)
            or (action in {"allow", "revoke"} and len(parts) == 4)
        ) else None
        if agent_name:
            definition = self.environment.registry.get(agent_name)
            settings = definition.telegram
            channel = self.environment.channels.get(f"telegram:{definition.id}")
            label = f"{definition.name}'s bot"
        else:
            settings = self.environment.settings.telegram
            channel = self.environment.channels.get("telegram")
            label = "the mesh-wide bot"

        if action == "status":
            if settings is None or not settings.enabled:
                return f"{label} is switched off."
            if not settings.token.strip():
                return f"{label} is enabled but has no token yet."
            connected = bool(getattr(channel, "running", False))
            identity = str(getattr(channel, "identity", "") or "not connected yet")
            chats = list(getattr(channel, "allowed_chats", settings.allowed_chat_ids))
            return (
                f"bot: {identity}\n"
                f"polling: {'yes' if connected else 'no'}\n"
                f"announcements: {'on' if settings.announcements else 'off'}\n"
                f"first chat may claim it: {'yes' if settings.adopt_first_chat else 'no'}\n"
                f"allowed chats: {', '.join(str(item) for item in chats) or 'none yet'}"
            )

        if action == "test":
            if channel is None:
                return f"{label} is not running in this process."
            ok, detail = await channel.check()
            if ok:
                return f"Telegram accepted the token: {detail}"
            return f"Telegram refused it: {detail}"

        if action in {"allow", "revoke"}:
            if channel is None:
                return f"{label} is not running in this process."
            chat_arg = parts[2]
            try:
                chat_id = int(chat_arg)
            except ValueError:
                return f"'{chat_arg}' is not a chat id."
            if action == "allow":
                added = await channel.allow(chat_id)
                return (
                    f"Chat {chat_id} may now talk to {label}."
                    if added
                    else f"Chat {chat_id} was already allowed."
                )
            removed = await channel.revoke(chat_id)
            return (
                f"Chat {chat_id} can no longer talk to {label}."
                if removed
                else f"Chat {chat_id} was not on the list."
            )

        return (
            "Usage: /telegram status|test [agent]  |  /telegram allow|revoke <chat-id> [agent]"
            "  |  /telegram set <agent> <token>  |  /telegram unset <agent>"
        )

    def _command_restart(self, parts: list[str]) -> str:
        """Ask whoever owns this process to bring it back on the current tree.

        The mesh cannot restart itself -- a process that exits is not around to
        start anything -- so this raises the same flag a landed generation does
        and lets the Control Center or the launcher script act on it.
        """
        self.environment.restart_reason = "a restart was requested from the console"
        self.environment.restart_requested.set()
        return (
            "Restarting EvoMesh into the code currently in the tree. "
            "The Control Center reconnects on its own once it is back."
        )

    # -- helpers --------------------------------------------------------

    def _restart_note(self) -> str:
        if self.environment.settings.evolution.auto_restart:
            return "The mesh restarts into it now."
        return "Restart the mesh to run it (auto_restart is off)."

    @staticmethod
    async def _checkout_line(root: Path, applied: str) -> str:
        """What the tree is really at, when that is not the active generation.

        Found live 2026-09-25: after a human reverted generation 1516 by hand,
        status still said "active generation: 1516" and nothing else -- the
        metadata only moves when the pipeline promotes.
        """
        repository = GitRepository(root)
        try:
            head = await repository.current_commit()
            if not applied or head.startswith(applied) or applied.startswith(head):
                return ""
            ahead = (await repository.run("rev-list", "--count", f"{applied}..HEAD")).strip()
        except GitError:
            return ""
        return f"checkout: {head[:8]}, {ahead} commit(s) after the active generation\n"

    @staticmethod
    def _publish_state(metadata: dict[str, object]) -> str:
        detail = str(metadata.get("publish_detail") or "")
        if metadata.get("publish_ok"):
            published = str(metadata.get("published_commit") or "")
            return f"{published[:8]} to {detail}" if published else detail
        return f"no ({detail})" if detail else "nothing published yet"

    def _default_model(self) -> tuple[str, str]:
        provider = self.environment.settings.models.default_provider
        config = self.environment.settings.models.providers.get(provider)
        return provider, config.model if config else "local-model"

    def _banner(self) -> None:
        status = self.environment.status()
        provider_mark = "READY" if status["provider_ready"] else status["provider_message"]
        self.output.write(
            "\n".join(
                [
                    "EvoMesh",
                    f"Environment: {status['environment']}",
                    f"Generation: {status['generation']}",
                    f"Model provider: {status['provider']} ({provider_mark})",
                    f"Agents: {status['agents']} ({status['running']} running)",
                    f"Status: {status['status']}",
                    "",
                    "Type /help for commands.",
                ]
            )
        )
