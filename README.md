<p align="center"><strong>EvoMesh</strong></p>
<p align="center">A local-first environment where agents live, collaborate, learn skills, and evolve safely.</p>

## What it is

EvoMesh is an experimental, open-source multi-agent runtime for local AI models. The environment owns agent lifecycle, messaging, persistent state, skills, permissions, model access, health, and evolutionary history. Agents communicate through the environment rather than private network endpoints.

## Trading & MetaTrader 5

EvoMesh includes an experimental multi-agent trading stack built around MetaTrader 5, using specialized agents and explicitly granted tools:

- **[Trader](agent-templates/trader/AGENT.md)** watches an MT5 account through the local MT5 Execution Bridge, reports on open positions and account health, and executes a trading strategy only when explicitly asked to. A deterministic watcher alerts on equity/loss thresholds every few seconds, separate from its conversational cycle.
- **[MT5 Coder](agent-templates/mt5-coder/AGENT.md)** writes MQL5 (Expert Advisors, indicators, scripts) and MT5-facing Python on request, and can optionally verify `.mq5` changes by compiling them through MetaEditor when one is configured.
- **News Watcher** tracks financial RSS feeds for human-chosen keywords/instruments and reports on request or on a genuine keyword match.
- **News Analyzer** goes a step further: it judges whether a headline is likely to move a configured instrument's price, in which direction, and with how much confidence — it never places, sizes, or suggests a trade.
- **[`mt5_query`](tools/mt5_query/TOOL.md)** is a read-only tool: account balance/equity/margin, open positions, or pending orders through the Execution Bridge. It never places or changes a trade.
- **[`mt5_signal`](tools/mt5_signal/TOOL.md)** submits a risk-based BUY/SELL request to the Execution Bridge. It is only ever called after an explicit human request, never on an agent's own initiative.

**Human-in-the-loop by design.** The LLM behind these agents does not get unrestricted access to the MT5 terminal. `mt5_query` can only read account state; `mt5_signal` can only submit a request. The MT5 Execution Bridge — a separate local service, not part of EvoMesh's own runtime — is the deterministic risk authority: it independently enforces checks such as spread, daily loss, position limits, and stop-loss requirements before any order is sent, regardless of what an agent asked for. A rejected request is reported plainly and is never blindly retried.

```text
       Financial news
             |
             v
      +--------------+
      | News Watcher |
      +------+-------+
             |
             v
      +---------------+
      | News Analyzer |
      +-------+-------+
              |
              v
         +---------+
         | Trader  |
         +----+----+
              |
       +------+------+
       |             |
       v             v
  mt5_query      mt5_signal
       |             |
       +------+------+
              |
              v
    MT5 Execution Bridge
              |
              v
        MetaTrader 5
```

> **Experimental / Alpha.** This trading stack is for research, development, and demo-account testing. It is not financial advice, and it is not presented as a production-ready autonomous trading system. Review its configuration, use a demo account, and keep a human in the loop before pointing it at anything else.

## Web crawling

The **[Crawler](agent-templates/web-crawler/AGENT.md)** takes a URL and what you care about, and answers with the matching lines page by page — now, or on a schedule it sets for itself, delivered to you, an API you configured, or another agent.

- **[`crawl_site`](tools/crawl_site/TOOL.md)** fetches each page through a fallback chain — Scrapling, plain HTTP, curl, a headless browser, the stealth browser, the local Chrome/Edge, then the Wayback Machine's copy or r.jina.ai's — until one returns real text. A 403, a bot wall (Cloudflare, DataDome, …) or an empty JavaScript shell counts as a failure, not as the page. Each page says how it was got, what worked is remembered per site, and a start page with no links is crawled through its sitemap or feed.
- **[`fetch_page`](tools/fetch_page/TOOL.md)** reads one page a chosen way, or probes every way and reports which works, so the agent can crawl again with that one.
- **[`crawl_records`](tools/crawl_records/TOOL.md)** turns a listing (products, projects, jobs) into a CSV: one row per record with its link in `url`, one column per field. Nested fields become dotted columns, and Unix times get a readable `_utc` twin. It reads the data the listing is drawn from: the JSON itself, a browser's view of it, JSON the page embeds, or the same URL with `format=json`. It follows `?page=N` until the listing ends. A long listing takes several calls into the same file, and each record is kept once, by id.
- robots.txt is honoured, requests are paced, an answer from an archived copy says so, and a private or localhost URL never goes to a remote copy (`"allow_remote": false` turns those off altogether).

### Example: any listing into one CSV

Give the Crawler a goal from the Control Center, the console or Telegram. The commands are the same in all three. Swap in your own listing URL with its filters, a file name and a page limit:

```
/goal add Crawler "Collect every product on https://shop.example.com/catalog?category=lamps&sort=newest into a CSV with all their information and links. Call crawl_records with url https://shop.example.com/catalog?category=lamps&sort=newest (exactly this, with its filters), file lamps and max_pages 200. While its answer says MORE PAGES LEFT, call crawl_records again with exactly the request it printed. Then report the CSV path, rows, columns and why it stopped." 8
```

`Crawler` is the agent. The quoted text is the task. `8` is its priority (1–10). A trailing interval or cron expression makes the task recurring: `... " 5 86400` runs it daily, `... " 5 "0 9 * * *"` every morning at 9. Each run adds only the records it has not seen.

The result lands in `workspace/agents/crawler/playground/results/lamps.csv`, next to `lamps.jsonl`, the store a later call adds to. On its first real run, against a large public listing, it read 201 pages in two calls and wrote 2,398 records × 121 columns, every row with its link.

What decides whether it works:

- **No double quotes inside the task text.** `/goal add` takes the task as one quoted argument, so a JSON request written inside it loses its quotes. Write `url …, file …, max_pages 200` in words.
- **Name the tool and give the full URL.** A small local model otherwise guesses. An earlier wording made the plan say "crawl the listing URL with the specified file name", and the job tried another page, a file name it found on disk and a tenth of the pages. Plan steps now carry the goal's own text into the harness job, but an exact goal is still the surest.
- **Say what to do on `MORE PAGES LEFT`.** One call reads as many pages as fit in its time budget (about 110 on that run), then prints the request that continues.
- **Know the site's cap.** Many listings stop after a fixed number of pages and answer 404 after that, however many results they count. When yours does, split the goal by a filter the site offers (state, category, region), one goal per value, all into the same `file`. Duplicates are dropped by id.

Some sites answer plain requests with a bot challenge. The chain's headless browser often gets through. Whether to crawl a site that challenges automated clients is your call against that site's terms.

Follow and steer the task:

```
/goals Crawler                    its tasks and their state (runnable, active, done)
/goal notify Crawler <id> on      announce progress and the finish (Telegram too)
/goal pause Crawler <id>          hold it; /goal resume Crawler <id> puts it back
/goal drop Crawler <id>           cancel it
```

For a one-off question instead of a task, `/chat Crawler` selects the agent and a plain message goes to it. A long listing does better as a goal, because a goal carries on across the agent's cycles. Sending commands from a Git Bash script to the control port (127.0.0.1:8765)? `export MSYS_NO_PATHCONV=1` first, or MSYS turns `/goals` into a Windows path, and add the token from `.runtime/control.token` to each request (see below).

## Why it exists

Most agent systems treat agents as prompts around API calls. EvoMesh treats them as persistent participants in a shared world, with structured minds, reusable capabilities, explicit access grants, and a generational path for improving the runtime itself.

## Current status

Version 0.11.0-alpha.1 makes agents keep their word: every conversation and every request -- a human's to any agent, and every question or task one agent passes to another -- is kept on disk with its progress and outcome, so an agent asked "what happened?" reads what it said and what came back. A human hears within seconds that the work started, a message sent while the agent is busy is answered right after, a late answer says what it answers and when that was asked, and every line goes out in the human's language, which only the human changes. It also adds agents that collect leads, audit websites into branded PDF reports, and keep what you ask in your Data Collector. Before that, 0.10.0-alpha.1 added multi-account mail (IMAP and POP3 reading, drafts, replies, and every send waiting for your approval), a durable outbox to your own Data Collector, backup and restore, and a control port that answers only clients holding its token. Before that, 0.9.0-alpha.1 made the Manager something you can live with on Telegram: separate messages, repeats on a clock that survive restarts, "stop" and "stop 2" and "stop the news", one numbered list of what it runs, no approval for what you asked for, and goals that say who asked for them -- all of it available to any agent with `/coordination <agent> on`. Before that, 0.8.0-alpha.1 added the Manager: one agent to talk to, which finds the agent that owns a request, gets the answer or hands over the work, follows it and reports back, and runs EvoMesh's commands with your approval for anything that changes the mesh. It also lets an agent ask its own model what a screenshot shows, and finds EvoMesh's Chrome again when the checkout's path has a space in it. Before that, 0.7.0-alpha.1 gave agents a browser they can drive: EvoMesh's own Chrome on a dedicated profile, structured actions over deterministic element targeting, compact snapshots and screenshots, behind per-agent grants and a human confirmation for anything sensitive. Before that, 0.6.0-alpha.1 made capabilities visible and safe to change: `/capabilities` says which tools, skills and MCP servers a job can actually use and why the rest cannot be used, a tool copied onto disk is live after `/tool refresh`, an install is staged and validated before it replaces anything and can be rolled back, and two different MCP servers under one name no longer share a connection. Before that, 0.5.0-alpha.1 made agents reach further and refuse less: the harness's shell runs the `&&`/`|` scripts a model actually writes (lessons from OpenAI's Codex CLI), the Crawler falls back through eight ways to fetch a page, and agents keep a knowledge wiki and a report journal, send email and use MCP servers. Before that, 0.4.0-alpha.1 closed the core architecture: typed procedures with a durable journal for work the mesh already knows, an evidence-backed backlog whose improvements are measured after deploy, and an Idea Scout that is the only way into that backlog besides a human's own hand -- every idea waits for a human's approval, a thumbs-up on Telegram included. Before that, 0.2.0-alpha.1 was an early runnable foundation. Implemented: the console and Windows Control Center, SQLite persistence, asynchronous messaging, system-agent bootstrap, a goal-driven execution cycle for every agent with an independent per-goal cadence and opt-in progress/completion announcements, file-backed agent memory with a per-agent playground for harness jobs, budgeted prompts for small local models, a one-shot Agent Architect, BDI cognition with belief revision and reconsideration, local model adapters, filesystem grants, built-in skills and declarative custom tools, isolated candidate workspaces, an autonomous evolution pipeline with self-repair, generations committed and pushed under the mesh's own identity, restart-into-a-generation, Telegram as a second console, and a coding harness whose tools read, search, edit and write inside a job root, run by a worker off the cycle. The Evolver authors each generation through that harness, so a generation can change more than one file. Experimental: model-authored generations and manual promotion. Planned: transcript compaction, a shell tool, stronger OS sandboxing, and autonomous promotion policies.

## Core ideas and architecture

```text
Human -> Console Channel -> EvoMesh Environment
                              |-- Agent Registry / Lifecycle
                              |-- Async Message Bus -> Mailboxes
                              |-- SQLite State
                              |-- Workspace -> memory.md / context.md
                              |-- Skill Registry -> Permission Policy
                              |-- Local Model Providers
                              `-- Candidate Workspace -> Validator

Every agent runs two loops:

  mailbox loop   inbound message -> budgeted prompt -> reply
  cycle loop     perceive -> revise beliefs -> reconsider -> execute one plan step

Supervisor metadata (outside candidate) -> ACTIVE / LAST-KNOWN-GOOD / CANDIDATE
```

The environment is explicit application state, not a global singleton. SQLite access sits behind a repository. Model and channel contracts are replaceable. Generation supervisor metadata lives outside candidate workspaces. A behavior object decides what one cycle does, so an agent's autonomy is replaceable without touching the runtime.

## Quick start

For Windows, the easiest installation is the self-contained desktop archive from [GitHub Releases](https://github.com/Dev-Art-Solutions/EvoMesh/releases). Extract it to a writable directory, install `uv`, and run `start-evomesh.bat`. The archive includes the .NET desktop runtime; Ollama remains optional.

To run from source, use the following steps.

Prerequisites: Python 3.13+, [uv](https://docs.astral.sh/uv/), Git, and optionally Ollama.

```bash
git clone https://github.com/Dev-Art-Solutions/EvoMesh.git
cd EvoMesh
uv sync
cp evomesh.yaml.example evomesh.yaml
uv run evomesh
```

On PowerShell use `Copy-Item evomesh.yaml.example evomesh.yaml`. EvoMesh still boots when a configured local model is absent and reports an actionable provider warning; agent inference requires the provider to become available.

### Windows Control Center

On Windows, double-click `start-evomesh.bat`. It synchronizes the Python environment and opens the WinForms Control Center. From there you can:

- start and stop the mesh;
- automatically attach to an already running local mesh through the localhost control channel;
- chat with the selected agent and send slash commands;
- ask Agent Architect to create a new agent;
- start or stop individual agents;
- dynamically load installed Ollama models into dropdowns in both Agents and Settings, and assign a different provider/model to each agent;
- inspect live agent phases, goals, memory, and the shared world context;
- edit `evomesh.yaml`, including the Telegram bot and the git identity a generation is committed under.

The header status is checked continuously, not once at startup: a mesh you started from the launcher script, or one that restarted itself into a new generation, is picked up on its own, and the timestamp next to `RUNNING`/`STOPPED` says when that was last verified.

Settings are read when the mesh boots, so saving them while it runs offers to restart it for you. Per-agent model changes remain available at runtime and safely restart only the affected agent. For direct terminal use, run `start-evomesh-console.bat`, which also brings the mesh back up when it restarts into a new generation.

Settings also exposes provider and model assignments for the four built-in agents: Agent Architect, Guardian, Evaluator, and Environment Evolver. These assignments are stored under `system_agents` in `evomesh.yaml` and are reconciled with persisted agent state on the next mesh start.

The local control channel listens only on `127.0.0.1:8765`, and it answers only requests carrying the token the mesh writes to `.runtime/control.token` each time it starts. A request is one JSON line, `{"command": "/status", "token": "<contents of that file>"}`; only `/ping` works without the token. The token keeps web pages and other Windows users out. It does not keep out code running as you: an agent allowed to run `python` can read the file, as it can read anything else you can. Closing the Control Center detaches without stopping the mesh; use **Stop Mesh** for a graceful shutdown. Startup diagnostics are persisted in `.runtime/logs/control-center.log`, and mesh logs in `.runtime/logs/mesh.log`.

**Only one Control Center per checkout.** A second launch against the same `root` (a double-click while one is already open, say) is refused with a short message instead of opening a second window — a named OS-level `Mutex`, keyed off `root` and held for the process's whole life, the same reasoning `src/evomesh/singleton.py` already applies to the mesh process itself. Two Control Centers pointed at two *different* checkouts remain a legitimate, separate setup; only a second one against the same data is refused.

## Local model configuration

`evomesh.yaml` configures Ollama (default), InferHub, or another local OpenAI-compatible endpoint. No cloud AI account is required. For Ollama, install the configured model, for example `ollama pull qwen3`. When a local Ollama does not answer, the mesh starts `ollama serve` itself, before the agents and then every minute (`autostart: false` on the provider, or the Control Center's "Start Ollama if it is not running" box, turns that off; EvoMesh then only uses an Ollama you started yourself). InferHub is optional and uses its OpenAI-compatible local endpoint.

EvoMesh is built for small context windows. `runtime.prompt_chars`, `memory_chars`, `context_chars`, and `inbox_chars` cap every prompt, and the defaults suit a 4k-token model; raise them if your models are larger. Reasoning-model `<think>` blocks are stripped before anything is stored or re-prompted, including the common case where the chat template already opened the block and the model returns only the closing tag.

Each provider also takes `timeout_seconds` (default 600). A 30B model on a busy GPU can need minutes for one answer, and a timeout is reported by name rather than as an empty error.

Each agent persists its own `provider` and `model_name`. The runtime passes that model on every inference request, so agents can use different Ollama models concurrently. Use the Agents tab in the Control Center or:

```text
/models ollama
/model "Research Agent" qwen3:14b ollama
/model "Fast Router" qwen3:4b ollama
```

## Agent Architect and agents

Run `/chat architect` and describe the agent you need in one sentence. Architect derives the name, purpose, constraints, filesystem access, skills, and provider/model from that sentence, gives the local model a single optional pass to improve the wording, and shows you a complete draft. It does not interview you: refine the draft by saying what to change (`name: Scout`, `model: ollama:qwen3:4b`, or any plain sentence, which sharpens the purpose). `/confirm` persists, starts, and selects it; `/cancel` discards it.

```text
evomesh> /chat architect
evomesh> Create an agent called Researcher that does web research and summarizes results
Draft ready.
  name:     Researcher
  purpose:  Create an agent called Researcher that does web research and summarizes results
  model:    ollama:qwen3
  skills:   web-research
  access:   none
  first goal: Create an agent called Researcher that does web research and summarizes results
evomesh> /confirm
```

`skills` is matched against whatever is currently installed (see Skills below), not a fixed catalog — a mesh with none installed always drafts `skills: none`, honestly.

This matters most on small models. A six-question interview drifts and is forgotten before it ends, so no agent ever got created; one pass with deterministic fallbacks always produces a working definition.

## Goals and the execution cycle

Every agent runs a cycle on an interval, not only when spoken to. One cycle is one turn of the BDI loop described below: perceive, revise beliefs, reconsider whether the current commitment still holds, then execute a single step of the committed plan and write down what it learned.

The model is asked for a four-line answer (`STEP`, `RESULT`, `FACT`, `DONE`), which small models can actually produce; unformatted answers and `<think>` blocks are handled rather than discarded. A goal never closes on its first cycle, because a small model will rubber-stamp `DONE: yes` the first time it reads one. Goals marked recurring, including every system agent's standing goal and the purpose of an agent you create, never close at all.

```text
/goals <agent>                                              what it is working on
/goal add <agent> "<text>" [prio] [interval_seconds|"cron"] give it something to do
/cycle <agent>                                               make it think right now
```

Cadence and concurrency are controlled by `runtime.cycle_seconds` and `runtime.stagger_seconds`. Each agent serialises its own model calls, so a chat reply and a cycle never race for the same small model. That cadence is shared by everything the agent does — every message, every other goal — so it is per-agent, never per-goal.

A goal can carry its own schedule instead, in one of two shapes:

- **`interval_seconds`** — once the goal finishes a cycle, it will not be picked again until that many seconds have passed, regardless of how often the agent itself ticks: `/goal add "Scraper" "Check example.com for changes" 5 3600` re-checks every hour.
- **a cron expression** — the standard 5-field `minute hour day-of-month month day-of-week` form, for a fixed time rather than a fixed offset: `/goal add "Scraper" "Send the daily digest" 5 "0 9 * * *"` fires at 09:00 UTC every day. Unlike an interval, a cron goal does not run the instant it is added — it waits for its first scheduled time, the way a real cron job would.

Either way, the agent's own `cycle_seconds` never changes: it still answers chat and works its other goals at the normal pace in between, and `next_goal()` simply skips the scheduled one until it is due. Both are automatically recurring, since a standing check that permanently fails after `max_attempts` and never runs again defeats the reason it was given a schedule in the first place; drop it by hand with `/goal drop` if it should stop. No dependency was added for the cron parsing — see [`src/evomesh/cron.py`](src/evomesh/cron.py) and rule 16 in CLAUDE.md.

### Getting a goal's progress pushed to you, not just its answer to a question

`/agents` and asking in chat are both pull: you have to look. `/goal notify <agent> <goal-id> [on|off]` makes one goal push instead — every step it takes while the flag is on, not only when it finishes:

```text
evomesh> /goal notify "Scraper" a1b2c3d4
Goal a1b2c3d4 will announce its progress and when it finishes.
```

From there it reaches the same places an automatic promotion or a restart notice already does: Telegram, pushed as it happens, and `/notifications [since-id]` for a connection with no push of its own — the desktop Control Center polls this with the last id it has already seen. A one-shot goal's first `DONE` is the rubber-stamp mentioned above, not a real finish, so it is reported as progress; only a genuine completion (or any completion of a recurring goal, which has no such stamp) is announced as "finished". Off by default, per goal, so turning this on for one goal never makes every other agent narrate itself.

### Asking an agent what it is working on

You can simply ask, in chat, and the answer is not the model guessing. Every reply is prompted with a `CURRENT WORK` block the runtime fills in as the message arrives: phase, cycles completed, the goal and plan step in hand, the last finished step, the last error, and how long until the next cycle. A behavior that drives a pipeline of its own adds to it — ask **Environment Evolver** and you get the live stage (`plan`, `propose`, `validate`, `repair`, `report`, `await-human`), the candidate generation number, the objective, the file it changed, the workspace path, and the validation verdict, read at the moment you ask rather than remembered from the last cycle.

```text
evomesh> /chat evolver
evomesh> what are you working on?
Environment Evolver> Generation 3 is open for "Improve EvoMesh by one validated
candidate generation at a time". I am on the propose step, asking the model for
one small, safe file change; nothing is validated yet.
```

`/agents` gives the same picture for every agent at once, without spending a model call.

## Agent state

Status and phase are separate, which is what makes the roster honest:

- **status** is the desired lifecycle: `candidate`, `active`, `stopped`. It is persisted.
- **phase** is what the agent is actually doing right now: `offline`, `starting`, `idle`, `thinking`, `acting`, `waiting-human`, `error`. It is rebuilt on every boot and never read from disk.

An agent that cannot start is reported `offline` with the reason, instead of coming back labelled `active` with no loop behind the label.

```text
evomesh> /agents
Guardian [system] active/idle ollama:qwen3 cycles=4
    goal: Keep a current picture of mesh health and report anything degraded.
    last: All 4 agents healthy, provider ready.
```

## Memory: memory.md and context.md

Each agent owns two Markdown files under `workspace/agents/<agent>/`:

- **`memory.md`** durable facts it has learned, appended one line per cycle and compacted into a summary once it outgrows its budget;
- **`context.md`** its working context, rewritten every cycle with the current goal, the last outcome, the next step, its open goals, and its recent inbox.

`workspace/context.md` holds the shared world context the environment regenerates: the roster, each agent's phase and goal, and the evolution stage. All three are plain Markdown, so you can read or edit them while the mesh runs, and the agent picks the change up on its next cycle.

Every prompt is assembled under a hard character budget (`runtime.prompt_chars` and friends), carrying identity, goal, current beliefs, the committed plan, memory, working context, and recent inbox in that order. This is the fix for agents that lost their memory partway through a goal: an oversized prompt is truncated by the model server from the oldest end, which is exactly where memory sits. Budgeting here means the trim is ours and the newest facts always survive.

```text
/memory <agent>      /context <agent>      /context world
```

### Knowledge wiki: memory that compounds

memory.md is a diary, and compaction used to fold its oldest lines into one summary sentence. Every ordinary agent now also keeps a small wiki in `workspace/agents/<agent>/wiki/` — Andrej Karpathy's "LLM wiki" pattern:

- `raw/` — immutable sources. What compaction folds away lands here verbatim first, so nothing is lost.
- `pages/` — one Markdown page per topic, written by the agent with `wiki_write` (merge, never duplicate) and linked with `[[page]]`.
- `index.md` — one line per page. The lines relevant to the current goal ride in the prompt, inside the memory budget; the agent opens a page with `wiki_read` or searches with `wiki_search`.
- `log.md` — every ingest, write and lint, newest last.

Lint is code, not a model: `/wiki lint <agent>` repairs index drift and reports broken links, orphans, stale and oversized pages (it also runs on every compaction). The [knowledge-wiki](skills/knowledge-wiki/SKILL.md) skill teaches the workflow. `knowledge: false` in an AGENT.md turns it off for one agent.

### Reports: "give me your last 10 analyses"

Every report a recurring goal actually announced is appended to `workspace/agents/<agent>/reports.md` by the mesh, not by the model. `/reports <agent> [n]` returns the last *n* (default 10), newest first — on an agent's own Telegram bot just `/reports`. Asked in plain words, the agent reads the same journal with its `recent_reports` tool.

```text
/reports <agent> [n]   /wiki <agent> [page]   /wiki search|lint|log <agent>
```

## BDI cognition

Agents run the Rao and Georgeff practical-reasoning loop, not a set of BDI-shaped fields:

```text
percepts := perceive()
B        := brf(B, percepts)      revise beliefs
D        := options(B, I)         which goals are worth having
I        := filter(B, D, I)       commit to one, with a plan
           execute one step of that plan
           drop I when achieved, or when it became impossible
```

**Beliefs** are keyed, so a new percept *revises* the belief it contradicts instead of stacking a near-duplicate beside it. Guardian holds `provider.ready` and `mesh.degraded`; the Evolver holds `evolution.stage`. Beliefs come only from perception. What an agent concludes during a cycle is durable memory, written to `memory.md`.

**Desires** are goals, ranked by priority. A behavior can generate new ones from what it now believes: when Guardian perceives that an agent stopped, it *wants* to investigate, and that desire becomes a goal that outranks its routine sweep. When the mesh recovers, the investigation is discharged rather than left open.

**Intentions** are commitments. Adopting one means picking a plan and then executing one step of it per cycle, across cycles, without re-deciding. That is the difference between having intentions and having impulses.

```text
evomesh> /intentions evolver
[active] plan 'evolve-generation' for: Improve EvoMesh by one validated candidate generation
    [x] open an isolated candidate generation
    [x] propose and apply one mutation
    [ ] validate the candidate
    [ ] repair the candidate while validation fails
    [ ] hand the candidate to the human
```

### Reconsideration

Re-deliberating every tick is as broken as never re-deliberating. An agent reconsiders only when something makes its commitment questionable: the plan ran out, the goal closed, a higher-priority goal appeared, or a belief the plan *declared it depends on* was revised. That check is pure code and never calls a model.

Which beliefs a plan depends on is deliberate. The Evolver does not depend on `evolution.stage`, because its own plan is what moves the stage — depending on it would make the agent abandon and re-adopt its plan once per cycle. It depends on `evolution.awaiting_human`, which flips only when it hands a candidate over and when you promote or discard it. So `/evolution discard` is what makes the Evolver drop its held plan and start a fresh pass, on its own.

While it waits on you it *holds* its intention: the step is not consumed, so it keeps one commitment instead of completing and re-adopting a plan every cycle it spends waiting.

### Plans

Means-ends reasoning is a library lookup first and a model call only as a fallback. Guardian, Evaluator and the Evolver run entirely from their plan libraries, so they keep reasoning with no model reachable at all. A generic agent asks the model once to break its goal into 2-4 steps, then spends the following cycles executing them — one planning call per goal rather than one per cycle, which is the difference between affordable and not on a small local model. If the model is down or answers with something that is not a plan, the agent commits to a single-step plan and carries on.

```text
/beliefs <agent>      what it currently holds true
/goals <agent>        its desires, by priority
/intentions <agent>   what it committed to, and the plan it is running
```

## Skills

A skill is a description an agent reads, not a capability the mesh executes. Everything a skill could ever *do* already exists as a harness tool below (`read`, `edit`, `write`, `shell`, `fetch`); a skill only ever adds the procedure — in prose — for when to reach for which one. One skill is one directory under `skills/`, a `SKILL.md` with YAML frontmatter over a Markdown body:

```markdown
---
name: web-research
description: Fetch a web page and use its content to answer a question, instead of guessing from memory.
---

Use the `fetch` tool. Do not answer from memory when a URL is available...
```

`/skills [query]` searches installed skills by name or description; `/skill show <name>` previews one. Three ship with the repo: `web-research`, `wire-a-dead-module` (a concrete procedure for the Evolver's own backlog, see [docs/evolution/known-dead-modules.txt](docs/evolution/known-dead-modules.txt)), and `validate-skill` (below).

**Reachability, not invocation.** `SkillRegistry` has no "run this skill" method — an agent reaches a skill the same way it reaches any other file, with the harness's own `read` tool. What makes a skill findable at all is `render_catalog()`: one line per skill (name, description, and the path to read for the rest), spliced into a harness job's task before the model sees it, in both `/harness ask|do` and every job an agent submits. The model decides whether reading the file is worth a step; nothing here ever executes what the file says.

**That path has to actually be reachable from the job's own root, which is not always the mesh's project tree.** A system agent's harness job runs rooted at the project root, where `skills/` genuinely lives — but a non-system agent's own job runs rooted at its own playground, where the catalog's `skills/<name>/SKILL.md` line names a file that simply is not there. Found live: NewsAnalyzer's own recurring goal called `read` on its own `news-impact-analysis` skill, got back "does not exist", and improvised a full narrated report instead of the one-line-per-instrument format the skill actually specifies — which then matched nothing `report_pattern` was looking for, so a real, correctly-judged signal was silently never announced. `ToolContext.skills_root` (the mesh's project root, threaded through every job) is what fixes it: `read`/`grep`/`ls` fall back to the mesh-wide `skills/` directory when a path is not found inside the job's own root, and the `FilesystemPolicy` grant check is skipped for that fallback the same way it already is for the job's own root — reads only. `edit`/`write`/`delete` never get this fallback, so `learn_skill`/`patch_skill` stay the only way anything actually changes a skill.

**A skill can be a group of commands, not only a description.** The same shape Claude Code itself uses: a skill's directory can hold scripts beside `SKILL.md`, which the body names by relative path for an agent to run with its own harness tools. `skills/validate-skill/` is a real one — `scripts/check.py` checks a candidate `SKILL.md`'s frontmatter before you `/skill install` it, using the identical rules the installer enforces. The scripts stay exactly as inert as the prose until an agent's own tool call actually runs one.

**Installing one is the whole market mechanism.** `/skill install <path-or-url-or-directory>` accepts a lone `SKILL.md` — local file or fetched over HTTP — or a directory bundling scripts alongside one; either way it checks the frontmatter parses, writes it under `skills/<name>/`, and it is discoverable immediately, no restart. A directory install replaces a previous one of the same name as a whole unit, so a stale bundled file from an earlier version never survives a reinstall. It is staged and validated first, and the replaced version is kept for rollback (see [Capability management](#capability-management)).

**An agent can write its own, too.** `/learn grant <agent>` (needs `/harness grant` as well — `learn_skills: true` on an agent template grants both at once) adds `learn_skill` and `patch_skill` to that agent's own harness jobs, reactive chat reply and cyclic plan step alike: `learn_skill(name, description, body)` creates or fully rewrites one, `patch_skill(name, old_text, new_text)` fixes one exact piece of a skill this same agent already wrote — the identical unique-match contract the harness's own `edit` tool uses on a real file, cheaper than resending a whole body through `learn_skill` for a small correction. Unlike the harness's own `write`/`edit` tools — confined to the job root — both reach the mesh-wide `skills/` directory through `SkillRegistry.install()`, the identical one step `/skill install` uses, so a written skill is real, well-formed, and discoverable immediately, never a draft. Both `_respond_through_harness` and `through_harness` (bdi.py) nudge a granted agent to call one of them, but only *after* actually using a procedure not already covered by one of its own skills — never for one only planned. `/learn revoke <agent>` takes it back; `/learn status <agent>` shows whether it is currently granted. `news-watcher` ships with this on (see its `AGENT.md`): ask it for headlines in a format `news-report-export` does not already name, and — model willing — the next such request may not need this README updated for it.

**Two safety nets sit underneath both tools.** First, an agent may only overwrite a skill it wrote itself (`created_by: agent:<id>`) — a name collision with a human-curated skill is refused, never silently replaced, re-checked again at approval time below in case the landscape moved. Second, `scan_skill_content()` (skills.py) runs on *every* write to `skills/` — a human's own `/skill install` included, not only an agent's — and refuses text that looks like a hardcoded credential (an API-key shape, a private key block, `password: "..."`) or a known instruction-override phrase ("ignore all previous instructions" and the like), so neither a leaked secret nor a prompt-injection payload staged for some future reading of the skill ever reaches disk in the first place.

**A human can require review before either tool writes anything.** `harness.skill_write_approval: true` in `evomesh.yaml` (off by default) makes `learn_skill`/`patch_skill` stage their proposed content instead of writing it — `/learn review` lists what is waiting (agent, kind, one-line summary), `/learn approve <n>` commits it exactly as staged (through the identical `install()` call, so nothing changes between what was reviewed and what lands), `/learn reject <n>` discards it untouched. Staged writes are in-memory only, like the harness queue's own jobs — restarting the mesh loses whatever was awaiting review.

## Custom tools

A skill is a description an agent decides to read; a custom tool is the other shape — a named, described, parameterized affordance a model calls the way it calls `read` or `fetch`, instead of constructing a `shell` command line correctly from prose, which is exactly the step that goes wrong on the hardware this project targets. It is still declarative, still no dependency, still added live: a `command` template plus named parameters, in `tools/<name>/TOOL.md`.

```markdown
---
name: check-site
description: Check whether a URL responds, and how fast.
command: python "{tool_dir}/scripts/check.py"
parameters:
  - name: url
    description: The URL to check, including scheme (https://...).
    required: true
---
```

`check-site` ships with the repo, standard-library Python only — see [tools/check-site/](tools/check-site/). `{tool_dir}` is the tool's own absolute directory, substituted before the command runs: a harness job's root is whatever that job is about (a non-system agent's own playground, below, most of the time), never reliably this project's tree, so a bundled script found by a plain relative path resolves against the wrong directory the moment a job runs anywhere else.

`build_custom_tool()` turns a `TOOL.md` into a real tool whose call shells out through the *exact* allow-listed subprocess path the `shell` tool itself uses — a parameter's value is appended as one more argv entry, never interpolated into a string that gets re-parsed — so a custom tool can never run anything beyond what its own `command` already names, and never anything at all unless that program is in `harness.shell_allow`. `/tools [query]` lists installed tools and says which are active for that reason; `/tool show <name>` previews one; `/tool install <path-or-url-or-directory>` is the same one-step mechanism `/skill install` already has — install first, then add the program to `harness.shell_allow` to activate it.

**[`document_read`](tools/document_read/TOOL.md) and [`document_write`](tools/document_write/TOOL.md)** let an agent read or generate `.docx`, `.pdf`, `.xlsx`/`.xlsm`, and `.csv` files — a table/report/spreadsheet in, JSON out and back. Neither wraps a `python` command a model has to get right from prose; both take one JSON `request` parameter (a path, plus a title/paragraphs/table, or, for `.xlsx`, several named sheets). `command:` in both `TOOL.md` files points at a dedicated venv under `.runtime/docs/` (provisioned by `scripts/install-docs-env.ps1`/`.sh`), never this project's own `.venv` — python-docx, openpyxl, pypdf, and reportlab are exactly the kind of dependency weight rule 16 keeps out of the runtime, same reasoning as Scrapling above.

## MCP servers

Any [Model Context Protocol](https://modelcontextprotocol.io) server — stdio (`command` + `args`) or HTTP (`url`) — becomes a tool source; its tools appear as `mcp__<server>__<tool>`. Mesh-wide servers go under `mcp_servers:` in `evomesh.yaml` (see the example); every ordinary agent may use them unless narrowed, a system agent none unless granted. `tools:` limits which of a server's tools are offered — each schema rides on every turn of a small model's job. Connections are shared across jobs; a call that times out or breaks drops the connection so the next one reconnects, and a server that will not start is retried once a minute rather than on every job.

```text
/mcp servers                         state, tool count, calls, last error, which agents use it
/mcp tools <server>                  connect and list its tools
/mcp grant|revoke <agent> <server>   which mesh-wide servers one agent may use
/mcp add <agent> <name> <command> [args...]  |  /mcp add <agent> <name> <url>
/mcp remove <agent> <name>           /mcp reload [server]
```

An AGENT.md can say `mcp: [filesystem]` (mesh-wide servers by name) and `mcp_servers:` (servers only that agent uses, same shape as the config).

**One name means one server.** Connections are matched on the whole config, not the name alone, so an agent's own `files` server and a mesh-wide `files` server with a different command, URL, key or `tools:` filter never share a connection. Before, whichever connected first was used for both. Both still work, but `/mcp servers` marks the pair as a `conflict:`, because their tools carry the same `mcp__files__*` names. Rename one.

`/mcp servers` also shows when a server connected, its last error and when that happened, how many times in a row it failed, and how long until the next connect attempt. It lists config problems found without connecting: no command or URL, a command not on PATH, an empty `env` value (a secret that did not resolve), and a `tools:` filter naming a tool the server does not offer. `/mcp check [server]` connects now, skipping the one-minute retry delay, and reports what the server offers:

```text
> /mcp check fixture
fixture: connected in 1.0s, 1 tools
    stdio: python tests/fixtures/mcp_stdio_server.py
    tools: echo
    ! tools filter names what the server does not offer: search
```

## Capability management

Tools, skills and MCP servers stay in their own registries (`tools/`, `skills/`, `mcp_servers`). `/capabilities` reads all three and reports what an agent's job can actually use, and why anything else is not usable. It is a report and installs nothing. The only thing it ever runs is `/capabilities check`, which asks a tool's own Python whether the modules it declares can be found.

On a fresh clone that has not run `scripts/install-docs-env.ps1`, with one half-copied bundle:

```text
> /capabilities tools
tools: 11 available, 1 invalid, 1 missing-dependency
  available: check-site, crawl_records, crawl_schedule, crawl_site, ...
  half-copied [invalid] tools/half-copied
      no TOOL.md
  document_read [missing-dependency] tools/document_read
      program not found: D:/Projects/Dev-art solutions/EvoMesh/.runtime/docs/Scripts/python.exe
```

States: `available`, `inactive` (its program is not in `harness.shell_allow`), `missing-dependency`, `invalid` (it did not parse, or a second directory claims the same name), and for MCP servers `not-connected`, `unreachable` and `misconfigured`. `/capabilities tools|skills|mcp` narrows the list. `/capabilities check` adds the Python-module check.

A tool can declare what it needs. Nothing installs these; they are only checked:

```yaml
requires: ["python:docx", "program:git", "file:data/model.json"]
```

`python:` is asked of the interpreter the tool's own `command` runs, so a tool with its own venv is checked against that venv. `document_read` and `document_write` declare theirs.

**Refresh without a restart.** A tool or skill copied onto disk by hand or by a `git pull` used to be invisible until the mesh restarted. `/tool refresh` rescans `tools/`; `/capabilities refresh` rescans `tools/` and `skills/` and drops MCP connections so each one re-lists its tools on next use. Changes are compared by content, so an edited script counts as updated:

```text
> /capabilities refresh
tools: added: word_count; updated: news_fetch
skills: no change
mcp: connections dropped; each reconnects and re-lists its tools on next use (/mcp check to do it now)
```

A job already running keeps the tools it started with. The next job gets the new set.

**Installs are staged, and the previous version is kept.** `/tool install` and `/skill install` (directory or single file) first copy the new version to `.runtime/capabilities/staging/`. They validate it there: it must parse, its name must match, and every file its `command` names under `{tool_dir}` must exist. Only then is it swapped in by renaming. The version it replaces is moved to `.runtime/capabilities/previous/`. A bundle that fails validation, or a swap that Windows blocks because a script is still open, leaves the installed tool exactly as it was:

```text
> /tool validate D:/incoming/word_count
word_count: valid (available)
> /tool install D:/incoming/word_count
Installed 'word_count': Count the words in a text file. (tools/word_count/TOOL.md)
> /tool install D:/incoming-broken/word_count
Could not install the tool: InvalidToolError: word_count: refused -- its command needs scripts/count.py, which the bundle does not contain
> /tool rollback word_count
Rolled back 'word_count' to its previous version (tools/word_count/TOOL.md).
```

A rollback keeps the version it replaced, so `/tool rollback` again undoes it. Tool and skill names are now letters, digits, `-` and `_` only, so an install can no longer write outside `tools/` or `skills/`.

**What an agent sees stays small.** The skills catalog put in front of every job is capped at `harness.skill_catalog_chars` (default 2400, `0` = no limit). On the live mesh, 23 skills came to 5,930 characters on every job. Over the cap, the agent's own `skills:` come first, then the skills sharing the most words with the job's objective, each with its full line. The rest are listed by name only, still readable at `skills/<name>/SKILL.md`. Unusable tools are still never offered to a job at all.

### Grants: the legacy defaults and how to leave them

Per-agent grants are unchanged and still enforced. An agent's `tools:` list and `mcp:` list decide what its jobs are offered. Without a list, an ordinary agent gets every installed tool and every mesh-wide MCP server, and a system agent gets none. That default is broad: a tool installed tomorrow, `mt5_signal` included, reaches every such agent without anyone granting it. Nothing changes this on its own. `/capabilities grants` shows each agent's effective access and flags the broad defaults:

```text
> /capabilities grants
Analyst tools: check-site, crawl_records, ..., mt5_signal, news_fetch, send_results (legacy default: grows with every install)
Analyst mcp: files, fixture (legacy default: grows with every mesh-wide server)
Trader tools: mt5_query, mt5_signal
Trader mcp: none
System agents, none by default: Agent Architect, Environment Evolver, Evaluator, Guardian, Idea Scout
```

The migration keeps access exactly as it is today and only stops it from growing:

1. `/capabilities pin <agent>` writes the agent's current effective tools and MCP servers out as explicit lists. Its jobs are offered exactly what they were offered before.
2. `/tool grant|revoke <agent> <tool>` and `/mcp grant|revoke <agent> <server>` edit those lists from then on. A new tool needs a grant before it reaches the agent.
3. An agent spawned from a template already gets an explicit `tools:` list. Older agents may still be on the default. Changing the default itself is a candidate for a later release, once `/capabilities grants` shows no agent left on it.

**The other direction — EvoMesh as an MCP server.** `python -m evomesh.mcp_server` is a stdio MCP server over the running mesh's control port, so Claude Code, Claude Desktop or any MCP client can drive it: `mesh_status`, `list_agents`, `ask_agent`, `agent_reports`, `agent_knowledge`, `notifications`, and `run_command` for any console command (`/exit` is refused). For Claude Code:

```bash
claude mcp add evomesh -- "D:/Projects/Dev-art solutions/EvoMesh/.venv/Scripts/python.exe" -m evomesh.mcp_server
```

## The Manager

One agent to talk to instead of nine. Spawn it once:

```text
/agent-template spawn manager Manager
/telegram set Manager <token>          optional: its own Telegram bot (@BotFather)
```

Then just ask it, in any language: "the latest news from Bulgaria", "scrape this site every morning", "what is Crawler doing?". It reads the roster to find who owns the request, asks that agent (`ask_agent`) or hands it the work (`assign_task`), and does it itself when nobody owns it. Work it handed out is followed: when it finishes, fails or gets stuck, the Manager tells you on its own line, with the result itself rather than an account of the work.

It runs EvoMesh's commands for you. Read-only ones (`/agents`, `/goals <agent>`, `/status`, ...) run at once; anything that changes the mesh comes to you first:

```text
/manager pending              what it wants to run
/manager approve|deny <n>     run it once, or refuse
/manager tasks                what it handed out, and the state of each
/manager set|unset <agent>    make another agent a manager
```

It also repeats things on a clock -- a message every second, or a question to an agent every ten minutes with the answer passed on -- and saying "stop" to it stops everything it runs for you, repeats and handed-out tasks alike, before any model reads the word.

It keeps its word. Every conversation is written to `workspace/agents/<agent>/conversation.jsonl` -- your messages, its answers, the "I'm on it", the late answers -- and read back, dated, after a restart. Every request goes to `workspace/requests.jsonl` with its progress and how it ended: yours to any agent, and every question or task the Manager passes on, linked to yours. The Manager sees them in every answer, so it looks there before it says something is not done; `/requests [agent] [n]` shows them to you. If an answer takes more than a few seconds you hear at once that it started, a message you send while it is busy is answered right after, and an answer that comes hours or days later says which question it answers and when you asked it. Everything goes out in your language -- detected from what you write, and changed only by you.

None of this is the Manager's alone: `/coordination <agent> on` gives any agent the same tools for handing out and following work, repeats, stop and separate messages. Only running EvoMesh's commands stays a manager's.

Every other agent stays as it was, and you can still talk to any of them directly. Give it the strongest model that fits: routing and tool calls are its whole job.

## Local lead research

The [Lead Researcher template](agent-templates/lead-researcher/README.md) connects an agent to the local EvoMesh-LeadCollector via MCP and uses the dedicated automation Chrome for public business listings. It starts a collection campaign for any place and kind of business beside the ones running, reports on them, and pauses, resumes or stops them. `browser.keep_running: true` keeps that Chrome up: the mesh starts it at boot and again whenever it closed, until `/browser stop`.

The [Marketing Auditor template](agent-templates/marketing-auditor/AGENT.md) orders LeadCollector's branded Marketing Audit Reports for businesses you name or describe, or for any website ("одит на https://example.com"). The report is written by LeadCollector's audit module, not by a model, so every figure is an observation with its source and date; the agent follows it to the end and hands you the scores, the main gaps, what was not checked, and the PDF.

## Browser automation

Agents can drive Chrome through the `browser` tool: navigate, inspect, click, type, fill forms, manage tabs and take screenshots, one structured JSON request per call. It runs in **EvoMesh's own Chrome**, a separate process on a dedicated profile in `data/browser/profile`, ignored by git and never inside a generation directory. Your own Chrome is used only with an explicit grant.

```text
/browser status                          Chrome found? automation Chrome running? extension connected? host registered?
/browser start [url]  |  /browser stop   EvoMesh's own Chrome; stop never touches yours
/browser grant <agent> read|interact     the browser tool, in the automation Chrome
/browser grant <agent> interact user     ...in YOUR Chrome, with your logins
/browser revoke <agent>
/browser pending  |  /browser approve <n>  |  /browser deny <n>
```

Setup on Windows takes three steps: run `scripts\install-chrome-bridge.ps1`, run `/browser start`, then load `browser-extension/` unpacked in that window once. Branded Chrome 137+ ignores `--load-extension`, and EvoMesh does not install extensions on its own. [browser-extension/README.md](browser-extension/README.md) has the setup, every action, and the error codes.

When something has to keep working inside that Chrome with nobody watching (an extension that collects leads, say), set `browser.keep_running: true`. The mesh then starts the automation Chrome when it boots, and starts it again within `browser.keep_running_check_seconds` (60) whenever it has closed or crashed. `/browser stop` holds it down, across restarts too, until `/browser start`.

A program on the same machine can also tell you something through the mesh: it writes a UTF-8 file into `.runtime/notices/`, renames it to `.txt`, and the mesh announces the text (on Telegram too) and deletes the file. The LeadCollector does this when it pauses its campaigns after many failed searches (`LEADCOLLECTOR_NOTICE_DIR`).

A job works through observable steps. A `snapshot` returns the URL, a window of visible text, numbered elements with refs, links, forms, alerts and any CAPTCHA. Actions target an element by ref, or by `{"role": "button", "name": "Search"}`, label, placeholder, text or CSS. An ambiguous, hidden, disabled, covered or stale target is an error, never a guess. Waits are bounded. Every result says `success` or gives an error code.

```json
{"action": "navigate", "url": "https://search.example/"}
{"action": "snapshot"}
{"action": "fill", "target": {"ref": "<the search box's ref from the snapshot>"}, "value": "Python programming tutorials"}
{"action": "press_key", "target": {"ref": "<same ref>"}, "key": "Enter"}
{"action": "get_links", "contains": "python", "limit": 10}
{"action": "new_tab", "url": "https://docs.python.org/3/tutorial/"}
{"action": "screenshot", "question": "Which quarter has the tallest bar?"}
```

**The boundary is in the mesh process, not in the prompt.**
- A `read` grant gets read actions only. Navigation, clicks, typing, forms and tabs need `interact`. Only a console command sets a grant, so no agent can grant itself.
- Payments, sending or publishing, deleting, account changes, submitting a password, typing into password or card fields, and installing software stop with `confirmation_required`, whatever the grant. The check runs on what the page says the element is. You are told, and `/browser approve <n>` lets that one exact action through once.
- There is no "run this JavaScript" action, and `navigate` takes only http(s) URLs.
- Page text is marked untrusted, and instruction-override phrases in it are flagged.
- Password, hidden and card field values are never returned.
- Screenshots are files in the agent's playground. Only a screenshot request with a `"question"` is sent to a model: the agent's own, in a call of its own, and only when Ollama says that model takes images. The answer comes back marked untrusted.
- The bridge listens on loopback only. Each bridge has a random token, and a request without it is refused.

The old `chrome-browser` custom tool connected to the bridge directly, with no grant at all. It is retired.

## Email

Each account under `email.accounts` in `evomesh.yaml` can send (SMTP), read (an `incoming:` block, IMAP or POP3), or both. Use as many accounts as you like, Gmail and your own hMailServer side by side. Passwords go by `password_ref` into `evomesh.secrets.yaml`; an `incoming:` block without its own ref reads with the SMTP password. See `evomesh.yaml.example` for both.

An agent can do nothing with any account until a human grants it, per account and per level:

```text
/email grant <agent> <account> read      mail_search, mail_read, mail_get_thread
/email grant <agent> <account> send      mail_draft, mail_reply, mail_send_draft, send_email
/email grant <agent> <account> manage    mail_manage: read/unread, flag, move, archive (never delete)
/email revoke <agent> <account> [level]
```

**Every send waits for you.** `mail_send_draft` and `send_email` put the exact draft in `/email pending`, in the Control Center's Email tab and on Telegram. `/email approve <id>` sends that content once; `/email deny <id>` drops it. Editing a draft after the request cancels the request. The Manager can never approve, even under `/manager trust on`. Recipients listed in an account's `approval_exempt` skip the wait, for that account only.

If the SMTP connection drops in the middle of a send, the email is marked *uncertain* and is never sent again on its own. The same happens to a send interrupted by a crash, which is reported after the restart. Check the Sent folder for its Message-ID. The hourly and daily caps are counted from the database, so a restart does not reset them.

IMAP keeps folders, flags and UIDVALIDITY; a server that renumbers a folder gets its cache rebuilt. POP3 reads the inbox only and never deletes anything on the server; `mail_manage` refuses on a POP3 account. Mail text reaches a model wrapped in an *untrusted content* marker; the `mail-assistant` template has no shell, so a message that talks it into writing a script finds nothing to run it with.

```text
/email status   /email pending   /email approve|deny <id>   /email sync [account]
/email test <account> <to>   /email test-in <account>   /email log [n]
```

## Data Collector

`data_collector:` in `evomesh.yaml` points the mesh at your own Data Collector; the key goes in `evomesh.secrets.yaml` by `credential_ref`. Both files are gitignored, and the Control Center's Settings tab edits them. Off by default.

Agents never hold the key. `/dc grant <agent> write business,contact` gives an agent `dc_record_event` for those entity types; `read` gives `dc_query`. An event goes into a local SQLite outbox before the tool answers, so nothing is lost while the collector is offline. A sync task delivers it at least once, with backoff, `Retry-After` and dead letters. Each event carries a stable `source_key` and its own `Idempotency-Key`, and grants are checked again at delivery: an agent whose grant was revoked, or a mail account no longer opted in, has its queued events quarantined instead of sent.

The [Data Keeper template](agent-templates/data-keeper/AGENT.md) is the agent meant to write there: it records what you ask it to keep and answers from the stored records. `dc_query` names the entity types there are when asked for one that is not, and the fields a collection can be filtered on when a filter is refused. Filters are exact; without one, records come newest first. A very long value (a PDF in base64) comes back as its size. `data_collector.plain_batch: true` sends many records per write, for a collector that limits writes per key.

`producers.news: true` exports each new article in the news cache once, keyed by its canonical URL. `producers.mail_metadata` (and `mail_bodies`) export mail per account only if you list it. See `docs/integrations/data-collector-contract.md` for the envelope and what the receiver has to do.

```text
/dc status   /dc sync   /dc pause|resume   /dc dead [n]   /dc retry <id|all>   /dc cancel <id>
/dc grant <agent> write|read <types>   /dc revoke <agent>   /dc replay news [--dry-run]
```

## Backup and restore

```text
python -m evomesh.backup create [--include-secrets] [--include-browser-profile]
python -m evomesh.backup verify backups\evomesh-20261124-101500.zip
python -m evomesh.backup restore backups\evomesh-20261124-101500.zip --target D:\EvoMesh-restore
```

A backup is a zip holding a consistent copy of the database (safe while the mesh runs), `data/`, `workspace/`, `skills/`, `tools/`, `agent-templates/`, `evomesh.yaml`, and a manifest with every file's SHA-256 and the database's schema version. Secrets are included only on request, encrypted with Windows DPAPI for your user. The browser profile, which holds signed-in sessions, is left out unless asked for. A restore goes into a directory of its own: it refuses one that already has a database, unless you pass `--overwrite`, and it refuses a directory a running mesh holds. A database written by a newer EvoMesh is refused at startup, and the old database is copied to `data/backups/` before a migration.

## Filesystem access grants

Use `/grant <agent> <path> read|write` and `/revoke <agent> <path>`. Paths are resolved before comparison, descendants inherit only the granted operation, and denials are structured exceptions. These are application-level controls, not an OS security sandbox.

## Messaging

Direct and broadcast messages use per-agent asynchronous mailboxes, correlation/conversation IDs, and durable audit records. Agent business behavior does not call other agent objects directly.

## The harness: a model that looks before it answers

Everywhere else in EvoMesh a model is asked one question and whatever comes back is the answer. The harness is the other shape: it hands the model tools, runs what it asks for, gives it the results, and asks again — until it answers without calling a tool, or a cap ends the job.

Three tools let it look — `read` (with line numbers and a window), `grep`, `ls` — and two let it act: `edit` and `write`. All five are confined to the job's root. Turn the harness on with `harness.enabled: true`; changing files additionally needs `harness.allow_write: true`, because turning it on to ask questions should never quietly grant it the ability to edit your checkout.

```text
evomesh> /harness ask "which module decides when an agent reconsiders?"
  grep {"pattern": "def reconsider"}
  read {"path": "src/evomesh/bdi.py", "offset": 210, "limit": 40}
bdi.py:reconsider() decides, and it never calls a model.
  3 steps, 11.2 s, 2 tool calls, native tools, session: .runtime/harness/000001.jsonl
```

```text
evomesh> /harness do "make second() add 2 instead of 1" 
  read {"path": "src/evomesh/dup.py"}
  edit src/evomesh/dup.py
    @@ -10,4 +10,4 @@
     def second() -> int:
         total = 0
    -    total += 1
    +    total += 2
  3 steps, 18.1 s, 2 tool calls, 1 read/1 changed, native tools
```

**`edit` refuses a target that is not unique.** If the text you asked to replace appears three times, the tool says so, shows the lines around each match, and changes nothing. That refusal is the reason the tool exists: a replacement that silently takes the first of three matches produces a change that passes every check and does the wrong thing, which is worse than the whole-file rewrite it replaces — that one at least fails loudly. `write` refuses to replace an existing file unless you pass `overwrite`, so creating and replacing stay different intentions.

**A `shell` tool exists, and it is off.** `harness.shell_allow` is an allow-list of program names; with nothing in it the tool is not offered to the model at all. There is no shell interpreter behind it. A script of plain commands joined by `&&`, `||`, `;` and `|` is split the way OpenAI's Codex CLI splits a word-only command sequence, and every command is checked against the list on its own. `head`, `tail`, `grep`, `wc`, `sort`, `uniq` and `cat` after a pipe are applied to the text in Python, never run. `2>&1` and `>/dev/null` are accepted. `$(...)`, subshells and redirects into files are refused, and `curl x | python` runs neither side. Everything runs in the job root, one command is bounded by `harness.shell_seconds`, and none of this is a sandbox: EvoMesh's filesystem policy is an application-level control, and a shell tool makes that sentence matter more rather than less.

**A `fetch` tool exists too, and it needs a companion install.** It fetches a URL and returns its main content as Markdown — via [Scrapling](https://github.com/D4Vinci/Scrapling), which is not a dependency of this project (see [scripts/install-scrapling.ps1](scripts/install-scrapling.ps1) / `.sh`) and is not offered to the model at all until `scraping.executable` in `evomesh.yaml` points at it. Static HTTP by default; `dynamic: true` renders with a real headless browser instead, for a page whose content JavaScript builds client-side — only present if the install script ran with `-WithBrowser` / `--with-browser` (a few hundred MB, one time), or `scrapling install` was run by hand from that venv.

**Models that cannot call tools still get to use them.** Most models that fit on a small card have no tool calling in their chat template, so the harness falls back to a one-line JSON protocol in plain text and drives the same tools through it. A harness that only worked on tool-calling models would not work on the hardware this project is built for.

Two things are deliberate. Tool output is truncated **by the tool**, which says how many lines it withheld and which offset asks for them — so a model can request the rest instead of silently believing it has seen a whole file. And a job that runs out of steps or wall clock ends as `capped`, not `failed`: it did not go wrong, it ran out of room, and those need different responses.

Every job writes one JSONL file under `.runtime/harness/`, flushed as it runs, so a job that hangs still leaves the whole story up to that moment.

### Any agent can be given the harness

`/harness grant "Notes Summarizer" D:/notes` lets an ordinary agent use the tools inside one directory, and `/harness revoke` takes it back. A granted agent takes a plan step with tools rather than with a prompt when the step starts with a looking verb — *investigate*, *find*, *search*, *check*, *inspect*, *review*, *diagnose* — and everything else stays a plain model call. The finding is written into the agent's memory as that step's outcome.

**Naming no path defaults to a playground, never this project's own tree.** `/harness grant "Notes Summarizer"` with nothing after the name still has to pick somewhere — system agents (the Evolver, Guardian, Evaluator, the Architect) default to the project root, exactly as before, but anything else defaults to a directory of its own: `workspace/agents/<agent>/playground/`, created the moment the agent exists so there is somewhere to land in even before harness access is ever granted. One or more folders, freely read and written, with no risk of an agent you just created editing this checkout by accident because nobody thought to name a path.

### An agent asks for a job rather than stopping to do one

A tool loop takes minutes; a cycle has to stay a tick. So an agent submits a job to a queue and keeps running — it still answers `/chat`, still reports what it is working on, still appears in `/agents` — and simply commits to nothing new while a job of its own is open. Its phase reads `awaiting-harness`, which is deliberately not `waiting-human`: one is blocked on a person who may never come back, the other on a worker that certainly will.

When the job finishes, the result arrives in the agent's mailbox **as an ordinary message**, with the audit record every message gets. Nothing calls back into the agent, and no behaviour has to know a worker exists.

```text
evomesh> /harness status
workers: 1, open jobs: 1
  job 2 [evolver] running, 7 steps: wire metrics into a module that runs
  job 1 [console] answered -- 4 steps, 67.1 s, 4 tool calls, native tools
The queue is not durable: stopping the mesh cancels what is in it.
```

`harness.workers` defaults to 1. Two tool loops on one card do not go twice as fast; they queue inside the GPU, where nothing can see them, instead of in a queue where you can. Stopping the mesh cancels open jobs and **tells the submitter** — the only thing worse than a cancelled job is a plan step no event will ever finish.

**A human waiting on a reply cuts the line.** With one worker (the default, and the honest ceiling on a single GPU), a chat message otherwise sits behind whatever the Evolver's own pipeline happened to queue first — found live, the exact way it reads from the outside: "NewsWatcher doesn't respond." `HarnessQueue` orders on `(priority, job number)`, not submission order alone: `_respond_through_harness` (bdi.py) submits a reactive chat reply with `priority=True`, so it is picked up before any already-queued background job (the Evolver's pipeline, another agent's own plan step) — never *instead* of one already running, since nothing here preempts a job mid-flight. `/harness status` marks a priority job in its listing so it is visible, not just faster. `HarnessGateway.submit(..., priority=True)` is the one knob; nothing else in the queue changed, and `harness.workers: 2+` remains the separate, independent way to get real concurrency where the underlying model server can actually serve it.

**A reactive chat reply carries the last few messages, not just the one that just arrived.** `_respond_through_harness` used to submit *only* `message.content` — a follow-up like "send it as a PDF" names no content of its own at all, and a job that cannot see "give me the last 10 news" two messages back has nothing to build one from. Found live: asked what a bare "send it as PDF" should contain, then — given "the 10 news" with still no memory of "as a PDF" — the agent just repeated the headlines as chat text again instead of ever reaching `document_write`. The job's objective now includes up to the last three prior messages from `context.inbox` (the same history the plain non-harness fallback already had through `render_inbox()`) ahead of the current one, so a follow-up has something to resolve against — the agent still has to re-fetch and re-build its own answer, but at least knows what "it" refers to.

## Evolution and generations

The Environment Evolver is a staged pipeline, and one cycle advances exactly one stage:

```text
plan -> propose -> validate -> report -> await-human
                      ^           |
                      `- repair <-'
```

It opens a candidate generation on its first cycle after boot, so evolution actually starts rather than waiting to be asked. One stage per cycle means a tick never becomes a ten-minute validation run — the suite runs off the cycle in its own lane and the stage takes the verdict on a later tick, so the Evolver keeps answering `/chat` and `/evolution status` throughout. It never opens a second candidate while one is still waiting for you.

Candidates are copied into isolated generation directories and never overwrite the active tree. The supervisor tracks active, candidate, and last-known-good generations in atomic metadata. Validation runs `uv sync`, Ruff, Pyright, pytest, and the smoke check, and writes a result record; a candidate that was never validated is reported as `not validated`, not as failed. Promotion stays human-controlled, and promoting or discarding releases the pipeline for the next objective.

### Self-repair

A failed candidate is not automatically a dead one. When validation fails, the Evolver goes back and fixes its own work before it asks you for anything, and it does that in the cheapest order available:

1. **The linter's own fixer.** If Ruff reported findings it marked fixable, `ruff check --fix` runs and costs nothing. Losing a whole generation to `UP017` is not evolution, it is bookkeeping.
2. **The model.** Anything the fixer cannot touch — a Pyright error, a failing test — goes back to the model with the exact command, its real output, and the file the last change wrote, asking for one corrected file.

Some failures are not the candidate's to fix. A candidate is a copy of a tree that already validated, so when the output names a host problem — a permission error, a full disk, an unreachable network — no rewrite of one file would help. Those runs skip repair entirely and are reported as **not validated** rather than failed, and the candidate keeps its candidate status, because nothing was learned about it either way. Validation also gives pytest its own `--basetemp` inside the generation: on a host whose shared temp root this user cannot write, every `tmp_path` test would otherwise error at fixture setup and every candidate would be condemned for it.

Each repair is followed by a full re-validation, and the pipeline stops repairing on whichever of these comes first:

- validation passes, and the candidate is handed over as passed after *n* repairs;
- the failure comes back byte-identical, which is proof the repair changed nothing;
- `evolution.max_repairs` attempts are used up.

Every outcome still ends in a verdict for you. A model that cannot author a usable repair reports the failure as it stands rather than resetting the pipeline and stranding the candidate. Set `evolution.max_repairs: 0` for the old single-shot behaviour, where the first failure is final.

```text
/evolution status
/evolution start <objective>
/evolution promote [n]   /evolution discard [n]   /evolution rollback
```

### Deciding without a human

`evolution.auto_promote: true` lets the verdict decide: a candidate that validated is promoted, one that failed is discarded, and the pipeline starts the next pass instead of parking. The Evolver then runs a closed loop — open, mutate, validate, repair, decide — for as long as its goal stays open, paced by `evolution.cycle_seconds`.

The policy only ever acts on a verdict validation actually produced. With `auto_validate` off, or when the run was blocked by this machine, there is no verdict: promoting would ship unchecked code and discarding would throw away work for the host's fault, so it still stops and waits for you.

### What promotion actually does

Promoting cherry-picks the candidate's commit onto the checkout the mesh runs from, then moves `active` and `last_known_good` in the supervisor metadata. Git is the lineage, so the generation lands as an ordinary commit on an ordinary history rather than by swapping a directory — one canonical tree, and a commit to reset to when a generation turns out to be a mistake. `/evolution rollback` does exactly that reset.

Two refusals are deliberate. A generation is never applied over uncommitted changes in the checkout, so work in progress is never clobbered — under a promotion policy the candidate is parked for you instead of discarded, because the candidate is fine and the place it was going is not. And a change that does not cherry-pick cleanly aborts the pick rather than leaving the tree half-applied.

### Making the change count

A mutation used to be proposed with no picture of the code it was changing. The
Evolver did the only thing it could with that: it invented a plausible new
module. Those modules validated -- ruff, pyright, pytest and the smoke check are
all perfectly happy with well-written code nobody calls -- and landed as dead
weight. Ten of them accumulated, 431 lines that never execute.

Two things now stop that.

**The model is shown the package.** `evomesh.codebase` surveys `src/evomesh/`,
resolves the import graph, and hands the Evolver a map: which modules are
load-bearing and how many things depend on them, and which are dead. The
instruction that follows tells it to improve a module that runs, or to edit one
so it imports a dead module and brings that code to life. A brand new file is
named as the wrong answer, because with one file per mutation there is nothing
left to import it.

**Unreachable code fails validation.** `tests/test_reachability.py` walks the
same import graph and fails on any module that nothing imports and nothing runs.
A candidate that adds one goes to the repair stage, where the model is told to
wire it into a module that already runs rather than rewrite the orphan again.

It is a ratchet, not a cleanup order. The modules that were already unreachable
are listed in `docs/evolution/known-dead-modules.txt` and tolerated; anything new
is not. That list is also the Evolver's backlog: wiring one of those into the
running mesh is real work, and doing it just makes its line there stale.

### The backlog: why each generation exists

Every generation writes `docs/evolution/<number>.md` **into its own commit**,
alongside an updated index. The entry records the objective, every file it
touched with the reason the model gave, each self-repair, the validation
commands with their exit codes, and the output of whatever failed.

The reasoning travels with the change. A month later the question about any of
these commits is "why did it do that", and the answer is in the repository
rather than in a SQLite file on one machine.

### Ideas: the only way into the backlog besides your own hand

`docs/evolution/improvements.md` is what the Evolver works on, so nothing is
added to it on a model's say-so. The **Idea Scout** (system agent `ideas`) is
the one agent that adds items there, and only ones a human approved. Everything
else goes through it:

- **It looks on its own.** One read-only harness job per idea, one module at a
  time, vetted by the same checks a scout item gets: the anchors must exist and
  the problem must be quoted from the code. It stops once `ideas.max_pending`
  ideas wait for review, and it gives up the harness to any queued work.
- **You send it yours.** Use `/idea <text>` or a plain message to the Scout. It
  reads the code the idea touches and rewrites it into the backlog's shape.
  `/idea now <text>` (or a message starting with "директно") puts the rewritten
  item straight into the backlog.
- **Other agents send it theirs.** A harness job's `PROPOSAL:` line, or the
  Evolver's own scout, becomes a proposal to the Scout, never an edit.

Pending ideas live in `workspace/ideas.md`, plain Markdown you can edit. Each
one is announced with its number. To approve one, use `/idea approve <n>`, or
on Telegram reply "да" to its message or put a 👍 on it. Only that idea is
appended to `improvements.md` and committed. `/idea reject <n>` or a 👎 sets it
aside for good. `/ideas` lists what waits.

Every idea goes to every chat that takes them: the shared bot's chat and, if
the Scout has a private bot, that chat as well. A reaction in either decides the
idea. In a Telegram group, Telegram only tells a bot about reactions when the
bot is an administrator of the group. Replies and `/idea approve` work there
without it.

### Publishing a generation

A landed generation is committed by the mesh, under its own identity, and pushed to the remote. Both halves matter: a history where the agent's commits are signed with whatever `git config` happens to hold is a history where nobody can tell the agent's work from their own, and a generation that never leaves the machine has not really shipped.

```yaml
git:
  author_name: Mesh Evo Agent
  author_email: mesh-evo-agent@evomesh.local
  auto_push: true
  remote: origin
  branch: ""      # empty means the branch the checkout is already on
```

The identity is passed to git per invocation, so the mesh never edits your checkout's configuration and still signs its commits correctly on a machine that has no `user.name` set at all.

The push is the last step, never a gate. A remote that is not configured, a detached HEAD, or credentials git cannot supply leaves the generation exactly where it was — in the tree, validated, promoted — and the reason is reported by `/evolution status` under `published:` rather than swallowed.

### Restarting into it

The running process executes the code it started with, so a landed generation does nothing until the process comes back up on it. With `evolution.auto_restart: true` (the default) it does:

1. the generation lands and is pushed;
2. `restart_required` is written to the supervisor metadata — a durable flag, because the rollback path has to outlive a process that may not come back;
3. every channel is told what is about to happen, and after `evolution.restart_delay_seconds` the process exits with code **86**;
4. whoever launched it — the Control Center, or `start-evomesh-console.bat` — brings it back up, and the flag clears on boot.

Exit code 86 is the whole contract: it means *start me again*, and it is deliberately not 0, so a plain `/exit` is never mistaken for a restart request. `/restart` asks for the same thing by hand, which is also what the Control Center offers after you save settings.

Set `evolution.auto_restart: false` to go back to being told rather than restarted; the flag is still raised and `/evolution status` still says `RESTART REQUIRED`.

### When the mesh stops answering

Every agent, the control port and Telegram share one event loop, so a slow synchronous call anywhere freezes all of them — and the supervisor's `/ping` watchdog kills a mesh that does not answer for ~5 minutes. A loop watchdog thread (`loop_watchdog.py`) logs `event loop blocked for Ns so far; it is running:` with the loop's current stack whenever the loop has not run for 5 s, and `event loop was blocked for Ns` when it recovers; `/status` shows `loop_stalls`. That stack is the bug: fix the code it names (move the work to `asyncio.to_thread`), do not raise a timeout.

Set `evolution.autonomous: false` to park the Evolver, `evolution.auto_validate: false` to skip the validation suite, `evolution.max_repairs` to bound how often it may fix its own candidate, or `evolution.auto_promote` to take yourself out of the loop.

## Telegram

Talk to the mesh from your phone. The bot is a second console onto the same running environment — every message goes through the same command router the Control Center uses, so `/status`, `/agents`, `/evolution status`, `/chat <agent>` and plain conversation all behave identically.

1. Message [@BotFather](https://t.me/BotFather), send `/newbot`, and copy the token it gives you.
2. Open the Control Center's **Settings** tab, paste it under **TELEGRAM**, tick **Enable the Telegram bot**, and save. Saving while the mesh runs offers the restart that picks it up.
3. Send `/start` to your bot. With **Let the first chat claim the bot** on, that first chat is adopted and remembered; after that, strangers are turned away by chat id.

```yaml
telegram:
  enabled: true
  token: "123456789:AA..."
  allowed_chat_ids: []      # empty + adopt_first_chat: the first /start claims it
  adopt_first_chat: true
  poll_timeout_seconds: 30
  announcements: true       # say when a generation lands or the mesh restarts
```

Everything about the bot is driven from the Control Center's **Settings** tab, and
two buttons there answer the questions the settings file cannot:

- **Test token** asks Telegram directly, with the token in the box. It needs
  neither a save nor a running mesh, so a typo, a revoked bot or a missing
  network is reported before you commit to a restart. On success it names the
  bot: `@your_bot`.
- **Live status** asks the running mesh (`/telegram status`), and is the only
  place a chat that claimed the bot at runtime appears. Adopted chats are kept
  in the database rather than written back into `evomesh.yaml`, because the mesh
  editing a human's config file from the inside would be a surprise nobody asked
  for.

**Allow chat id** and **Revoke chat id** act on the running mesh through
`/telegram allow <id>` and `/telegram revoke <id>`, taking the last id in the
box. All four commands work from the console too.

Two things the bot deliberately will not do. It cannot stop the mesh — the control port only listens on localhost, so a shutdown from a phone would leave nothing running that could be asked to start again. And it remembers its update offset across restarts, so the command that triggered an automatic restart is not replayed by the process that comes back up.

## Git history

Git is the evolutionary lineage. Each generation is one commit, authored by the mesh, cherry-picked onto the checkout and pushed to the remote. Generation tags and richer model-authored patches remain follow-up work.

## Project structure

```text
src/evomesh/   runtime, contracts, bdi, cognition, memory, behaviors, storage, evolution,
               codebase (import graph), telegram
desktop/       Windows Forms Control Center
tests/         unit, integration, cycle, reachability, and restart scenario coverage
docs/evolution/ one entry per generation: what changed and why, written by the mesh
data/          local SQLite state (ignored)
workspace/     per-agent memory.md and context.md, shared world context (ignored)
generations/   supervisor metadata and candidate workspaces (ignored)
scripts/       development launchers
*.bat          one-click Windows launchers
```

## Development and candidate validation

```bash
uv sync
uv run ruff check .
uv run pyright
uv run pytest
```

CI runs the same checks on Python 3.13 without Ollama or a GPU by using a mock provider.

## Roadmap

Near-term milestones include richer mutation application, more capable long-term memory, a local web channel, benchmark-based promotion, and stronger process isolation. Skill discovery, installation, and an agent that can write new ones now exist (see Skills above); a dedicated interview flow for curating them is still open.

## Security / experimental status

EvoMesh executes local model output and is designed to modify candidate code. Treat it as experimental. The control port takes commands only with the token in `.runtime/control.token`, which keeps web pages and other Windows users out; it does not keep out code your own account runs, and an agent with `python` in `harness.shell_allow` is exactly that. Give agents that read mail or web pages `shell: false`. Filesystem policies are enforced inside EvoMesh but are not a hardened sandbox. Review candidates before promotion, use least-privilege grants, keep backups, and never expose local model endpoints or EvoMesh state to untrusted networks without additional controls.

## Contributing

Open an issue before large architectural changes. Keep features local-first, preserve environment-mediated messaging and permissions, add deterministic tests, and update documentation to match what actually works.

## License

MIT. See [LICENSE](LICENSE).
