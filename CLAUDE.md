# CLAUDE.md

Guidance for Claude Code when working in this repository. Keep it to what is **non-obvious** —
[README.md](README.md) already holds the user-facing pitch, the CLI reference and the config
reference, and [CHANGELOG.md](CHANGELOG.md) holds what changed when.

## What this is

EvoMesh is a local-first, experimental multi-agent **environment**, not a framework of prompts
around an API call. The environment owns agent lifecycle, messaging, persistent state, skills,
filesystem grants, model access, health and evolutionary history; agents talk *through* it rather
than to each other. Everything runs against local models (Ollama by default, InferHub or any
OpenAI-compatible local endpoint), so every design decision assumes a **small context window and a
slow model**, not GPT-class headroom.

Version lives in [pyproject.toml](pyproject.toml); tags and the Windows package use the
`v0.1.0-alpha.N` form of the same number. Python 3.13+, `uv`, plus a .NET WinForms Control Center on Windows.

## Repository layout

```text
src/evomesh/     the whole runtime (see the module map below)
desktop/         EvoMesh.Desktop — WinForms Control Center (net8.0-windows)
tests/           unit, cycle, reachability, publishing and restart-scenario coverage
docs/evolution/  one entry per generation, written by the mesh into its own commit
skills/          one directory per skill, each a SKILL.md (see rule 19) -- tracked, not ignored
scripts/         run-dev.ps1 / run-dev.sh / run-supervised.ps1 / package-windows.ps1 /
                 install-scrapling.ps1 / .sh / install-services.ps1 / evomesh-service.ps1
*.bat            start-evomesh.bat (Control Center), start-evomesh-console.bat (terminal)
evomesh-service.cmd  status | stop | start | restart | logs for the Windows service (below)
data/            SQLite state (ignored)
workspace/       per-agent memory.md / context.md + shared world context (ignored)
generations/     supervisor metadata and candidate workspaces (ignored)
.runtime/logs/   mesh.log, control-center.log (ignored)
```

| Module | Holds |
|---|---|
| `environment.py` | the explicit application state: registry, lifecycle, mailboxes, world context |
| `contracts.py` | the replaceable seams — model provider, channel, behavior, repository |
| `agents.py` | agent records, status/phase, per-agent provider+model |
| `behaviors.py` | what one cycle *does*; one behavior per agent kind (largest file after `evolution.py`) |
| `bdi.py`, `cognition.py` | beliefs/desires/intentions, reconsideration, prompt budgeting, `strip_reasoning` |
| `memory.py` | `memory.md` append + compaction, `context.md` rewrite |
| `evolution.py` | the whole generational pipeline: supervisor metadata, candidates, validation, repair, promotion, publishing, backlog |
| `codebase.py` | `project_map()` — surveys `src/evomesh/`, resolves the import graph, marks load-bearing vs dead |
| `harness.py`, `harness_tools.py`, `harness_script.py`, `harness_session.py`, `harness_queue.py` | the tool loop, its tools (`read`/`grep`/`ls`/`edit`/`write`/`shell`/`fetch`), the shell's word-only script parser and pipe filters (pure, no I/O), its JSONL record, and the job queue an agent submits work to. **Flat modules on purpose** — `codebase.py` globs `*.py` one level deep, so a subpackage would be invisible to the reachability ratchet and absent from the map the Evolver is given |
| `git.py` | `GitRepository`, `GitIdentity`, `PublishPolicy` — per-invocation identity, never `git config` |
| `storage.py` | SQLite behind a repository; nothing else opens the database |
| `models.py` | Ollama / OpenAI-compatible providers, per-request model, `timeout_seconds` |
| `console.py`, `control.py`, `telegram.py` | the three channels onto the same command router |
| `architect.py` | the one-shot Agent Architect |
| `skills.py`, `permissions.py` | skill discovery (see rule 19) and path grants (application-level, not an OS sandbox) |
| `knowledge.py` | per-agent wiki (Karpathy's raw → pages → index/log; lint is code) and `reports.md`, the journal `/reports` reads |
| `mailer.py` | SMTP: building a message (refusals, allow-list, threading headers) and delivering it, classified `SendFailed` vs `SendUncertain`; audit file. The tools that ask to send live in `mail_service.py` |
| `mcp_client.py` | MCP servers as tool sources; per-agent access mirrors `tools` (system agents: none by default). Connections are keyed by the whole config (`config_fingerprint`), never the name alone |
| `bundles.py` | staged, reversible replacement of a `tools/<name>` or `skills/<name>` directory: copy to `.runtime/capabilities/staging`, validate, swap by rename, keep the replaced one in `previous/`. Every install goes through it; never `rmtree` an installed bundle |
| `browser.py` | the `browser` tool and EvoMesh's own Chrome: discovery, the owned-process lifecycle (found and stopped by its `--user-data-dir`, never by name), bridge discovery by token, grants, the sensitive-action confirmation. **The boundary lives here, in the mesh process** -- never move a check into the extension or a subprocess |
| `browser_bridge.py` | the native-messaging host Chrome starts; loopback, free port, per-start token, registered with the Chrome pid that spawned it. `browser-extension/page_agent.js` is the closed set of page operations -- add an action there and in `browser.py`'s sets, never an "evaluate" |
| `manager.py` | coordination tools (`mesh_agents`, `assign_task`, `task_status`, `repeat`, `stop`, `message_human`) for any agent with `coordination` (default: managers), plus `mesh_command` for an agent with `manager` set, and `ManagerDesk`, which follows handed-out goals and holds commands waiting on `/manager approve`. **Which command reads and which changes the mesh is the `READ_ONLY` table, never the model** -- a new console command needs approval until it is added there |
| `capabilities.py` | `/capabilities`: a read-only view over the three registries (state, missing dependencies, legacy grants). **Not a registry** — never cache or install anything here |
| `ops_commands.py` | `/reports`, `/wiki`, `/email`, `/dc`, `/mcp` — a ConsoleChannel mixin, so console.py stays readable |
| `mail_client.py` | blocking IMAP/POP3 sessions and MIME parsing (stdlib only); always called through `asyncio.to_thread` |
| `mail_service.py` | mail sync into SQLite, search, drafts, **approval** (rule 25), the mail tools per grant |
| `conversation.py` | each agent's conversation with its human (`workspace/agents/<slug>/conversation.jsonl`), the request ledger (`workspace/requests.jsonl`), the conversation's language and the mesh's own phrases in it (`say`). **The language is the human's: detected from their messages, never changed by an agent**; a system line goes through `say`, never a model translation |
| `datacollector.py` | the Data Collector outbox, its sync lane and the `dc_*` tools (rule 26); envelope = docs/integrations/data-collector-contract.md |
| `notices.py` | `.runtime/notices/*.txt` left by another local program, announced to the human and deleted; no model reads them |
| `backup.py` | `python -m evomesh.backup` -- an entry point, not imported by the mesh |

## Build / test / run

```bash
uv sync
uv run ruff check .
uv run pyright
uv run pytest
uv run evomesh          # console
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs exactly those four on Linux with a
mock provider — no Ollama, no GPU — plus a Windows job that builds the Control Center, runs its two
self-tests (`--self-test`, `--control-self-test`) and packages the desktop archive.

**On this machine, pytest needs its own temp root.** The shared temp directory is not writable for
this user, so every `tmp_path` fixture errors at setup. Validation inside a candidate already passes
`--basetemp` into the generation; when you run the suite by hand use `.pytest-tmp/`:
`uv run pytest --basetemp=.pytest-tmp`.

**Do not round-trip source files through `Get-Content`/`Set-Content`.** PowerShell mojibakes UTF-8
here; use the editing tools or `sed`.

## Load-bearing design rules

These are the reasons the code looks the way it does. Breaking one silently is how this project
regresses.

1. **The environment is explicit state, not a global singleton**, and SQLite sits behind
   `SQLiteRepository`. Model and channel contracts are replaceable; if a new feature needs a
   database handle or a provider, take it through the contract.
2. **Agents never call each other.** Direct and broadcast messages go through per-agent async
   mailboxes with correlation ids and durable audit records. A behavior that reaches into another
   agent object has broken the model the whole project exists to demonstrate.
3. **Every prompt is assembled under a hard character budget** (`runtime.prompt_chars`,
   `memory_chars`, `context_chars`, `inbox_chars`), in a fixed order: identity, goal, beliefs,
   plan, memory, working context, inbox. This is not tidiness — an oversized prompt gets truncated
   by the model server *from the oldest end*, which is exactly where memory lives. Budgeting means
   the trim is ours and the newest facts survive. Never append to a prompt outside the budget.
   **The budget only holds if the server is told it has that much room.** Ollama loads a model at
   its own default context (2048 tokens on most Modelfiles) no matter how the model was trained or
   how generous the character budgets above are, and truncates from the oldest end itself —
   silently, and before any of this project's budgeting runs — if the request never says otherwise.
   `models.providers.ollama.num_ctx` (`ProviderSettings.num_ctx`, default 65536, sent as
   `options.num_ctx` on every `/api/generate` and `/api/chat` call) is what makes the budget
   authoritative instead of aspirational; size it above the largest thing actually sent — the
   harness's `transcript_chars` is usually the biggest — not above the per-cycle prompt alone.
   The "30-35B class this project targets" is a *total-weight* size, not a reasoning-depth one:
   an MoE model such as `ornith-1.5:35b-128k` has ~35B total parameters but only ~3B active per
   token, so it needs the VRAM of a much bigger model while reasoning, per single-shot judgment
   call, closer to a small one — size `num_ctx` for its real window (128K), but do not lean on
   `evolution.auto_plan`'s open-ended plan-evaluate judgment expecting dense-35B reliability from it.
   Resolution checks three places in order: an agent's own `num_ctx` (`AgentDefinition.num_ctx`,
   `AgentModelSettings.num_ctx` in `system_agents`, settable live with `/num-ctx <agent> <n>|clear`
   and in the Control Center's Settings tab), then the provider's `model_num_ctx` for that model
   tag, then the provider default above — `Environment.resolve_num_ctx` is the one place that
   order lives. An OpenAI-compatible server has no equivalent knob and ignores all of it.
4. **`<think>` blocks are stripped before anything is stored or re-prompted**, including the case
   where the chat template opened the block and the model returns only the closing tag.
   `strip_reasoning` is the one place that happens.
5. **BDI is the actual loop, not a set of BDI-shaped fields.** Beliefs are *keyed*, so a percept
   revises the belief it contradicts instead of stacking a near-duplicate; beliefs come only from
   perception, while what an agent *concludes* is durable memory. Reconsideration is **pure code
   and never calls a model**: it fires only when the plan ran out, the goal closed, a higher
   priority goal appeared, or a belief the plan *declared a dependency on* was revised. Which
   beliefs a plan depends on is a deliberate choice — the Evolver depends on
   `evolution.awaiting_human`, **not** on `evolution.stage`, because its own plan is what moves the
   stage and depending on it would make it abandon and re-adopt its plan every cycle.
6. **Means-ends reasoning is a library lookup first, a model call second.** Guardian, Evaluator and
   the Evolver run entirely from plan libraries and keep reasoning with no model reachable at all.
   A generic agent gets **one** planning call per goal, not per cycle. If the model is down or
   returns something that is not a plan, the agent commits to a single-step plan and carries on.
7. **One cycle advances exactly one evolution stage** (`plan → propose → validate → repair →
   report → await-human`), and **no stage may do the long work itself**. This is what keeps a tick
   from becoming a ten-minute validation run, and what stops a second candidate being opened while
   one still waits for a human.

   The second half of that sentence was a claim the code did not keep until the validation lane
   existed: `_validate` awaited the suite inline, an agent's mailbox and cycle share one lock, and
   the Evolver answered nothing for minutes at a time while looking exactly like an agent that had
   hung. Long work now runs off the cycle in one of two lanes — the harness worker (GPU) and the
   validation task (CPU and disk) — and the stage starts it, holds, and consumes the result on a
   later tick. **Anything new that takes minutes belongs in a lane, not in a stage.**
8. **Candidates are copies; supervisor metadata lives outside them.** `active`,
   `last_known_good`, `candidate` and `restart_required` are written atomically under
   `generations/`, never inside the candidate tree — the rollback path has to outlive a process that
   may not come back.
9. **"Not validated" is not "failed".** A run blocked by the host (permission error, full disk,
   unreachable network — see `ENVIRONMENT_MARKERS`) skips repair, keeps the candidate's status, and
   is reported as not validated. Nothing was learned about the candidate either way, and burning a
   repair attempt on the host's fault is worse than useless. `auto_promote` deliberately refuses to
   act where there is no verdict.
10. **Repair is cheapest-first and bounded.** `ruff check --fix` before the model; then one file at
    a time with the exact command, its real output and the file the last change wrote. It stops on
    a pass, on a byte-identical failure (proof the repair changed nothing), or at
    `evolution.max_repairs`. The free fix runs as a subprocess outside `record_harness_changes`, so
    it can undo the propose stage's only edit byte-for-byte without that ever showing up as "no
    files touched" the way an empty harness job does. `EnvironmentEvolver.candidate_changed_nothing`
    checks the candidate's actual git status (not the changes list, which only records what was
    *written*, never what a later step erased) right after the free fix and before re-validating —
    found live, on a candidate that validated clean because it was, byte for byte, the parent it was
    copied from.
11. **Git is the lineage.** Promotion cherry-picks the candidate's commit onto the checkout and
    moves the metadata — one canonical tree, one commit to reset to. Two refusals are deliberate and
    must stay: a generation is **never** applied over uncommitted changes (the candidate is parked,
    not discarded — the candidate is fine, the destination is not), and a pick that does not apply
    cleanly is aborted rather than left half-applied. **`git -C <path> <command>` does not require
    `<path>` to be a repository at all** — it walks up looking for the nearest ancestor `.git`,
    same as running the command from inside `<path>` would. Every `GitRepository(path, ...)` this
    project constructs assumes `path` is already its own repository; the two places that create
    one from something that might not be (`CandidateWorkspace.create`'s `worktree add`,
    `EnvironmentEvolver.candidate_changed_nothing`'s `status`) check `rev-parse --show-toplevel`
    against `path` first and fall back rather than trust the command. Found live: a test fixture
    with no `.git` of its own, nested under this project's own `.pytest-tmp`, escaped into *this
    checkout* — a real worktree, a real branch, and once, a real commit on `main`, sitting unnoticed
    since the previous day's test run until `git worktree list` was actually read. Any new code
    that builds a `GitRepository` from a path it did not itself just `git init` needs the same
    check.
12. **The mesh commits under its own identity, passed per invocation** (`git.author_name` /
    `author_email`, default `Mesh Evo Agent`). It never edits the checkout's git config, and it
    signs correctly on a machine with no `user.name` at all. **The push is the last step, never a
    gate**: a missing remote or unusable credentials leave the generation landed and report the
    reason under `published:`.
13. **Exit code 86 means "start me again".** It is deliberately not 0, so a plain `/exit` is never
    mistaken for a restart request. Whoever launched the process (Control Center,
    `start-evomesh-console.bat`, `run-supervised.ps1`) brings it back up and the durable
    `restart_required` flag clears on boot.
    **As a Windows service** (`scripts\install-services.ps1`, elevated, once): NSSM runs
    `run-supervised.ps1 -Service` and Ollama at boot as the user's account, no login needed.
    Three layers bring it back: exit 86 (supervisor loop), a crash (backoff loop, then NSSM), a
    hang (no `/ping` answer for ~5 min → process tree killed). Ollama is checked before every
    start and every minute; if it does not answer, the supervisor starts the `EvoMesh-Ollama`
    service (or `ollama serve` when no service is installed). **To develop, stop it with
    `evomesh-service stop`** (no admin): it sends `/exit` and writes `.runtime\service.hold`, which
    keeps it stopped through reboots until `evomesh-service start`. Never run a dev mesh while
    the service holds port 8765.
14. **Unreachable code fails validation, as a ratchet.** `tests/test_reachability.py` walks the same
    import graph `codebase.py` builds. Modules that were already dead are listed in
    [docs/evolution/known-dead-modules.txt](docs/evolution/known-dead-modules.txt) and tolerated;
    anything new is not. That file is also the Evolver's backlog — wiring one of those into a
    running module just makes its line stale. **Do not "clean up" by deleting the list.**

    It is not the *first* backlog, though. Under the standing goal, `_open` asks
    `EnvironmentEvolver.substantive_objective` first — a traceback the running mesh logged twice
    since its file last changed (`codebase.runtime_faults`), then an open item in
    [docs/evolution/improvements.md](docs/evolution/improvements.md) — and only then the dead
    modules and the untested exports. A substantive pick must change `src/evomesh/`, checked at
    propose and again at promotion. Without this, the best any generation could do was add one
    test, and ~30 straight did exactly that. improvements.md is how a human steers the mesh, but
    the mesh keeps it stocked itself: with no fresh item left, `_open` picks a **scout**
    generation (`codebase.scout_objective`) aimed at **one module** — the one the log's
    recurring warnings point into (`warning_leads`, counted only since that file last changed),
    else a seed-rotated live module — that **only reads** and ends its answer with **one item
    with steps**, which the pipeline appends (`item_from_answer` → `append_item`, via
    `EnvironmentEvolver.apply_backlog_answer`); `vet_new_improvements` strips any item without steps, or whose
    step anchors (`find_symbol`), files or `function()`s do not exist, or that quotes no code
    (`> ` detail lines, each of which must appear in a file the item names — a small model
    describes code it has not read: gen 1386's item was about a fallback and a ValueError in a
    one-line function), and a scout left with none is a no-op. The scout only runs where improvements.md exists — the file's presence is
    the opt-in.

    **Items are split into steps, and a step is the unit of work** (2026-09-24, from reading
    the transcripts of the generations that failed items): a step names one file and one
    anchor (`func`, `Class.method` or a constant), and its job is a **work order**
    (`EnvironmentEvolver.work_order` → `codebase.step_task`) — the anchor's current source cut
    to `EXCERPT_CHARS`, the step, and short rules, with **no package map and no skills catalog**
    (`HarnessJob.catalog=False`). The old prompt spent 6.6–7.9K of the 12000-char transcript
    before the job read anything, so Ornith could hold one read at a time and rebuilt the rest
    from memory. A step's candidate must change the step's own file; landing it ticks that step
    (`tick_step`), and the item with its last one. An item written without steps first gets a
    **plan** generation (`PICK_PLAN`, `codebase.plan_task`: focused outlines of the files it
    names, via `outline_focus`) that only reads and answers with the steps; the pipeline writes
    them under the item (`steps_from_answer` → `write_planned_steps`) and `vet_plan` — code,
    not a second model — decides whether they stay. That replaced `evolution.auto_plan`'s
    draft/evaluate/decompose prose for backlog items. **Plans and scouts answer, they never
    edit**: when they wrote improvements.md themselves, each lost edits to copying an anchor out
    of a numbered read; read-only, they carry three tools, no anchor, and 40 steps/900s
    (`BACKLOG_MAX_STEPS`) instead of the code budget. Keep any new prompt for these jobs inside
    that budget: measure it against `harness.transcript_chars`, not against what looks
    reasonable to read — and remember the tool schemas ride along on every turn, uncounted:
    `AgentDefinition.tools` names the custom tools an agent's jobs are offered (a system agent
    that names none gets none; before 2026-09-24 every job carried all seven, 5.9K chars a turn,
    `mt5_signal` included).

    **Validation cannot tell a finished change from its scaffolding** (generation 1370 landed an
    `env` parameter nobody passes as "stop the VIRTUAL_ENV warning"). With `evolution.review`
    on, a validated candidate goes to `STAGE_REVIEW`: a read-only harness job (`allow_write=False`,
    no write tools at all) reads the diff against the objective and ends on
    `VERDICT: COMPLETE|INCOMPLETE: <what is missing>`. INCOMPLETE rides into `_repair` as
    `state["review_failure"]` under the same `max_repairs` budget; spent, the candidate is
    discarded, never landed half-done. No verdict twice is also a discard.
15. **status and phase are different things.** `status` is the persisted desired lifecycle
    (`candidate`/`active`/`stopped`); `phase` is what the agent is doing right now, rebuilt on every
    boot and never read from disk. An agent that cannot start reports `offline` with a reason
    instead of coming back labelled `active` with no loop behind the label.

    **Amended by the harness queue: the phase list gained `awaiting-harness`.** It is a phase and
    not a status, because an agent waiting on a job is `active` and is doing something.
    Considered and rejected: reusing `waiting-human` — the two read identically on a roster and
    mean opposite things, one blocked on a person who may never return and one on a worker that
    certainly will. The phase is *derived* in `runtime_states()` from the queue, never stored, and
    an `offline` agent stays offline: a queued job cannot revive an agent with no loop.
16. **Runtime dependencies stay at six** — `aiosqlite`, `httpx`, `mcp[cli]`, `pydantic`,
    `pydantic-settings`, `pyyaml` (`mcp` came with `mcp_client.py`; this line said five after it
    landed). A local-first runtime that drags in a framework has stopped being the thing. Add one
    only with an argument recorded here. This is why Scrapling (github.com/D4Vinci/Scrapling, the
    harness's `fetch` tool) is never `import`ed: its fetchers extra alone pulls in a dozen packages,
    a browser automation stack among them.
    `scripts/install-scrapling.ps1` / `.sh` provisions it into its own venv under `.runtime/`, and
    `scraping.executable` in `evomesh.yaml` is a path to a subprocess, the same relationship this
    project already has with `git`, `ruff`, and `uv`.
17. **The control port binds `127.0.0.1:8765` only.** This is why the Telegram bot cannot stop the
    mesh: a shutdown from a phone would leave nothing running that could be asked to start again.
    Adopted Telegram chat ids are kept in the database, **not** written back into `evomesh.yaml` —
    the mesh editing a human's config file from the inside is a surprise nobody asked for.

    **Amended: localhost is not a boundary on its own.** A browser reaches it. The dispatcher used
    to answer and skip any line that was not JSON, so a page's `fetch()` sent HTTP headers it
    skipped and a body it ran. Two rules hold now, in `ControlServer._dispatch`. First, a line that
    is not a JSON object **ends the connection**, so the request line is the last thing read.
    Second, every command except `/ping` carries `token`, compared in constant time against one
    generated per start and written to `.runtime/control.token` (0600, or on Windows inheritance
    cut and only the user granted) **before** the port opens. The mesh exports the file's *path*,
    never the token, as `EVOMESH_CONTROL_TOKEN_FILE` for the processes it starts. `/ping` stays
    open because the supervisor's hang watchdog and the Control Center's "is this port ours"
    check ask it, and it changes nothing. Considered and rejected: refusing connections from
    harness subprocesses by PID/job membership. The Crawler's `crawl_schedule` tool drives the
    port on purpose, and a script running as the user can edit `evomesh.yaml` or the database
    directly anyway. **The token keeps out the browser and other OS users, not code the user's
    own account runs.** An agent with `python` in `shell_allow` is arbitrary code as the user,
    and the place to stop that is which agents get the harness, not this port.
18. **`memory.md`, `context.md` and the world context are plain Markdown on purpose.** A human can
    read or edit them while the mesh runs and the agent picks the change up next cycle. Keep them
    human-readable; do not "optimise" them into a binary or a database blob.
19. **A skill is a description an agent reads, never a capability the mesh executes.** The registry
    used to hold Python handlers keyed by name (`Filesystem.Read`, `Git.Status`, and — briefly,
    introduced and removed in the same session — `Web.Fetch`), "invoked" with arguments like a
    function call. Every one of those was a tool wearing a skill's name: everything they did already
    exists, more honestly, as a harness tool. A skill has no code path of its own at all — it is a
    Markdown file, `skills/<name>/SKILL.md` with YAML frontmatter (`name`, `description`) over a
    body of instructions, living on disk for the reason rule 18 gives. `SkillRegistry.discover()`
    searches the frontmatter without opening the file; `render_catalog()` — spliced into a harness
    job's task text in `Environment._run_harness_job` and in console's `/harness ask|do` — is the
    *only* thing that makes a skill reachable at all, one line per skill naming it and where to read
    it, never its body. The agent decides whether to spend a step reading the file, with the same
    `read` tool it reads any other file with; nothing here ever runs what the file says. `/skill
    install <path-or-url>` is the whole installation mechanism a skill market would need: whatever
    text has valid frontmatter and a body becomes a skill, written to disk and live in the registry
    immediately, no restart. A "skill builder" agent needs no new machinery at all — it is any agent
    already granted harness `write` access to `skills/`, with a purpose that says to write one.

    **Amended: a skill can be a group of commands, not only a description.** The same shape Claude
    Code itself uses — a `SKILL.md` can have scripts sitting beside it in its own directory, which
    the body names by relative path (`scripts/check.py`) for an agent to run with its own harness
    tools (`shell`, allow-listed same as anything else). The scripts stay exactly as inert as the
    prose until an agent's own tool call runs one — nothing here executes on the skill's behalf, so
    this changes what a skill directory may *contain*, never rule 19's first sentence. `/skill
    install` takes a directory now as well as a file or URL: `SkillRegistry.install_directory()`
    requires a `SKILL.md` inside it, then copies the whole directory in as one unit (replacing a
    previous install of the same name outright, so a stale bundled file from an earlier version
    cannot survive a reinstall). See `skills/validate-skill/` for a real one: `scripts/check.py`
    checks a candidate `SKILL.md`'s frontmatter using the identical rules `SkillRegistry.install()`
    enforces, so a pass there means the install would actually succeed.
20. **A goal's cadence is its own, not the agent's.** `runtime.cycle_seconds` is per-agent and shared
    by everything that agent does — every message, every other goal — so a command that changed it
    to satisfy one goal needing only hourly attention would starve all the rest between checks.
    Considered and rejected for exactly that reason: a `/cycle-interval <agent> <seconds>` command
    that slowed the whole agent down. What shipped instead is `Goal.interval_seconds` and
    `Goal.next_attempt_at`: when a cycle finishes a goal that carries an interval,
    `AgentRuntime._apply` sets `next_attempt_at` that far in the future, and `Goal.is_open` returns
    `False` until it passes — so `MindState.next_goal()` skips it for whatever else is open, with no
    change to the agent's own tick. `/goal add <agent> "<text>" [priority] [interval_seconds]` sets
    `recurring=True` whenever an interval is given, since a standing check that permanently fails
    after `max_attempts` and never runs again defeats the reason it was given an interval at all.

    **Amended with cron: a fixed schedule, not just a fixed offset.** `Goal.cron` holds a standard
    5-field expression (`minute hour day month weekday`), matched by `evomesh/cron.py` — a
    self-contained parser and `next_after()` search, not a dependency (rule 16 already made this
    call for Scrapling; the same reasoning applies here, and cron matching is small enough to own
    outright). It reuses every part of the interval mechanism above — the same `next_attempt_at`
    field, the same `is_open` check, the same skip in `next_goal()` — `AgentRuntime._apply` just
    computes the next fire time with `cron.next_after` instead of `now + interval_seconds` when the
    goal carries a `cron` expression. The one real difference: a cron goal's *first* `next_attempt_at`
    is set at creation time in `MindState.add_goal`, not left open until the first cycle finishes,
    because a schedule is an appointment — adding it must not make it due immediately the way a
    fresh `interval_seconds` goal is. `/goal add <agent> "<text>" [priority] "<cron expression>"`
    detects which of the two a human meant (`isdigit()` for an interval, otherwise parsed as cron)
    and rejects a malformed expression before a goal is ever created.
21. **A goal's notifications are opt-in, and cover more than "done".** `Goal.notify` (off by
    default, `/goal notify <agent> <id> [on|off]`) routes through `Environment.announce()` — the
    same fan-out a restart or a promotion already uses, so a goal's summary reaches Telegram (already
    a push subscriber) without a second channel. A request-response connection like the control port
    cannot be pushed to, though — one client's `/restart` reply must never carry another client's
    announcement — so `announce()` also appends to `Environment.announcement_log`, a bounded
    `deque`, and `/notifications [since-id]` lets a client with no push of its own poll it by cursor
    instead. `EvoMeshRuntimeProcess.PollNotificationsAsync` in the desktop app is exactly that: it
    rides the same timer that already pings the mesh every `PingInterval`, resets its cursor to zero
    on every fresh attach (a new process means a new mesh whose own ids started back at 1, so a
    stale cursor from before would skip everything until ids caught back up past it), and needs no
    change to the request-response protocol itself. `AgentRuntime._apply` reports three shapes, not one:
    a genuine finish (`outcome.goal_done` and, for a one-shot goal, past its first-cycle rubber
    stamp — see rule 15's neighbor above), an error, or — the actual point, not an afterthought —
    ordinary step-by-step progress whenever neither of the other two applies. Silence the instant a
    goal is created would answer "did it finish" and nothing else; a human watching a goal wants to
    know where it is, not only when it stops moving.
22. **A non-system agent gets its own playground the moment it exists.** System agents (the Evolver,
    Guardian, ...) already work in the EvoMesh tree itself — that default never changed. Anything
    else historically defaulted the same way purely by accident: `/harness grant <agent>` with no
    path fell back to `project_root` for every agent alike, so the first human who granted a fresh
    agent harness access without naming a directory had just handed it write access to this
    project's own source. `Environment.register_agent()` now provisions
    `AgentMemory.playground_path` (`workspace/agents/<slug>/playground/`, beside memory.md and
    context.md for the reason rule 18 already gives) for every non-system agent as it is created,
    and `Environment.default_harness_root()` — the fallback `/harness grant` and
    `_run_harness_job` actually consult — returns that playground for anything that is not
    `type == "system"`, `project_root` otherwise. Granting harness access still stays an explicit
    capability (rule from `AgentDefinition.harness_root`'s own comment); only *where it defaults to*
    changed.
23. **A custom tool is a declarative command, not code loaded into the process.** The harness already
    had a general-purpose way to run a program — the `shell` tool, any allow-listed command,
    arguments and all — but nothing *named* and *described* the way `read` or `fetch` are, which
    matters on hardware where a small model reliably fails to construct a correct shell command line
    from prose alone. `evomesh/tools.py` defines `ToolDefinition`/`ToolRegistry`, mirroring
    `skills.py` exactly: `tools/<name>/TOOL.md`, YAML frontmatter (`name`, `description`, `command`,
    `parameters`), discovered from disk, installable from a file, URL, or directory bundle with
    `/tool install`, live immediately, no restart. The difference from a skill is what happens once
    one is found: `harness_tools.build_custom_tool()` turns a `ToolDefinition` into a real `Tool`
    whose `run` shells out through the *exact* allow-listed subprocess path `tool_shell` already
    uses — a parameter's value is appended as one more argv entry, never interpolated into a string
    that gets re-parsed — so a custom tool can never run anything beyond what its own `command`
    already names, and never anything at all unless that program is in `harness.shell_allow`.
    `Environment.active_custom_tools()` filters to tools whose program is actually allowed before
    they ever reach `build_runner`, the same "an unusable tool in the schema is a tool a model will
    try" reasoning already applied to `shell` and `fetch`. A bundled script is found with
    `{tool_dir}` in `command` (`python "{tool_dir}/scripts/check.py"`), resolved to the tool's own
    absolute directory rather than left as a plain relative path — a harness job's root is whatever
    that job is about (a non-system agent's own playground, per rule 22, most of the time), never
    reliably this project's tree, so a plain relative path found the wrong file the instant a job ran
    anywhere else. See `tools/check-site/` for a real one, standard-library Python, no dependency
    beyond `python` itself in the allow-list.

24. **Only the Idea Scout adds to the improvement backlog, and only what a human approved.**
    `docs/evolution/improvements.md` is what the Evolver turns into generations, so an item
    there is work. Before this, anything that could write the file did: the Evolver's scout
    generations appended items, and `PROPOSAL:` lines went into the discovery backlog. Now
    exactly two things add to it. One is a human editing the file. The other is the Idea
    Scout (`ideas.py`, system agent `ideas`), moving an idea a human approved from
    `workspace/ideas.md`, by command, by a reply, or by a thumbs-up on its Telegram message.
    It commits that one file alone, because the Evolver never promotes over a dirty tree
    (rule 11).

    Anything else with an idea sends it to the Scout as an ACL `PROPOSE`
    (`Environment.submit_idea`): a raw text it rewrites through a read-only harness job, or
    a finished item it only vets with `codebase.vet_item`. A human's idea is never dropped;
    one that fails vetting is filed without steps for a plan generation to split. The
    Evolver stops scouting while a Scout exists, and its scout answer goes to the Scout
    through `EnvironmentEvolver.idea_sink`.

    Approval is a word list and an emoji (`ideas.verdict_of`), never a model: rule 6 applies
    to deciding work too. The Scout's own jobs are read-only, and it yields the harness to
    queued work. Considered and rejected: letting the Scout approve its own best ideas when
    no human answers. A backlog that fills itself is what the steps and the vetting exist
    to prevent, and a proposal nobody reviewed is not a decision.

    **Amended 2026-10-31: a waiting idea is tried, never landed.** The Evolver sat idle for
    twenty days (empty backlog, ten ideas waiting) while the human rejected more than half of
    them by reading code by hand, some plainly wrong once tried. With nothing evidenced left,
    `_open` now asks `EnvironmentEvolver.preview_pick` before scouting: the oldest pending idea
    not yet tried gets its first step run exactly like a backlog step (`PICK_PREVIEW`, same
    work order, validation and review). `_report` sends it to `_finish_preview`, which files the
    verdict and diff on the idea (`preview:` in ideas.md, the full patch in
    `workspace/idea-previews/<n>.patch`, a 🧪 announcement) and **discards the candidate
    whatever the verdict and whatever `auto_promote` says**. This does not move the gate: an
    idea still becomes work only by a human's approval. `evolution.preview_ideas` (on) turns
    it off. Once approved, the item's step lands **the patch the human saw**: `_propose` asks
    `approved_patch` (the evolver keeps `<n>.patch` + `<n>.json` in `preview_dir`) and
    `apply_patch` applies it to the new candidate instead of a harness job -- then it is
    validated and reviewed on the tree as it now stands like any change. A patch that no
    longer applies (`git apply --check`) falls back to an ordinary job.

25. **An email goes out on a human's word, once.** Owner decision 2026-11-24 (D-1). Every send,
    `send_email` included, is a `Draft` that becomes `pending` with a digest of exactly what would
    go out; `/email approve` claims it `pending -> sending` by compare-and-swap
    (`draft_claim`), so two approvals cannot send twice, and an edit puts it back to `draft`. The
    Message-ID is written before SMTP sees the message, and a send that may have happened
    (`SendUncertain`: the connection lost after DATA began, or a crash between claim and outcome)
    is marked `uncertain` and **never retried** -- a duplicate to a customer is worse than a human
    checking the Sent folder. `manager.FORBIDDEN_ACTIONS` keeps the Manager from approving even
    under `/manager trust on`: a mail body it read could otherwise talk it into approving its own
    draft. Considered and rejected: approval by a model judging "is this send safe". Mail text is
    exactly the input that judgement would be steered by.
26. **The Data Collector outbox is written before the tool answers, and checked again at
    delivery.** `dc_record_event` inserts into `dc_outbox` and only then says "queued"; nothing
    leaves the table except an acknowledgement or a human's cancel -- a full outbox refuses new
    events rather than dropping old ones. Delivery is at-least-once; identity is the event's
    `source_key` (stable, never a time) plus an `Idempotency-Key` per event, because the receiver
    at the time of writing dedupes only by that key, and only for 24 hours (see the contract doc
    before relying on more). `Environment._dc_policy` re-checks the producer's grant and the mail
    export opt-in for every row at delivery, so revoking quarantines what is already queued. The
    agent id, hashes and timestamps are filled in by trusted code; a tool argument cannot set them.

## How a generation is authored

**A generation is a harness job in the candidate workspace.** The propose stage builds an objective
(`mutation_objective()` — the project map, the standing rules, the ask), submits it, and the worker
runs the tool loop; the repair stage does the same with the failing command and its real output.
There is **no `FileMutation`, no `parse_mutation`, no whole-file JSON contract** — it was deleted
rather than kept beside the new path, because two mutation paths is one path nobody exercises.

What that bought, and what it cost, are both worth knowing:

- **The record comes from what was written, not from what the model said.** `record_harness_changes`
  reads the session's `edit`/`write` entries, so a model that claims two files and touches three no
  longer writes its own history. Each `GenerationChange` carries the unified diff, and
  `docs/evolution/<n>.md` prints it.
- **A job that changed nothing is not a candidate.** The pipeline reports it and stops rather than
  validating an untouched copy — which would pass, and a generation that passes while changing
  nothing is the dead-module failure wearing a verdict.
- **The propose stage now spans several cycles** (submit, observe, record) and is still one stage:
  the run is in the worker and the cycle only checks its handle. That is what keeps rule 7 true.
- **The environment grants the agent the root it hands out.** A candidate is a directory the mesh
  created *for that agent to work in*, and the harness runs under that agent's grants — so without
  the grant every tool is denied, which is exactly what the first real generation discovered. The
  grant is scoped to that one disposable copy and is visible in `/grant` like any other.
- **There is deliberately no `validate` tool.** Validation is a five-minute subprocess with its own
  stage and its own verdict; behind a tool a model could burn its whole step budget on `uv sync`,
  and "not validated" (rule 9) would become something the model reports about itself.
- **A decomposed leaf gets a tighter step budget than a from-scratch mutation.**
  `harness.plan_max_steps`/`plan_max_seconds` (default 12/120s, versus `max_steps`/`max_seconds`
  40/600s) apply to every stage that writes exactly one small file — draft, evaluate, decompose, and
  a leaf's propose — via an optional `max_steps`/`max_seconds` on `HarnessJob` that overrides the
  config default when set (`EnvironmentEvolver._through_harness` → `HarnessGateway.submit` →
  `HarnessQueue.submit`). Generation history showed even the full 40-step budget capping out with
  nothing written on tasks that had already been split down to "one small change to one module that
  already runs" (`PLAN_DECOMPOSE_RULES`) — more room did not fix a task the model could not do, it
  just delayed discovering that. A leaf gets a small, fast-failing budget instead so a model that
  cannot manage it frees the pipeline for the next item in under a minute rather than burning the
  same ten minutes an open-ended mutation or repair legitimately needs and still keeps.

Three properties of the loop are load-bearing and are the reasons it is shaped this way:

- **A model with no tool calling drives the same tools through a text protocol**, permanently for
  that job once the provider has refused once. Most models that fit on a small card cannot call
  tools, so this is not a nicety — it is what makes the harness run on this project's target
  hardware. Re-trying native tools each turn would spend a step budget rediscovering the refusal.
- **The tool truncates, and says what it withheld** (rule 3 applied to tool output). A silent trim
  makes the model believe it has seen a whole file. **The transcript is bounded the same way**
  (`harness.transcript_chars`): past the budget the *oldest tool results* are replaced by a marker,
  while the task and every assistant turn survive — a turn is small and is the model's reasoning, a
  result is a file the model can read again.
- **The same call three times running ends the job as `capped`.** The second identical call is
  answered from the first result rather than executed. A model that repeats once and moves on is
  common and harmless, which is why it is three and not two.
- **A refusal is a tool result, never an exception.** Containment, grants, bad arguments and unknown
  tool names all come back as text the model can act on; only a host failure ends the job. A loop
  that dies on the first denied path cannot work under least privilege at all.
- **`edit` refuses a target that is not unique, and that refusal is the reason it exists.** A
  replacement that silently takes the first of three matches produces a candidate that passes ruff,
  pyright and pytest and does the wrong thing — strictly worse than the whole-file rewrite it
  replaces, because that one fails loudly. The refusal carries the match count *and the lines around
  each match*, so widening the anchor costs no second read. Do not add an `occurrence: 2` argument:
  it lets a model that cannot widen an anchor guess an index instead, and every wrong guess is a
  silent wrong edit.
- **The harness is a capability an agent is granted, not one the mesh has.** `harness_root` on the
  agent plus the matching filesystem grant; a step is taken with tools when it starts with a looking
  verb (`HARNESS_VERBS`), and the job number is remembered **on the step** so a finished job is not
  mistaken for "no job yet". Do not ask the model whether it wants tools — that is one inference per
  cycle to answer what a prefix answers for free (rule 6).
- **A harness job is asked for, not done.** An agent submits to `HarnessQueue` and keeps cycling;
  the worker runs the tool loop and the result comes back as an **ordinary inbound message**
  (rule 2), with the audit record every message gets. This is what keeps rule 7 true — the run
  happens in the worker, the cycle only checks its handle, so one tick still advances one stage.
  One worker by default: two tool loops on one card queue inside the GPU, where nothing can see
  them, instead of in a queue where `/harness status` can. A second submit from an agent that
  already has an open job **returns the first handle**, because a behavior submitting once per
  cycle would otherwise fill the queue with copies that all edit the same files. The queue is
  **not durable** and stopping the mesh cancels what is in it — reported to the submitter as a
  message, because the only thing worse than a cancelled job is a plan step no event will finish.
- **The shell is an allow-list of program names, matched after parsing, and there is no shell
  interpreter.** Pipes and redirects are arguments, so a smuggled second program is text. It is not
  registered at all while `harness.shell_allow` is empty. Do not add a deny-list, do not add
  `shell=True`, and do not add a `cwd` argument — the job root is the only place a command runs.
- **Writing is two gates, not one.** `harness.enabled` turns the harness on; `harness.allow_write`
  decides whether any job may change a file. A read-only job is not given the write tools at all,
  and a writing job on a mesh that forbids writes gets a refusal *naming the setting* — which the
  model can report — rather than a capability that silently is not there.

`plans/` is the maintainer's build briefs and is **gitignored in full**, so a fresh clone has none of
it; a phase cited by number is a pointer into that working copy. The decisions those briefs settle
land here, in `CHANGELOG.md` and in `docs/evolution/`, which is where a reader was going to look.
When starting a phase, read its brief first; when writing one, read `plans/CLAUDE.md` — the format,
the 250-line budget and the eight-item release checklist live there.

## Where EvoMesh is published

Four sibling checkouts under `D:\Projects\Dev-art solutions\`. Anything shipped is expected to reach
all of the relevant ones — a feature that exists only in this repository has not been released.

| Property | Repo | What it is |
|---|---|---|
| Code | this repo → `github.com/Dev-Art-Solutions/EvoMesh` | source, releases, the Windows desktop archive |
| Docs | `../evomesh.devart.solutions` → `evomesh.devart.solutions` | the documentation site |
| Company site | `../Website` → `devart.solutions` | the EvoMesh product card, hero copy and footer link |
| Blog | `../blog.devart.solutions` → `blog.devart.solutions` | the release write-ups |

**The docs site** is one static document, `src/index.html`, with no build step; assets, vendored
fonts and vendored Bootstrap/highlight.js live under `src/assets/`. Its theme is a Renaissance
engineering notebook ("draw the machine like Leonardo, document it like an engineer") and its rules
are in that repo's README — the ones that bite: every visual value is a CSS custom property in
`:root` (never hard-code a colour), **section ids are public URLs and must be preserved**, a new
section must be registered in *both* the desktop index and the offcanvas index, and fonts are
vendored deliberately because a local-first project should not make its documentation call a font
CDN. Keep every example synchronized with the real CLI and `evomesh.yaml`, and never describe
planned or experimental behaviour as complete.

**The company site** mentions EvoMesh in three places in `index.html` — the services copy, the
product card, and the footer link. Touch it when the positioning changes, not on every release.

**The blog** is a Next.js + MongoDB app, and posts are published through the `devart.solutions`
MCP connector, not by editing the repo. Four things about it are learned the hard way:

- the connector is **insert-only** — no update, no delete, and the slug locks on creation, so the
  post must be complete and correct in one shot;
- published posts live at `https://blog.devart.solutions/blog/<slug>`. `devart.solutions/blog`
  returns 404 and that is *not* a failed post;
- the blog is behind a Cloudflare WAF that blocks any request whose body contains a shell command,
  so a post shows the JSON, never the `curl`;
- the connector's session id expires roughly every 20–25 minutes and clears itself — retry rather
  than giving up, and **never publish a second copy** of a post that may have landed.

Two EvoMesh posts exist so far: *"our self-evolving runtime never evolved anything"*
(`evomesh-agents-that-actually-deliberate`) and *"we asked an agent what it was working on, and it
told us what was broken"* (`evomesh-asking-an-agent-what-it-is-working-on`). Both follow the house
shape: name the thing that was broken, in the title.

## Release cadence

Implement → keep `ruff`/`pyright`/`pytest` green → bump `<version>` in `pyproject.toml` → update
`CHANGELOG.md` and `README.md` → tag `v0.1.0-alpha.N` → update the docs site if any documented
behaviour changed → write the blog post. Generations the mesh lands are *not* releases: they are
ordinary commits with `docs/evolution/<number>.md` beside them.

## Code style

- `from __future__ import annotations` at the top of every module; Pydantic models for anything
  persisted or parsed; `StrEnum` for closed sets.
- Ruff line length 100, `E,F,I,UP,B,ASYNC`; Pyright `standard` over `src` and `tests`.
- `asyncio_mode = "auto"` — async tests need no decorator.
- Comments are rare, and they explain **why**, never what. The existing ones are the model: read the
  block above `ENVIRONMENT_MARKERS` or the header of `known-dead-modules.txt` before writing one.
- Tests get an isolated cwd from `tests/conftest.py`, because a test that writes into the checkout
  overwrites the world context of a mesh running from the same directory, which then reports agents
  the test suite invented.
