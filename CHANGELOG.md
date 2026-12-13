# Changelog

All notable changes to EvoMesh are documented in this file.

## [Unreleased]

### Added

- Another program on the same machine can tell the human something: a UTF-8 `.txt` file in `.runtime/notices/` is announced on every listening channel and deleted. The LeadCollector uses it when it pauses its campaigns.

## [0.11.0-alpha.1] - 2026-12-06

Agents that remember what you asked them and what they told you, answer within seconds in your own language, and say what a late answer is about -- plus agents that collect leads, audit websites and keep what you ask them to keep in your Data Collector.

### Added

- `data_collector.plain_batch`: send through `/records/batch`, many records per write and settled per item, instead of one create per event; the collector limits writes per key (30 a minute by default), which one-per-request cannot keep up with. A 429 ends the round instead of spending it.
- A plain create (no upsert-batch) stores the payload fields at the top of the Data Collector record and the rest of the envelope under `dc_event`, so the collector's dashboard shows columns; `dc_query` maps `payload.x` filters onto it.
- `lead-researcher` agent template: runs and manages collection campaigns in a local EvoMesh-LeadCollector over MCP -- any place and kind of business, beside the campaigns already running -- reports on them, pauses, resumes and stops them, and starts EvoMesh's own Chrome when the collector's browser worker is not checked in.
- `marketing-auditor` agent template: orders LeadCollector's branded Marketing Audit Reports (PDF) for businesses a human names or describes, or for any website, follows them to the end and reports the overall and category scores, the main gaps, what was not checked, and the PDF.
- `data-keeper` agent template: the one agent that records into the Data Collector what a human asks it to keep, and answers from it. It starts with no grant; the news-cache import can be attributed to it (`producers.news_agent`) instead of NewsWatcher.
- **Every conversation and every request is kept.** Each agent's conversation with its human is written to `workspace/agents/<slug>/conversation.jsonl` (the human's messages, the answers, the "I'm on it", the late answers and notes) and survives restarts; the agent reads it back, dated. Every request -- a human's to any agent, and every question or task one agent passes to another, with its parent -- goes to `workspace/requests.jsonl` with its progress and how it ended. The Manager sees its requests in every answer and in `task_status`; `/requests [agent] [n]` shows them.
- **The conversation's language is the human's.** Detected from what they write (a bare link or "ok" changes nothing) and changed only by them; agents are told to keep it even when a tool or another agent answered in another language, questions the Manager passes on carry it, and the mesh's own lines (acknowledgements, late-answer headers, failures, task reports) are said in it -- Bulgarian and English for now.
- A human hears within seconds that the work started (8 s, was 45 s), and Telegram shows "typing" at once. A message sent while the agent is still busy is answered right after, on their line, instead of being dropped.
- A late answer says what it answers and when that was asked ("По въпроса ти от преди 3 дни, на 05.12 16:27 (...)"); a relayed one names the human's own question.
- `dc_query` lists the entity types there are when given one that is not, names the filterable fields when a filter is refused, says that filters are exact only, and replaces very long values (a PDF in base64) with their size. `data.x` filters address the record like `payload.x`.
- `/agents <agent>` shows that one agent.
- `browser.keep_running`: the mesh starts the automation Chrome at boot and again whenever it has closed, so whatever runs inside it keeps working. `/browser stop` holds it down until `/browser start`; `/browser status` shows which.

### Fixed

- A reactive agent now works a goal another agent assigned it. `assign_task` left the goal runnable with zero cycles: a reactive agent never cycled, and priority 8 ranked the goal behind the agent's own standing work. It now cycles when its next goal was requested by someone else, and `assign_task` uses priority 2, like a delegation.
- Installing an agent template that already lives in `agent-templates/` no longer deletes it: the in-place install copied the directory onto itself after removing it.
- An answer that outran another agent's `ask_agent` now goes back to the agent that asked; for the Manager, that means to the human on its line. It used to land in the answering agent's own inbox and was lost, so the Manager kept saying the work was still running after it had finished.
- The Manager's report on a finished task no longer times out: `ask_agent` waited 210 s on a Manager that may take 280 s. A "still working" reply is no longer passed on as the report.
- A tool that raises `KeyError` (a misspelt agent name in `mesh_command "/goals DataKeeper"`) answers with a refusal the model can fix instead of ending the whole job; agent names match without spaces, hyphens or case ("DataKeeper" is "Data Keeper").
- A job that used tools and then stopped with an empty answer is asked once to write it from what its tools returned. Found live: an audit was finished at step 13 and the job ended 175 steps later with nothing, so the human heard "it ended without an answer" while the PDF sat on disk.
- A PDF or other deliverable that an answer names by absolute path inside the agent's own workspace now also gets a `FILE:` line, so Telegram sends the file instead of the path. Answers are also told to name a file a tool produced, not only one they wrote with `document_write`.

## [0.10.0-alpha.1] - 2026-11-24

Mail an agent can read, a Data Collector it can feed, and a backup you can restore. The plan behind it is `docs/release/v1-readiness-audit.md`.

### Added

- **Reading mail, from as many accounts as you have.** An account's new `incoming:` block reads over IMAP (folders, flags, moves) or POP3 (inbox only, nothing ever deleted on the server), with the same password as its SMTP side unless it names its own. Gmail and hMailServer are both in `evomesh.yaml.example`. New mail is kept in the database. A folder the server renumbers (UIDVALIDITY) is rebuilt instead of duplicated, and a message removed elsewhere disappears here too.
- **Mail tools behind three grants per account.** `read` (`mail_search`, `mail_read`, `mail_get_thread`), `send` (`mail_draft`, `mail_reply` with correct In-Reply-To/References, `mail_send_draft`, `send_email`) and `manage` (`mail_manage`: read, flag, move, archive; there is no delete). `/email grant <agent> <account> read|send|manage`.
- **The `mail-assistant` template**, reactive and with no access until granted, and the `email-workflow` and `data-collector` skills.
- **A Data Collector outbox.** `data_collector:` in `evomesh.yaml` (key by `credential_ref`), `/dc grant <agent> write|read <types>`, and the `dc_record_event`/`dc_query` tools. Events are stored locally before the tool answers and delivered at least once, with backoff, `Retry-After`, dead letters (`/dc dead`, `/dc retry`) and per-item handling of a 207. Grants are checked again at delivery, so a revoked agent's queued events are quarantined, not sent. `producers.news` exports each new cached article once, keyed by its canonical URL. Mail export is per account and off unless listed.
- **The Control Center** has an Email tab (accounts, the approval queue, approve and deny) and a Data Collector section in Settings that writes the key only to `evomesh.secrets.yaml`.
- **`python -m evomesh.backup create|verify|restore`.** A checksummed zip of the database (consistent while the mesh runs), workspace, skills, tools, templates and config. Secrets are included only on request, DPAPI-encrypted for your Windows user. A restore goes only into a directory of its own unless `--overwrite`.
- **`shell: false` per agent.** Its harness jobs get no shell whatever `harness.shell_allow` says. The mail template uses it.

### Changed

- **Every email waits for a human.** `send_email` used to send the moment a granted agent called it. Now it, like `mail_send_draft`, queues the exact draft for `/email approve <id>`, which sends that content once. Editing the draft cancels the request. The Manager may never approve. `approval_exempt` lists recipients that skip the wait for one account. An agent that relied on `send_email` going straight out now gets "waiting for approval" back.
- **An SMTP send that may or may not have happened is never retried.** It is marked uncertain and announced with its Message-ID, including after a crash mid-send. The hourly cap is now counted from the database and survives a restart, and there is a daily cap (`max_per_day`, 100).
- **The database refuses to be opened by an older EvoMesh** than the one that last migrated it, and is copied to `data/backups/` before a migration runs.

### Security

- **A web page could command the mesh.** The control port ran every line that parsed as JSON, and it answered and skipped every line that did not. A `fetch()` from any page to `127.0.0.1:8765` therefore worked: the HTTP request line and headers were skipped one by one, and the body ran as a console command (`/exit`, `/email grant`, `/manager trust on`). Now a line that is not a JSON object ends the connection. Every command except `/ping` must also carry the token the mesh writes to `.runtime/control.token` at each start; on Windows only the current user can read that file. The Control Center, `evomesh-service`, `install-services.ps1`, `python -m evomesh.mcp_server` and the Crawler's `crawl_schedule` tool all send it. A script of your own that talks to the port must read that file and add `"token"` to each request.

### Fixed

- A test passed an install path with a space unquoted; on a checkout under `Dev-art solutions` it failed locally while CI, with no space, stayed green.

Found in a real evening of asking the Manager for "the 20 latest headlines in Bulgarian, as a PDF":

- **An agent remembers the conversation, both sides.** A harness answer used to see only the last three incoming messages and none of its own replies, so "as a PDF" did not know which list. It now sees the newest turns of the conversation, its own answers included, within a fixed budget.
- **A human hears at once.** A question that takes longer than 45 seconds is answered "still working on that, I will send the answer here", and the answer follows on the agent's own line when it is done. It used to wait up to almost five minutes, then say "Still working on that (harness job 31)", and the real answer was fed back into the agent's own inbox and never reached the person who asked.
- **"How far did you get?" while an agent works gets the truth.** It used to be answered from memory, with no tools, and the Manager invented "the mesh is waiting for the harness, 0 cycles". It now says what is really running and for how long, without a model.
- **Asking a busy agent answers at once.** `ask_agent` waited three and a half minutes, twice, on an agent tied up with its own long job. It now says that agent is busy, with what, and for how long.
- **A file is named where it was written.** A PDF another agent made was passed on under the Manager's own directory, where it was not. `FILE:` lines are made absolute against the agent that wrote them, and a message an agent sends on its own (a task's report, a late answer) now uploads its file on Telegram as a reply does.
- **Work a human asked for goes first.** A plan step of a goal somebody asked for goes ahead of every other waiting background job, never ahead of a human's reactive question.

## [0.9.0-alpha.1] - 2026-11-22

The Manager learned from a night of being talked to on Telegram: it sends separate messages, repeats anything on a clock, stops what you name, lists what it runs with numbers, does what you ask without asking back, and every goal now says who asked for it. None of it is the Manager's alone: any agent can be given the same tools.

### Added

- **The Manager can send separate messages** (`message_human`): one per item when asked ("each number in its own message"), or a progress note during long work, on its own line; its answer still goes out last. At most 20 a minute.
- **The Manager repeats things on a clock** (`repeat`): a message ("count every second", `{n}` counts) or a question to an agent whose answer it passes on ("the news every ten minutes"). The clock is code, not a model; a run never overlaps the last, and each repeat is bounded (600 runs by default). A repeated question asks only for what is new, and a run with nothing new sends nothing. Found live: asked for "the news every 30 seconds, nothing twice", the Manager added a goal on NewsWatcher whose results reached no one.
- **Every goal knows who asked for it** (`Goal.requested_by`), whichever way it was made for another agent: `assign_task`, a delegation, or a `/goal add` a manager ran (a human's own is "you"). The numbered list shows, for any agent, what it handed to others and what others handed to it, and "stop 2" reaches it wherever it lives; `/goals <agent>` says "(from Manager)". Asked for: the human gave work to one agent, which created it on another, and nothing showed where it had gone.
- **Coordination is for any agent, not only the Manager.** `/coordination <agent> on` (or `coordination: true` in a template) gives an agent the same tools: the roster, `assign_task` and following it, `repeat`, `stop`, the numbered `task_status`, and `message_human`; "stop" and "stop 2" work on its line. Running console commands stays a manager's alone. Off by default for other agents, since every tool schema rides on every turn.
- **One numbered list of what the Manager runs for you.** "Give me your tasks" shows every repeat and every running handed-out task, numbered, then what finished lately; "stop 2" ("спри 2", "стоп номер 2") stops that one before any model reads it, and the rest keeps running. `/manager tasks` and `/manager stop <n>` use the same numbers.
- **"Stop the news" stops the news.** A stop word followed by what to stop matches the running list by its words: one match is stopped at once, several are listed to pick by number, none goes to the model. Found live: "спри да ми пращаш новини" reached a model that could not see its repeats, and the news kept coming.
- **Repeats survive a restart.** The mesh restarts itself whenever a generation lands, and a repeat used to end with it, quietly. It is saved after every run and starts again where it was.
- **What you ask the Manager for, it does.** A command that changes what agents do (goals, start/stop, model, context, a cycle) runs without approval when your own message asked for it; the same command started by a repeat, a report or another agent's answer still waits. Commands that change what agents may do (grants, installs, deletes, restart) wait for a plain "yes" ("no" refuses) instead of `/manager approve <n>`, and `/manager trust on` lets those run too when you asked.
- **"Stop" stops everything the Manager runs for you**, before any model reads it: every repeat and every handed-out task (the goal on the other agent is cancelled). `/manager stop` does the same; the Manager can also stop just one.

### Fixed

- An agent's own Telegram bot no longer puts its name in front of every answer ("Manager> ..."): a private line only ever has one agent.

## [0.8.0-alpha.1] - 2026-11-22

One agent to talk to. Nine agents meant knowing which one owns news, which one crawls, and which console command does what; the Manager knows instead.

### Added

- **The Manager** (`agent-templates/manager`, `manager.py`): the human's point of contact, in the console, the Control Center's chat or its own Telegram bot. Every other agent stays as it was and can still be talked to directly.
  - It reads `mesh_agents` (each agent's purpose, skills, tools and current work) to find who owns a request, asks that agent with `ask_agent` for a quick answer, or hands it longer work with `assign_task`. It does the work itself when nobody owns it.
  - Handed-out work is followed: when the goal finishes, fails or stalls, the Manager writes the human a message on its own line. It asks the agent for the actual result first when the closing report only describes it. The tasks persist across restarts; `/manager tasks` lists them.
  - `mesh_command` runs EvoMesh commands. Read-only ones run at once. Anything that changes the mesh is sent to the human as `/manager approve <n>`. The read/write decision is a table in code, never the model's; `/exit` and `/manager` itself are unreachable, so it cannot approve its own requests or widen its own access.
  - `/manager set|unset <agent>` makes any ordinary agent one.
- **Screenshot questions.** `{"action": "screenshot", "question": "..."}` sends that one image to the agent's own provider and model, in a call of its own, and returns the answer as `visual_analysis`. The job's transcript stays text.
  - On Ollama, only a model whose `/api/show` capabilities list `vision` is sent the image. A text-only model would answer from the question alone.
  - The answer is page content: marked untrusted, checked for injection phrases, bounded by `browser.vision_answer_chars`, with a reasoning model's thinking removed.
  - Bounded. The image is shrunk by the extension so neither side exceeds `browser.vision_max_side` (1024). A full-resolution capture of one Wikipedia page was 3636 image tokens and minutes of GPU on the live machine. The output is capped by `browser.vision_max_tokens`, and an Ollama model that lists `thinking` is told not to think.
  - The extension is 2.0.1 (the shrinking); reload it.
  - A failed or slow answer never loses the saved screenshot. `browser.vision: false` refuses questions.
  - `look()` on the Ollama, OpenAI-compatible and Anthropic providers, each in its own image shape.

- **The mesh keeps its local Ollama up.** Before the agents start, and then every minute, the mesh checks each local Ollama provider's `/api/version`. When nothing answers and no `ollama serve` is already running, it starts `ollama serve` itself, detached, so a `/restart` does not unload the models. The log is `.runtime/logs/ollama-serve.log`. Only a local `base_url` is started, a server EvoMesh did not start is never stopped, and `autostart: false` on the provider turns it off, as does the new "Start Ollama if it is not running" box in the Control Center's Settings tab: with it off, EvoMesh only uses an Ollama you started yourself. Before this, only `scripts/run-supervised.ps1` started Ollama; a mesh started from the Control Center did not. On 2026-11-21 Ollama's own auto-update closed the server, its relaunch failed with 0xc0000142, and every job ended in `ConnectError`.

### Fixed

- **`ask_agent` could not be answered with one priority worker.** The asking job holds that worker while it waits, and the asked agent answers through a priority job of its own, which queued behind the asker until the ask timed out. The wait now lends a one-job worker, and outlasts the asked agent's own reply limit.
- **Starting the Control Center again showed "already running" and nothing else**, while the running one sat hidden in the tray (closing its window only hides it). A second start now brings the running window back and exits.
- **Saving the Control Center's Settings tab erased configuration it had no control for.** It rewrote `evomesh.yaml` from the fields it knew: the live file's `harness:` block had 43 lines and the writer knew 13, and `scraping:`, `browser:`, `email:`, a provider's `kind:` and `max_output_tokens:` were all dropped. Every key it has no field for is now kept and written back where it was. The desktop self-test round-trips a file with such keys at every level.
- **Idea Scout's cycle failed every time** with `OverflowError` once its recurring goal had stalled more than about 1024 times: the stall cooldown doubled without a bound. The doubling is now capped, and the cooldown stays at its one-hour ceiling.
- **`/browser stop` could not find EvoMesh's Chrome** when the checkout's path had a space in it, as on the machine it was built on. Windows quotes the whole `"--user-data-dir=..."` argument, and the old pattern read the path only up to the space. Nothing else was stopped by mistake. The lifecycle test now also runs on a spaced path.
- `scripts/com.evomesh.browser_bridge.json`, written by `install-chrome-bridge.ps1` with this machine's path in it, is ignored by git.

## [0.7.0-alpha.1] - 2026-11-21

A browser agents can drive, behind a boundary they cannot reach around.
EvoMesh starts its own Chrome on a dedicated profile, and an agent with a
grant navigates, inspects, clicks, types and fills forms through structured
actions. Payments, sending, deleting and logins stop for a human. Before
this, the bridge could only list, read and navigate tabs. It did so in the
human's own signed-in Chrome, for any agent offered the tool, over an
unauthenticated port.

### Added

- **The `browser` tool**, one JSON request per call, offered only to an
  agent with `/browser grant <agent> read|interact`.
  - Read: `snapshot`, `read_page`, `get_links`, `get_elements`,
    `get_page_structure`, `get_page_metadata`, `get_element_attributes`,
    `list_tabs`, `get_active_tab`, `screenshot`, `element_screenshot`,
    `wait_for_element`, `wait_for_navigation`.
  - Act: `navigate`, `back`, `forward`, `reload`, `new_tab`, `switch_tab`,
    `close_tab`, `click`, `double_click`, `fill`, `type_text`, `clear`,
    `press_key`, `scroll`, `select_option`, `check`, `uncheck`,
    `start_browser`, `stop_browser`.
  - Every result says `success` or gives an error code.
- **Element targeting without guessing** (`browser-extension/page_agent.js`).
  - Targets: a snapshot ref, role and accessible name, label, placeholder,
    visible text or CSS.
  - Ambiguous, hidden, disabled and covered targets are errors that list the
    candidates. A ref from before a navigation, or of an element that left
    the DOM, is `stale_ref`. Waits are bounded.
  - Typing goes through the native value setter and `input` events, so React
    and Vue see it. Enter in a form calls `requestSubmit()`. A scroll waits,
    within its bound, for infinite-scroll content.
- **Compact snapshots for small models.** URL, a window of visible text,
  numbered elements, links, forms, alerts, dialogs, and `human_required` for
  a CAPTCHA or bot check, paged with offsets. Password, hidden and card
  values are never returned.
- **Screenshots as files.** The visible tab, or one element cropped, saved to
  the agent's playground under `screenshots/`. Size-capped, the newest 20
  kept, never sent to a model. Replies over native messaging's 1 MB limit go
  in pieces.
- **EvoMesh's own Chrome.**
  - Commands: `/browser start|stop|status`.
  - A dedicated profile in `data/browser/profile`. It is found again after a
    mesh restart by its `--user-data-dir`, and stopped only as that process
    tree. Your Chrome is never touched.
  - `/browser status` reports Chrome, the profile, whether the extension is
    installed and connected, and the native-host registration.
- **Human confirmation at the execution boundary.** It covers payments,
  sending or publishing, deleting and account changes, submitting a
  password, typing into password or card fields, and installing software.
  It is judged on what the page says the element is, in the mesh process.
  The human is told and runs `/browser approve|deny <n>`. An approval is
  good for that agent, that exact action, once.

### Changed

- **The bridge authenticates and no longer shares a port.**
  - Each bridge listens on a free loopback port with a random token, and
    registers both, plus the Chrome process that started it, in
    `data/browser/bridges/`.
  - A request without the token is refused, and so is a request line over
    64 KB or one that never arrives.
  - The registration is how the automation session is told from the human's.
    An agent reaches your Chrome only with `/browser grant <agent> ... user`.
- **The extension has a fixed id** (`fgefcelipaiabacacgjcdkgachkdchcm`, from a
  public key in its manifest), so `install-chrome-bridge.ps1` needs no
  argument. It also declares the `alarms` permission its reconnect timer
  always used.

### Removed

- **The `chrome-browser` custom tool.** It connected to the bridge directly,
  with no grant at all, from any agent offered it. Agents that listed it see
  it under `/capabilities grants` as not installed; give them
  `/browser grant` instead.

## [0.6.0-alpha.1] - 2026-11-21

Capabilities you can see, refresh and roll back. Tools, skills and MCP servers
stay in their own registries, and `/capabilities` reports across all three what
a job can actually use and why the rest is not usable. A tool copied onto disk
is live after `/tool refresh`, not after a restart. An install that would break
a working tool is refused before it touches it. Two different MCP servers under
one name no longer share a connection. Also in this release: the Crawler's
`crawl_records` and the Evolver's idea previews, listed below.

### Added

- **`/capabilities`: what is usable, and why not.** One report over
  `tools/`, `skills/` and `mcp_servers`, with a state per capability:
  available, inactive (its program is not allow-listed), missing-dependency,
  invalid, misconfigured, not-connected or unreachable, and the reason
  underneath. Before, a broken `TOOL.md` was one log line at startup and then
  simply absent; a tool whose venv was gone looked fine until its first
  call. `/capabilities check` also asks each tool's own interpreter whether
  the modules it declares are importable (`importlib.util.find_spec`, which
  runs nothing).
- **`requires:` in a TOOL.md.** `python:<module>`, `program:<name>`,
  `file:<path>`: checked, never installed. `document_read` and
  `document_write` declare python-docx, pypdf, openpyxl and reportlab.
- **Refresh without a restart.** `/tool refresh` and `/capabilities refresh`
  rescan `tools/` and `skills/` and report what was added, updated (by
  content, so an edited script counts), removed or invalid. Before, a tool
  that arrived by `git pull` stayed invisible until the mesh restarted.
  `/capabilities refresh` also drops MCP connections so each re-lists its
  tools.
- **Staged installs, with the previous version kept.** `/tool install` and
  `/skill install` copy the new version into `.runtime/capabilities/staging`,
  validate it there, and only then swap it in by rename. The version it
  replaces goes to `.runtime/capabilities/previous`, and `/tool rollback
  <name>` puts it back. Before, an install was `rmtree` then `copytree`: a
  bundle naming a script it did not ship, a copy that failed halfway, or a
  script Windows held open left a working tool deleted and the new one
  partial. Reinstalling a tool from its own directory used to delete it.
  `/tool validate <dir-or-name>` runs the same checks without installing.
- **`/mcp check [server]` and a fuller `/mcp servers`.** `/mcp check`
  connects now, skipping the one-minute retry delay, and lists what the
  server offers. `/mcp servers` adds when it connected, its last error and
  when, failures in a row, the time to the next attempt, who configures it,
  and config problems found without connecting: no command or URL, a
  command not on PATH, an empty `env` value, a `tools:` filter naming a
  tool the server does not offer. A refused HTTP connect used to read
  "unhandled errors in a TaskGroup (1 sub-exception)"; it now names the
  real error.
- **`/capabilities grants`, `/capabilities pin`, `/tool grant|revoke`.** The
  legacy default (no `tools:` or `mcp:` list on an ordinary agent: every
  installed tool and every mesh-wide server, `mt5_signal` included) is
  unchanged but now visible. `pin` writes an agent's current effective
  access out as explicit lists, so nothing it can do changes, and from then
  on a new tool needs a grant. README has the migration path.
- **A budgeted skills catalog.** `harness.skill_catalog_chars` (default
  2400, `0` = no limit) caps the catalog put in front of every job. On the
  live mesh, 23 skills came to 5,930 characters. Over the cap, the agent's
  own skills, then those sharing the most words with the objective, keep
  their line; the rest are named.

- **The Crawler turns a listing into a CSV (`crawl_records`).** One row per
  record with its link in `url`, one column per field. Nested fields become
  dotted columns, and Unix times get a readable `_utc` twin. It reads the
  data the listing is drawn from: the JSON itself, a browser's view of it,
  JSON the page embeds, or the same URL with `format=json`. The records are
  the list with the most items × fields², so a tag menu or a category
  aggregation never wins over the real records. It follows `?page=N` with
  a randomized order's seed pinned, and stops inside its time budget with
  the request that continues into the same file (records kept once, by id,
  in `results/<file>.jsonl`). Found on Kickstarter's discover page: as text
  it gave 12 of 20,300 projects and no links. The first live run collected
  2,398 projects × 121 columns. README has the worked example.
- **A harness step gets its goal's own words.** When the plan paraphrases a
  goal, the job now also carries the goal text. Before this, "Crawl the
  Kickstarter discover URL with the specified file name" made the job guess
  the URL, the file and the page count.
- **The Evolver tries a waiting idea instead of idling.** With nothing
  evidenced to do and ideas waiting for a human, it runs the oldest idea's
  first step exactly like a backlog step (same work order, validation and
  review) on a candidate it never lands, whatever the verdict and whatever
  `auto_promote` says. The verdict and the size of the change are written
  on the idea (`/ideas`, `/idea show`, Telegram), and the whole diff goes to
  `workspace/idea-previews/<n>.patch`. Approval stays the human's (rule 24).
  `evolution.preview_ideas: false` turns it off. Before this, the mesh sat on
  generation 1687 for twenty days while ten ideas waited. Once you approve a
  previewed idea whose change validated, its step lands **that patch**: no
  second harness job, nothing you did not see. It is still validated again on
  the tree as it stands, and a patch that no longer applies falls back to an
  ordinary job.
- **`news_fetch` remembers what it showed you.** With `"unseen": true` it
  returns only headlines this agent has never been handed. The memory is
  `.news_seen.json` in the agent's own playground, keyed by a folded title so
  the same story under another dash or case is not new, and kept for
  `cache_days`. Only what is returned is remembered, so a `limit` never hides
  the rest. Measured before: NewsAnalyzer's jobs averaged 37 steps, about 30%
  of them hand-kept "already assessed" bookkeeping (its own cache files,
  scripts to diff them, edits with misremembered anchors). The skill and the
  template's goal now say to use `unseen` and keep no list.
- `/goal text <agent> <id> "<text>"` rewords a goal in place. A template's
  goal text is copied at spawn time and never follows the template later.

- `sed` works in the harness shell, after a pipe and over a file: `-n`,
  `-E`, `-e`, addresses (`N`, `$`, `/re/`, ranges, `!`) and `p`, `d`, `q`,
  `=`, `s///`. It is applied in Python, never run; `-i` and `w` are refused.
- `test -f x` and `[ -d x ]` answer with an exit code, inside the job root
  only.
- A missing file named like one of the job's tools (`recent_reports.json`)
  says that it is a tool to call.

### Fixed

- **Two MCP servers under one name shared one connection.** An agent's own
  `files` server and a mesh-wide `files` server with another command, URL,
  key or tool filter used whichever connected first, so one agent's jobs
  called the other's program. Connections are now matched on the whole
  config; a different one gets its own connection, and `/mcp servers` marks
  the pair as a conflict, since their tool names are the same.
- **A tool or skill name could be a path.** An install named `../x` wrote
  outside `tools/`. Names are now letters, digits, `-` and `_`. Every
  shipped and installed name already was. When two directories claim one
  name, the one named after it wins and the other is reported, not the one
  that sorts first.
- **Git commands could reach the repository around a plain folder.** I
  traced every git call the suite makes (`GIT_TRACE_SETUP`). A scratch folder
  without its own `.git` sent `git status`, `git worktree remove --force`,
  `git branch -D evomesh/candidate-NNNNNN` and `git worktree prune` to the
  real checkout, the one a live mesh may be using. `prune_stale` and
  `baseline_key` now make the own-repository check `create()` already made
  (rule 11). The tests set `GIT_CEILING_DIRECTORIES` to their temp root, so
  git cannot climb out of it at all. Every mesh git call passes
  `--no-optional-locks`, so polling `git status` never takes
  `.git/index.lock`. A stale empty lock had blocked commits twice that day.
- **A candidate was failed for a root file it inherited.** The hygiene
  check ran the live process's `KNOWN_ROOT_FILES`, not the candidate's, so
  when `.mailmap` was committed without a list entry, every candidate failed.
  Generation 1689 made the correct fix in its own `codebase.py` and still
  failed, and its repair job then deleted `.mailmap` as the message told it
  to. The check now flags only root files that are not in the candidate's
  parent commit. A file already in the tree is the baseline's business, and
  the root-file test runs in the candidate's own pytest with its own list.
- A quoted `|` or `&&` (`grep '|'`) was parsed as an operator. The shell
  now has its own POSIX tokenizer that remembers quoting.
- `grep` without `-E` read a bare `|` as alternation and matched every
  line; `| + ? ( ) { }` are literal in a basic regular expression.

## [0.5.0-alpha.1] - 2026-10-31

Agents that reach further and refuse less. The harness's shell now runs the
commands a model actually writes, after a study of OpenAI's Codex CLI measured
against 501 real sessions. The Crawler falls back through eight ways to fetch a
page. Agents keep a knowledge wiki and a report journal, can send email and can
use MCP servers. EvoMesh itself is an MCP server.

### Added

- **A knowledge wiki, a report journal, email and MCP.** Each ordinary agent
  keeps a wiki after Karpathy's "LLM wiki": `raw/` holds what memory
  compaction folds away, `pages/` plus an index hold what it learned, and
  lint is code. It is reached through `wiki_search`, `wiki_read` and
  `wiki_write`, and relevant index lines ride in the prompt inside the memory
  budget. Every report a recurring goal announces lands in `reports.md`
  (`/reports <agent> [n]`, `recent_reports` tool). `send_email` is offered
  only to agents granted a named SMTP account, with an allow-list, an hourly
  limit and an audit file. MCP servers are tool sources with per-agent access
  and per-server tool allow-lists, and `mcp_server.py` exposes EvoMesh itself
  over the control port.

- **The harness's shell takes the commands models actually write.** Lessons
  from OpenAI's Codex CLI, measured against the last 501 harness sessions,
  where 36% of all tool calls were refused:
  - A script of plain commands joined by `&&`, `||`, `;` and `|` runs as that
    sequence (Codex's "word-only command sequence"). Each command still goes
    through `harness.shell_allow` or the read-only translation on its own, and
    `head`, `tail`, `grep`, `wc`, `sort`, `uniq` and `cat` after a pipe are
    applied to the text, never run. `2>&1`, `2>/dev/null` and `>/dev/null`
    are accepted; a redirect into a file is still refused. Replayed, 87% of
    the 1,962 refused shell calls would now run.
  - `python3 - <<'EOF' ... EOF` runs as `python -c`.
  - `find` understands `-type`, `-path`, `-not`/`!`, `-o`, `-maxdepth` and the
    `-prune` idiom. `find /` searches the job root and says so.
  - A program no longer inherits stdin: one that reads it gets end-of-file
    instead of hanging until the timeout.
  - A command that times out returns what it printed before it was stopped.
  - Long command output keeps its start and its end (one third and two
    thirds), so a test run's verdict on its last line reaches the model.
  - `edit` lands an anchor that misses only by trailing whitespace, a
    consistent indentation shift (with `new` shifted the same way),
    typographic quotes and dashes, or copied `NNNNN| ` prefixes. It does so
    only when exactly one place matches (Codex `apply_patch`'s
    `seek_sequence`).
  - `write` replaces a file this job has already read without
    `"overwrite": true`.
- Fixed: an agent spawned from a template before `config.json` was copied
  into playgrounds never got one, and the merge of new keys skipped a missing
  file. NewsAnalyzer spent most of its jobs hunting for it. A missing copy is
  now restored whole at startup.
- Fixed: `.mailmap` is a known root file, so CI is green again.

- **The Crawler finds another way in.** Give it a URL and it no longer stops
  at the first fetcher that fails. Every page goes through a fallback chain:
  Scrapling, plain HTTP, curl, a headless browser, the stealth browser, the
  local Chrome/Edge, then the Wayback Machine's copy or r.jina.ai's reading.
  Each result is judged rather than trusted by exit code: a 403, a bot wall
  (Cloudflare, DataDome, PerimeterX, Imperva) or an empty JavaScript shell
  counts as a failure, and the next strategy is tried. Each page says which
  way got it (`[via stealth]`); what worked on a site is remembered in the
  agent's `crawls/strategies.json` and tried first next time; a start page
  with no links is crawled through the site's sitemap or RSS feed.
  - New tool `fetch_page`: one URL by a chosen method, or `"probe": true` to
    try every method and report which works, so the agent can crawl again
    with that one. The skill walks the agent through it, at most three rounds,
    and then has it report exactly what was tried.
  - A private or localhost URL never goes to the remote copies;
    `"allow_remote": false` in the crawler's `config.json` turns them off.
  - Custom tools can set `timeout_seconds` in `TOOL.md` (up to 600) when
    `harness.shell_seconds` is too short, and are told their limit in
    `EVOMESH_TOOL_TIMEOUT`. The crawler tools use 200–210 s.
  - An agent spawned from a template gains, at startup, the tools and
    `config.json` keys the template added since. Nothing it has is removed
    or overwritten.
  - Fixed: Scrapling saves a 403 page with exit 0, so the crawler used to
    report a bot wall as the site's content.
  - An answer built from an archived or reader copy says so first, and such
    a copy is never remembered as a site's way in, so the live site is
    always tried again.
  - The browsers skip images, fonts and media: an ad-heavy idealo.de crawl
    went from 2 min 37 s to 29 s.
  - Saved pages under `crawls/` are capped at the newest 200.
  - Feed discovery reads only real RSS/Atom feeds and only their entries
    (no stylesheets from a 404 page, no `rel="self"` links).
  - A timed-out fetcher takes its whole process tree with it; a headless
    Chrome timeout used to leave four processes running.
- **A refused second start names the process holding the lock.** The lock
  file now carries `pid N, started <time>` after its lock byte, and the
  refusal reads it from there.
- **The loop watchdog's recovery line says what blocked the loop**, so
  "event loop was blocked for 41.3s" stands on its own.
- **`supervisor.log` rotates at 5 MB**, keeping one old copy.
- **Telegram menu and buttons.** On connect the bot fills Telegram's "/" menu
  (`setMyCommands`) with the commands that work with no arguments; a private
  agent bot gets its own short list. Answers carry inline buttons: `/start`,
  `/help` and `/status` get the common checks, `/agents` a "talk to" button
  per agent, `/ideas` an approve/reject pair per idea, `/evolution status` a
  refresh plus promote/discard while a candidate waits on you, and every
  announced idea arrives with Approve/Reject (its buttons clear once decided).
  A press runs the same command through the same router as typing it, so the
  allow-list and the `/exit` block still apply.
- **A web-crawler template.** Give the Crawler a site and what you care about,
  and it answers with the lines that mention it, page by page. Ask for it on a
  schedule ("every morning at 9", "each hour") and it adds a recurring task
  for itself. It delivers to you, to an API endpoint named in its
  `config.json`, or to another agent. Every run is also saved under
  `results/`.
  - `crawl_site` fetches every page and robots.txt through the mesh's own
    fetcher (Scrapling), with a pause between requests and caps on pages and
    time. It refuses when no fetcher is configured.
  - `crawl_schedule` goes through the control port and can schedule tasks
    only for the agent calling it.
  - `send_results` posts only to endpoints a human listed. A URL from a task
    or a page is refused.
  - Custom tools now get `EVOMESH_AGENT_ID` (and `EVOMESH_SCRAPER`) from the
    runtime, never from the model.

### Fixed

- **A timeout left a grandchild running on Windows.** A venv's `python.exe`
  is a launcher, and `taskkill /T` missed the interpreter it starts.
  `run_command` now puts each child in a job object; the failing test had
  paused evolution.
- **A candidate's own error was blamed on the machine.** Any
  `PermissionError` in the output meant "blocked by this machine": no repair
  attempts, straight to a human. One raised in `src/evomesh/` is now the
  candidate's.
- **Template copies drifted from the installed ones.** `tools/news_fetch`
  was a fix ahead of its template, so the next news-watcher spawn would have
  undone it; every template's skills and tools are now checked for drift.
- **Recovering a lost acceptance ran the work again.** When a stale save had
  dropped a child's goal and the delivery was replayed, the recipient built a
  new goal with a new identity. That goal's lookup found no execution, so the
  work started over: a new budget, and a second write where the first had
  already landed. Recovery now rebuilds the accepted goal by its recorded id
  and occurrence, and the existing execution resumes. One that already ended
  replays its result to the parent instead.
- **Every candidate failed validation, labelled as the host's fault.** The
  smoke check still expected four system agents after the Idea Scout made five.
  Its failure left the database open, the cleanup then raised
  `PermissionError`, and validation reported "this machine blocked the run"
  instead of a failed check. The count comes from `SYSTEM_AGENTS` now, the
  environment always stops, a cleanup error can no longer hide the cause, and
  the suite runs the smoke check.
- **A restart could hang for as long as anything in shutdown did.** Found
  live: a `/restart` sat for fourteen minutes, with every agent still working
  and nothing logged after "Restarting". Each shutdown step is now logged and
  bounded. Children still running are killed, so an interrupted validation
  run no longer holds the exit for up to five minutes. A watchdog exits with
  the launcher's code if shutdown still has not finished after two minutes.
- **A cycle could run delegated work that was never accepted.** The recipient
  added the goal to its live mind before the acceptance transaction decided.
  A cycle scheduled in between could start on it: a replayed duplicate, or
  work whose acceptance then failed. Taking the goal away afterwards did not
  undo what it had started. The goal is now built on a scratch copy and joins
  the live mind only once committed, with admission holding the agent's lock.
  A cancelled admission installs exactly what the transaction committed. An
  acceptance whose goal was lost before the child ran is recovered, once.

## [0.4.0-alpha.1] - 2026-09-26

The closed architecture. Work the mesh already knows how to do runs as a typed
procedure. That is a validated graph with a durable journal, and it calls the
model only for the one step that needs judgment. Nothing becomes work for the
Evolver without evidence, and nothing enters its backlog without a human.

Accepted against the closure plan's eight core gates, 60 acceptance tests and 12
benchmarks. Two independent review passes followed, and every finding was first
reproduced as a failing regression test and then fixed. The core is now frozen.

### Added

- **Typed procedures.** A small validated graph with seven step kinds: tool,
  cognitive, branch, validate, delegate, await and complete. Values are bound,
  never templated. Predicates are three-valued: an unknown answer fails rather
  than guessing.
  - A definition is validated before it can run.
  - A revision is immutable and approved by digest by a human, never by a model.
  - Each cycle, an admitted procedure comes before recipes, learned plans and
    model planning.
  - A goal is done when its own success conditions hold against the
    execution's evidence, not when the graph runs out of steps.
  - Every effect is journaled under a logical key. After a crash, a write that
    happened is reconciled from its receipt instead of repeated.
  - An effect nobody can prove waits for an operator.
  - Delegation and waits are durable.
  - Learning is conservative: three verified occurrences plus an operator's
    binding map make a candidate, which is replayed on held-out input and
    promoted by hand.

  Measured: the shipped snapshot workflow takes 0 model calls. The report
  comparison takes exactly 1, and 18 of 18 runs on a local ornith-1.5:35b
  completed on the first call.
- **`/typed`** lists, shows, validates, approves (by digest), degrades and
  retires revisions. It also explains a goal's selection; lists, pauses,
  resumes and cancels executions; reconciles an unknown effect; and holds the
  emergency switch. Two templates select typed goals: `json-archivist` and
  `report-analyst`.
- **The Idea Scout: ideas wait for a human before they become work.** A new
  system agent is the only one that adds to `docs/evolution/improvements.md`.
  - It looks for ideas in the code, one read-only job per idea, until
    `ideas.max_pending` wait for review. Its jobs get only read, grep and ls.
  - It also rewrites the rough ideas you send it (`/idea <text>`, or a message)
    and the ones other agents send it (`PROPOSAL:` lines, the Evolver's scout)
    into the backlog's shape.
  - It keeps them in `workspace/ideas.md` and announces each one, in the shared
    Telegram chat and in its own bot's chat if it has one.
  - `/idea approve <n>`, a reply "да", or a 👍 on the Telegram message moves
    that idea alone into the backlog and commits it. `/idea now <text>` skips
    the review for your own idea.
- **Improvements are verified by real observations only.** Each observation
  has an id, an observer, what it covers and whether it was healthy. The same
  reading counts once.
  - Review and validation are bound to the candidate revision they judged, and
    a cancelled required task is not success.
  - A candidate that touches the rules that admit, verify or promote work, or
    the tests that judge it, fails validation: the protected surface.
  - Work is started, inspected and cancelled through a `WorkExecutor` seam
    whose handle survives a restart.
- **Cooperation, hardened.**
  - Events are filtered per agent.
  - A work item carries its requester, deadline, causation chain and
    delegation depth.
  - Contract Net ranks by task-specific history.
  - Assistance refuses causation loops.
  - The blackboard keeps conflicting fact versions with provenance.
  - A harness job can hand a task over with `delegate_work`.
- **Real token counts** from Ollama, OpenAI-compatible servers and Anthropic,
  in `/status` and the call records; a server that reports none stays unknown.
  An improvement with several steps becomes a DAG of work items. A cognitive
  runtime benchmark drives the real runtime through eight scenarios, including
  a live-model mode.

### Changed

- **An empty backlog idles the Evolver**: no scout, no dead-module busywork,
  no model call. `evolution.scout_when_idle: true` brings exploring back,
  except while the Idea Scout runs.
- **A human backlog item, and a fixed runtime fault, wait in `VERIFYING`**
  until `/improvements verify <id> <reason>`. No observer can show that
  either one really works now.

- **The Idea Scout: ideas wait for a human before they become work.** A new
  system agent is the only one that adds to `docs/evolution/improvements.md`.
  It looks for ideas in the code, one read-only job per idea, until
  `ideas.max_pending` wait for review. It also rewrites the rough ideas you send
  it (`/idea <text>`, or a message) and the ones other agents send it
  (`PROPOSAL:` lines, the Evolver's scout) into the backlog's shape. It keeps
  them in `workspace/ideas.md` and announces each one. `/idea approve <n>`, a
  reply "да", or a 👍 on the Telegram message moves that idea alone into the
  backlog and commits it. `/idea now <text>` skips the review for your own idea.

### Fixed

Corrections from the review of the architecture closure at `9739188`.

- **A delegated child ignored its WorkItem's allocation.** The child's goal
  carried only the work's inputs, so the child started with its own
  procedure's budget and a fresh deadline: an allocation of zero model calls
  still reached the model, and a short deadline was reset. The child is now
  admitted from the committed WorkItem. Its model calls, deadline (never later
  than the parent's) and attempt count are the ones the parent allocated, and
  a replacement execution inherits both the spend and the deadline.
- **A replayed `DELEGATE` after the child finished ran the work again.** The
  duplicate check only saw open goals. Recipients now keep a durable ledger of
  accepted WorkItems.
- **Schema-valid child output satisfied a success contract that asked for
  evidence.** An output contract can now list `required_evidence`, validators
  the child itself must have passed (`CHILD_CONTRACT_UNSATISFIED` otherwise).
- **A delegated relative path could name two different files.** The requester
  and the recipient each checked `doc.json` under their own root. Resources
  are now resolved once, in the requester's scope, to one absolute file the
  recipient must also be able to reach. Nested and declared resource fields
  are checked too. The child may touch only the files the task names, and
  the requester's authority is rechecked before each effect.
- **Reconciling an in-flight operation erased a cancellation.** An operator's
  cancel during a write was turned back into `RUNNING` when the write was
  reconciled, and the next step ran. Cancellation is now a durable intent: the
  receipt is kept, and nothing after the cancelled step runs.
- **Bounded delegated work could escape to legacy reasoning.** With a
  positive model allocation, a child with no matching typed procedure (or
  with typed execution switched off) fell through to legacy planning and
  model-backed steps, where none of the WorkItem's limits applied. Such work
  now fails `unsupported_execution`. Unbounded legacy delegation is
  unchanged.
- **A crash while accepting work could lose it for good.** The duplicate
  ledger entry was committed before the goal, so a replay after a failure in
  between was refused as a duplicate. Both are now written in one
  transaction.
- **Runtime faults were verified by unrelated activity.** The runtime log
  counted a reading whenever the mesh had run. It now counts only a fault it
  can still see. A fixed runtime fault stays `VERIFYING` until a
  target-specific probe or `/improvements verify` confirms it.
- **A dirty checkout failed unrelated validations.** A candidate that was not
  its own repository had its protected-surface check read the enclosing
  checkout's uncommitted files. Git walks up the directory tree, and rule 11
  warns about exactly this.
- **A stalled goal was never runnable again.** A stall now pauses the goal,
  and a one-shot goal fails after three stalls.
- **Memory compaction sent the whole overflow to the model.** It sent 200 KB
  in one prompt and compacted again every cycle. Compaction is now bounded by
  the memory and prompt budgets.
- **Finishing a goal never unblocked its dependants.** `GOAL_UNBLOCKED` was
  never sent, and later only the first dependant was announced.
- **Stopping the mesh mid-pipeline wedged it.** If a generation was decided
  outside the pipeline, every cycle then failed. Such a stage now returns to
  plan.
- **Reconciled work after a restart was never saved.** Delegated work closed
  at boot stayed ACTIVE in the stored blackboard.

## [0.3.0-alpha.1] - 2026-09-25

The cognitive runtime. Deterministic reasoning, commitments, reusable
procedures and cooperation now handle what the mesh already knows, and a small
local model is called for what it does not. Self-improvement starts from
evidence and ends with a measurement, not a green test run.

### Added

- **Structured goals.** Dependencies (a goal waits, blocked, until they are
  done), explicit success and failure predicates, a transparent utility score in
  which priority stays dominant, retry budgets with backoff, and `stale_goals` in
  `/status`. A mind keeps its newest 30 finished goals.
- **A rule engine in every cycle.** Bounded forward chaining after belief
  revision, fed by the mesh events addressed to the agent and a `belief_changed`
  event per revised belief. Rules assert beliefs, propose goals, emit events and
  request actions (`announce`, `wake`). Per agent: a template's `rules:` or
  `/rules <agent> [add '<json>'|remove|clear]`. The Guardian's degradation
  desire is now a rule.
- **Learned procedures.** Every finished model-made plan is an execution trace
  in the agent's persisted mind; three identical clean successes make a
  procedure, and the next time the goal comes up the planning call is not made.
  `/procedures <agent> [approve <pattern>|forget <name>]`.
- **Selective inference.** Every model call carries its cognitive service and
  reason, sizes and outcome; `/status` shows the totals and how many goals
  finished without a model call.
- **Cooperation.** Capabilities on every agent (templates: `capabilities:`, or
  derived from their tools); structured work items and ACL performatives read
  without a model; Contract Net routing; an accepted delegation becomes a goal
  ahead of standing work and comes back as `result`/`failure`. A stalled agent's
  diagnosis is delegated to the Guardian, which answers from runtime state.
- **A shared blackboard.** Revised beliefs become facts with their source, files
  a harness job writes become artifacts, open work items are listed; bounded,
  persisted, and part of every agent's world view.
- **The improvement backlog steers evolution.** Evidence (logged tracebacks, a
  red suite, `improvements.md` items, recurring runtime failures, `PROPOSAL:`
  lines a job reports instead of widening its change) becomes ranked
  improvements; each generation is a budgeted work item; review and validation
  are recorded separately; an exhausted budget is `needs_human`, announced once;
  a landed improvement is `verifying` until its evidence stays gone, then
  `verified` or `ineffective`. `/improvements [release|depend|epic]`.
- **Control Center:** Improvements, and per agent Goals / Procedures / Rules.
- Since 0.2.0-alpha.6 (3–24 September): OpenAI, Claude and OpenRouter
  providers; `document_read`/`document_write`; agents writing their own skills
  behind a content scanner and optional review; file attachments in chat,
  Control Center and Telegram; `ask_agent`; a Chrome extension for the human's
  signed-in tabs; the Coder and MT5 Coder templates and per-agent projects;
  NewsAnalyzer; a priority harness lane for human questions; MCP client tools;
  `api_key_ref` secrets; a baseline suite run before every objective; backlog
  items as anchored work orders a small-context model can finish.

### Fixed

- A stall was re-signalled every cycle past its threshold, and each signal
  delegated a new work item -- a new persisted goal on the helper per cycle.
- Delegated goals starved forever behind an always-runnable standing goal.
- A `/goal drop` during a minute-long model call was undone when the cycle
  finished.
- A model endpoint's HTTP error could become an improvement for the evolver.
- Control Center crashed when a replaced runtime's exit arrived late, leaving
  the mesh with nobody to restart it.

## [0.2.0-alpha.6] - 2026-09-02

### Fixed

- **The claim this project has been making since the pipeline was written is now
  true.** "One stage per cycle means a tick never becomes a ten-minute
  validation run" -- except that the validate stage awaited the suite inline. An
  agent's mailbox loop and its cycle loop share one lock, so for the whole of a
  multi-minute run the Evolver answered no `/chat`, reported no `CURRENT WORK`,
  and looked exactly like an agent that had hung.
  - Validation now runs off the cycle in its own lane. The stage starts it,
    holds, and consumes the verdict on a later tick -- the same shape the propose
    stage already had since it moved onto the harness.
  - A separate lane from the harness worker on purpose: a tool loop is the GPU
    and a validation run is CPU and disk, so making one wait for the other would
    be a queue whose only effect is to slow the machine down.
  - `evolution.validate_seconds` (1800) bounds a run. Past it the suite is
    stopped and reported as **blocked, not failed** -- the candidate never got a
    verdict, and a suite this machine could not finish is not its fault.
  - Stopping the mesh cancels the run and resumes nothing: a candidate is a copy
    on disk, and re-running the suite costs time and nothing else.
  - The agent's phase stays `acting` and the enum does not grow again. Validating
    is the agent doing its own work, and `/evolution status` already names the
    stage; a third phase member would be a second place for the same fact to be
    wrong.

### Added

- **The linter's own fixer no longer spends the repair budget.** The budget
  exists to bound how often a *model* may rewrite a candidate; ruff's `--fix`
  costs nothing and cannot make the candidate worse, and a fix that changes
  nothing is already caught by the stall check rather than by a counter.
  Found the first time the whole loop ran: the model diagnosed the real failure
  and fixed it, ruff then objected to the import order it had produced, and the
  candidate went to a human over a finding the linter would have fixed for free.
  `max_repairs: 0` still means off, because a human who turned self-repair off
  asked for one shot and a verdict, not for a cheaper kind of repair.
- **Every candidate was failing validation on our own import.** A test helper
  was imported as `from tests.test_cycles import ...`, which resolves in the
  checkout and nowhere else: inside a candidate pytest's rootdir is the
  candidate and `tests` was not a package. Validation *is* this suite, so the
  loop was failing candidates for a line we wrote. Shared doubles now live in
  `tests/fakes.py`.
- A writing job that is past halfway and has changed nothing is told so, once.
  Found by this release's acceptance run: a 27B model spent all twenty steps and
  thirty-two tool calls reading -- re-reading the same two files at different
  offsets, which the repeat guard cannot see because every call is different --
  and the job ended having done nothing. A model cannot budget what it cannot
  see. Said once, because twice is noise.

## [0.2.0-alpha.5] - 2026-09-02

### Added

- The harness stopped being only the Evolver's. Any agent can be granted it,
  the way filesystem access is granted:
  `/harness grant "Notes Summarizer" D:/notes`, and `/harness revoke` to take it
  back. The grant records the root on the agent and issues the matching
  filesystem grant, so "what may this agent do" still has one answer in one
  place.
  - A granted agent takes a plan step **with tools instead of with a prompt**
    when the step starts with a looking verb -- investigate, find, search,
    check, inspect, review, diagnose. Decided by a prefix rather than by asking
    the model, because that would be one extra inference per cycle to answer
    what a list answers for free, and on a 4B model the answer would be noise.
  - The step is not consumed while the job runs, so the agent keeps one
    commitment instead of completing and re-adopting a plan every tick, and its
    phase reads `awaiting-harness`. The job number is remembered **on the step**:
    when it finishes, the step that asked for it consumes the answer, and a
    finished job is never mistaken for "no job yet".
  - The finding is written into the agent's memory as the step's own outcome. An
    agent that investigated something and did not remember it has investigated
    nothing.
  - An agent with no grant behaves exactly as before, prompt for prompt.

## [0.2.0-alpha.4] - 2026-09-02

### Added

- A `shell` tool, sixth of six and off unless a human says what may run. It
  answers the questions no file can: does this still import, does this parse,
  did that command work.
  - `harness.shell_allow` is an **allow-list of program names, empty by
    default** -- with nothing in it the tool is not even offered to the model,
    because an unusable tool in the schema is a tool a model will try. A
    deny-list was rejected: it is a promise that every dangerous command has
    been thought of, and it is wrong the first time a tool is installed.
  - **No shell interpreter.** The command is split with `shlex` and run
    directly, so `|`, `&&`, `>` and `$(...)` are arguments rather than
    operators. `curl x | python` is refused for `curl`, which is the point:
    every allow-list that has been defeated was defeated through a pipe.
  - The program name is matched **after** parsing, never against the raw string.
  - Everything runs in the job root -- there is no `cwd` argument -- and
    `harness.shell_seconds` (60) bounds one command, because a tool that can
    hang is a worker that never comes back and a queue that never drains. A
    timeout is a refusal the model can work around, not a crash.
  - Parsing uses POSIX rules on every platform. In Windows mode `shlex` keeps
    the quotes, so `python -c "print(1)"` reaches python as a string literal:
    it runs, prints nothing and exits 0 -- a command that looks like it worked
    and did nothing. The cost is that unquoted Windows paths lose their
    backslashes, and the tool's own description says to quote them.
  - This is not a sandbox and does not claim to be. The README has always said
    the filesystem policy is an application-level control; a shell tool does not
    weaken that sentence, it makes it matter more.

## [0.2.0-alpha.3] - 2026-09-02

### Added

- The transcript has a budget. The tools already capped their own output; the
  *pile* of it grew without asking, and a model server drops the oldest end of a
  prompt -- which is where the objective lives -- without saying so.
  - `harness.transcript_chars` (12000) bounds what the model is sent in one
    turn. Over it, the **oldest tool results** are replaced by a marker naming
    the tool and how much was dropped, so the model can tell "I have not read
    that" from "I read it and it said nothing".
  - The task and every assistant turn always survive. A turn is the model's own
    reasoning and it is small; a tool result is a file, and the model can read it
    again. Summarising dropped results with a second model call was considered
    and rejected: it spends inference compressing something the tools reproduce
    exactly.
- The same tool call three times in a row ends the job as `capped`. The second
  identical call is answered from the first result rather than run again -- it
  would produce the same bytes and cost a step -- and the third stops the job,
  because it is not going wrong, it has stopped making progress. `gemma:2b`
  issued one identical `grep` three times in the first release's acceptance run,
  and all three were executed.
- A job reports what it cost: `tool_chars` (everything the tools produced) and
  `prompt_chars` (the largest transcript the model was actually sent). The second
  is what says whether a job would survive on a smaller model.

## [0.2.0-alpha.2] - 2026-09-02

### Fixed

- **Roughly one candidate in three was failing validation for a reason it had
  not caused, and the Evolver was spending its repair budget on it.** Every
  subprocess in the project went through `asyncio.create_subprocess_exec`, whose
  transport the proactor loop finalises during a later garbage collection --
  after the loop that owned it has closed. The `ValueError: I/O operation on
  closed pipe` that follows is attributed by pytest to whichever test happens to
  be running, and candidate validation *is* the test suite.
  - Commands now run through `evomesh.processes.run_command`, a blocking
    `subprocess.run` on a worker thread. There is no transport to finalise, and
    these commands -- git plumbing, `uv run pytest` -- are blocking work anyway.
  - Measured: before, one full run in three failed on a different test each
    time; after, four consecutive runs green and the warning count down from
    five to one.
- **A missing toolchain is reported as blocked, not as a verdict.** `uv` not
  being installed said "the candidate failed", so the pipeline sent it to repair
  and asked a model to fix somebody's PATH. A command that knows it could not run
  now says so with a flag, which `environment_blocker()` reads before it falls
  back to matching strings in output.
- Two more host failures are recognised: `os error 32` and "being used by another
  process" -- Windows refusing to replace a file in the candidate's venv because
  something else held it open. Found by the test written for the case above.
- `/harness status` shows a job's own label. The repair job's objective has no
  `OBJECTIVE:` line, so the status line printed the first line of the project map
  instead of what the job was for.

## [0.2.0-alpha.1] - 2026-09-02

### Changed

- **The Evolver no longer writes whole files.** A generation is now a harness job
  in the candidate workspace: the model reads, greps and edits its way to the
  change instead of returning one complete file as a JSON string.
  - The single-file contract is **deleted**, not deprecated -- `FileMutation`,
    `parse_mutation`, `propose_mutation`, `propose_repair` and `apply_mutation`
    are gone. Two mutation paths would leave one that nobody exercises.
  - A generation can now change more than one file. The first real one did: a 27B
    local model wired the dead `humanize` module into `harness_tools`, in two
    edits, and explained which call site it chose and why.
  - **What the generation changed is read from the session, not from the model's
    word.** Each recorded change carries the unified diff, and
    `docs/evolution/<n>.md` prints it, so "why did it do that" is answerable from
    the commit rather than from a JSONL on one machine.
  - A job that finishes without changing a file is reported and stops there. The
    old path would have validated an untouched candidate, which passes -- and a
    generation that passes while changing nothing is the worst kind of progress.
  - Repair works the same way, with the failing command and its real output as
    the objective, so the model can read the file that failed before rewriting
    it. Ruff's own fixer still runs first, because it costs nothing.
  - The propose stage now spans several cycles (submit, observe, record) and is
    still one stage per cycle: the run happens in the worker.

### Fixed

- The environment now grants an agent the job root it hands it. A candidate is a
  directory the mesh creates for that agent, the harness runs under that agent's
  grants, and without the grant every tool was denied -- which is how the first
  real generation spent four steps discovering it could not read anything.
- `read` marks its line numbers with `|` and says in its own description that
  they are not part of the file. A 27B model copied the number and the apparent
  indentation into an edit anchor and lost two attempts to a target that was
  never there.
- `/harness status` shows a job's objective as one line. Since the Evolver asks
  through the harness, an objective carries the whole project map, and the status
  line printed all of it.

## [0.1.0-alpha.4] - 2026-09-02

### Added

- The harness became work an agent *asks for* rather than work it stops to do. A
  job queue and a worker task run the tool loop off the cycle, so an agent that
  wants minutes of file-reading keeps ticking, keeps answering `/chat`, and keeps
  appearing in `/agents` while its job runs.
  - This is what keeps "one cycle advances one stage" true. A harness run is
    minutes and a cycle has to stay a tick; the run happens in the worker and the
    agent's cycle only checks its handle.
  - **The result comes back as an ordinary inbound message**, not a callback, so
    it lands in the mailbox with the audit record every message gets and wakes the
    loop the agent already has. No behavior has to know a worker exists.
  - `harness.workers` defaults to **1**. Two tool loops on one card do not go
    twice as fast; they queue inside the GPU where nothing can see them, instead
    of in a queue where `/harness status` can.
  - A second submit from an agent that already has an open job returns the first
    handle. A behavior submitting once per cycle would otherwise fill the queue
    with copies of one objective, all editing the same files.
  - A new agent phase, `awaiting-harness`, derived from the queue and never
    stored. It is deliberately not `waiting-human`: those read the same on a
    roster and mean opposite things.
  - `harness.max_queue` (8) bounds the wait list, and `/harness status` shows the
    workers, the open jobs and what the last ones did.
  - **The queue is not durable.** Stopping the mesh cancels what is in it and
    tells the submitter so, because the only thing worse than a cancelled job is a
    plan step that no event will ever finish. A job that raises is cancelled with
    the reason and the worker carries on.

## [0.1.0-alpha.3] - 2026-09-02

### Added

- The harness can change files. Two tools, both confined to the job root and both
  behind `harness.allow_write` (default **false**), which is deliberately separate
  from `harness.enabled`: turning the harness on to ask it questions should never
  quietly grant it the ability to edit your checkout.
  - **`edit` replaces an exact piece of text and refuses when that text is not
    unique.** The refusal is the reason the tool exists. A replacement that
    silently takes the first of three matches produces a change that passes ruff,
    pyright and pytest and does the wrong thing — worse than the whole-file
    rewrite it replaces, because that one fails loudly.
  - The refusal carries the match count **and the lines around each match**, so
    the model can widen its anchor without reading the file again. A stale anchor
    that matches nothing is refused too, and says the file may have changed.
  - `write` writes a whole file and refuses to replace an existing one unless
    `overwrite` is passed. Creating and replacing are different intentions, not
    the same call with different luck.
  - Every change is written into the session as a unified diff **before** the file
    is touched, so a process killed mid-write leaves a record of what it was about
    to do rather than a changed file and no explanation.
  - The result counts reads against changes. A job that changed three files having
    read none is the invented-module failure in a new hat, and the number is what a
    later phase will weigh before validating a generation.
  - `/harness do "<objective>" [path]` in the console, printing each diff as it
    lands. `/harness ask` is unchanged and is not even given the write tools.
- A tool call the model writes as prose is no longer mistaken for its final
  answer. On the native front end an answer with no tool calls normally ends the
  job; a model that has tools and still describes one in text is now reminded
  once, because a job that ends holding the answer to its own problem is the worst
  way to end. Observed on llama3.1:8B.

## [0.1.0-alpha.2] - 2026-09-02

### Added

- A model can now look at the project before it answers. `ModelProvider` gained a
  second way to be asked something — `chat(messages, tools)` alongside
  `generate(prompt)` — and `harness.py` runs the loop over it: send the transcript
  and the tool schemas, run what the model asked for, append the results, ask
  again, until it answers without calling a tool.
  - Three tools, all read-only: `read` (line numbers, offset and limit), `grep`
    and `ls`. Every one resolves its path against the job root, proves the result
    is inside it, and then asks the same `FilesystemPolicy` a skill asks. The
    check lives in the tool, so a fourth tool cannot arrive unguarded.
  - **Models with no tool calling drive the same tools through a one-line JSON
    protocol in plain text.** Most models that fit on a small card have none, so a
    harness that required it would not run on the hardware this project targets.
  - Tool output is truncated by the tool, which says how many lines it withheld
    and which offset asks for them. The alternative is the model server dropping
    the oldest end of the prompt — the objective — with nothing said.
  - A job that runs out of steps or wall clock ends as `capped`, not `failed`. It
    did not go wrong, it ran out of room, and a caller that treats those the same
    throws away work for the budget's fault.
  - Every job writes one JSONL file under `.runtime/harness/`, flushed as it runs,
    so a job that hangs or is killed still leaves the whole story up to that point.
  - `/harness ask "<question>"` in the console, off unless `harness.enabled`.
  - `grep` skips `.git`, `.venv` and their kind by comparing only the path parts
    **below the job root**. Matching the absolute path would have meant a checkout
    living under a directory called `bin` or `dist` had every file skipped and was
    told "no match" for code plainly there — which is how the test found it.
  - This is the seam the Evolver's single-file mutation contract is waiting for; it
    is deliberately not wired into the pipeline yet.

- The Evolver is shown the codebase before it is asked to change it. A new
  `evomesh.codebase` module surveys the package, resolves the import graph, and puts
  a map in the mutation prompt: which modules are load-bearing, and which are dead.
  - Until now the prompt carried the agent's memory and nothing about the project, so
    the model invented plausible new modules. Nothing imported them, so none of their
    code ever ran; ten accumulated, 431 lines of them.
  - The instruction now names a new file as the wrong answer and points at two real
    options: improve a module that runs, or edit one so it uses a dead module.
  - The repair prompt gets the map too, because "this module is unreachable" cannot be
    fixed by looking at the unreachable file.
- Unreachable modules fail validation. `tests/test_reachability.py` walks the import
  graph and fails on anything nothing imports and nothing runs, so such a candidate
  enters the repair stage instead of landing.
  - A ratchet, not a cleanup order: the modules that were already dead are listed in
    `docs/evolution/known-dead-modules.txt` and tolerated, anything new is not. Wiring
    one up simply makes its line there stale, which is what lets a one-file mutation
    fix it.
- Every generation writes `docs/evolution/<number>.md` into its own commit, with an
  index beside it: the objective, each file it touched and the reason the model gave,
  each self-repair, and the validation commands with their exit codes and output.
  Reasoning that lives only in a local database is reasoning nobody can review.

- A landed generation is now published. It is committed under the mesh's own identity
  (`Mesh Evo Agent` by default, configurable as `git.author_name`/`author_email`) and
  pushed to the remote, so the agent's work is distinguishable from a human's in the
  history and does not stop at the local disk.
  - The identity is passed to git per invocation: the mesh never edits your checkout's
    configuration, and it signs correctly on a machine with no `user.name` at all.
  - The push is the last step, never a gate. A missing remote, a detached HEAD, or
    credentials git cannot supply leave the generation landed and report the reason
    under `published:` in `/evolution status`.
  - `git.auto_push: false` keeps generations local.
- `evolution.auto_restart` (on by default) restarts the mesh into the generation it just
  landed. Until this, promotion put new code in the tree and the process went on running
  the old code until a human noticed the flag.
  - The process exits with code **86**, which means *start me again*; both the Control
    Center and `start-evomesh-console.bat` bring it back up, and the console launcher
    re-syncs dependencies first.
  - The durable `restart_required` flag is still written before the exit, so the rollback
    path survives a process that does not come back.
  - `evolution.restart_delay_seconds` (default 5) lets the cycle that promoted the
    generation finish writing its summary to every channel first.
  - `/restart` asks for the same thing by hand.
- A Telegram bot as a second console. Messages route through the same command router the
  Control Center uses, so `/status`, `/agents`, `/evolution status`, `/chat <agent>` and
  plain conversation behave identically from a phone.
  - Configured from the Control Center's Settings tab: paste the BotFather token, enable
    it, save. Saving while the mesh runs offers the restart that picks it up.
  - An empty `allowed_chat_ids` with `adopt_first_chat` on lets the first `/start` claim
    the bot -- the only way to learn a chat id without sending a human hunting for it.
    Every later stranger is turned away by id.
  - The update offset is persisted, so the command that triggered an automatic restart is
    not replayed by the process that comes back up.
  - `announcements: true` reports promotions and restarts unprompted.
  - `/exit` is refused from Telegram: the control port is localhost-only, so a shutdown
    from a phone would leave nothing running that could be asked to start again.

- Telegram is managed from the Control Center rather than only configured there.
  - **Test token** asks Telegram itself with the token in the box, needing neither a
    save nor a running mesh, so a bad token is caught before a restart is spent on it.
  - **Live status**, **Allow chat id** and **Revoke chat id** drive the new
    `/telegram status|test|allow|revoke` console commands against the running mesh.
  - A chat that claimed the bot at runtime is stored in the database, not the config
    file, so the settings tab could never show it. `/telegram status` lists every
    allowed chat, adopted ones included, and says whether the poller is connected.

### Fixed

- The Control Center checks whether the mesh is alive continuously instead of once at
  startup. It probed a single time on open, and any mesh that appeared later -- one
  started from the launcher script, one that restarted itself -- was reported as STOPPED
  indefinitely while plainly running. The status now carries the time it was last
  verified.
- Saving settings from the Control Center no longer resets the settings it does not show.
  It built a fresh configuration object from the visible fields, so one save silently
  reverted the evolution objective, `auto_promote`, `max_repairs`, the prompt budgets,
  the runtime cadence and every provider timeout to their defaults. The editor now
  writes over the file that is there.

- SQLite runs in WAL with a 30s busy timeout. Every agent loop writes through its own
  connection, so the default rollback journal had writers taking exclusive locks on each
  other and a contended write surfaced as `database is locked` after five seconds --
  which reached a human as a failed test rather than a busy disk.
- Validation gives pytest its own `--basetemp` inside the candidate. On a host where
  the shared temp root is not writable by the running user, every `tmp_path` test
  errored at fixture setup, so no candidate could pass validation and each one was
  reported as failed for something it did not do.
- A validation failure that names a host problem -- a permission error, a full disk,
  an unreachable network -- no longer enters the repair stage or condemns the
  candidate. It is reported as not validated, and the candidate keeps its status.

### Added

- Promotion now lands the generation. The candidate's commit is cherry-picked onto the
  checkout the mesh runs from, so a promoted generation is code in the tree rather than
  a number in a metadata file.
  - Never applied over uncommitted changes in the checkout, and a pick that conflicts is
    aborted rather than left half-applied. Under a promotion policy either refusal parks
    the candidate for a human instead of discarding it.
  - `/evolution rollback` resets the tree to the commit the last promotion replaced.
  - `/evolution status` reports `RESTART REQUIRED` while the tree is ahead of the running
    process; starting the mesh clears it. The restart is deliberately manual -- a
    rollback path cannot live inside the process it may have to rescue.
  - Candidate scratch (`MUTATION_OBJECTIVE.md`, validation records) is ignored, so it
    never rides along into a promoted commit.
- `evolution.auto_promote` closes the loop. A candidate that validated is promoted, one
  that failed is discarded, and the next pass starts without asking anyone.
  - The policy acts only on a verdict validation produced. With validation off, or when
    the host blocked the run, the candidate still waits for a human.
  - Promotion moves supervisor metadata; it does not yet swap the code the running mesh
    executes.
- The evolution pipeline repairs its own candidates. A failed validation now enters a
  `repair` stage instead of going straight to a verdict, and re-validates afterwards.
  - Ruff's own `--fix` runs first and costs no model call, so a generation is no longer
    lost to an autofixable lint rule; only what survives it is sent to the model.
  - A model repair is prompted with the failing command, its real output, and the file
    the last change wrote, and must return one whole corrected file.
  - Repairing stops on evidence, not just on a budget: an identical failure means the
    repair changed nothing, and the candidate goes to the human as it stands.
  - `evolution.max_repairs` (default 2) bounds the attempts; `0` restores the previous
    single-shot behaviour.
  - A model that cannot author a usable repair reports the failure rather than resetting
    the pipeline, which previously stranded the candidate and opened another.
  - `/evolution status` reports the repair count, and the verdict reads
    `validation passed after 1 repair attempt`.
- Real BDI cognition. Agents run the Rao and Georgeff practical-reasoning loop:
  perceive, revise beliefs, generate options, commit to an intention with a plan, and
  execute one step of it per cycle.
  - Beliefs are keyed and revisable, so a percept replaces the belief it contradicts
    instead of stacking a near-duplicate beside it.
  - Behaviors can generate desires from what they now believe. Guardian wants to
    investigate when it perceives an agent stopped, and discharges that goal when the
    mesh recovers.
  - Intentions are commitments: a plan is adopted once and executed across cycles.
    Reconsideration is triggered only by the plan running out, the goal closing, a
    higher-priority goal appearing, or a revision of a belief the plan declared it
    depends on -- and never costs a model call.
  - An intention can be held rather than consumed while it waits on an external
    decision, so a parked agent keeps one commitment instead of one per cycle.
  - Means-ends reasoning is a plan library first, the model only as a fallback.
    Guardian, Evaluator and the Evolver now reason with no model reachable at all, and
    a generic agent makes one planning call per goal rather than one per cycle.
  - The Evolver's mutation pipeline is now a plan, visible as a checklist in
    `/intentions`, and `/evolution promote|discard` makes it reconsider on its own.
- Console commands `/beliefs` and `/intentions`.
- Beliefs and the committed plan are carried in every prompt, within their own budget
  (`runtime.beliefs_chars`), and written to `context.md`.
- Goal-driven execution cycle for every agent. Each agent now runs a mailbox loop and a
  cycle loop that advances its highest-priority open goal through perceive, deliberate,
  act, and reflect, on a configurable interval with a staggered first tick.
- File-backed agent memory: `workspace/agents/<agent>/memory.md` for durable facts and
  `context.md` for working context, plus a shared `workspace/context.md` world snapshot.
  Memory is compacted into a summary once it outgrows its budget.
- Character budgets for every prompt (`runtime.prompt_chars`, `memory_chars`,
  `context_chars`, `inbox_chars`), sized for small local models.
- Replaceable per-agent behaviors, with dedicated ones for Guardian, Evaluator, Evolver,
  and Architect.
- First-class goals with priority, status, attempts, progress notes, and a recurring flag.
- Observed agent phase (`offline`, `starting`, `idle`, `thinking`, `acting`,
  `waiting-human`, `error`) reported separately from the persisted desired status.
- Console commands `/cycle`, `/goals`, `/goal add|done|drop`, `/memory`, `/context`, and
  `/evolution start|promote|discard|rollback`.
- Settings sections `runtime:` and `evolution:`, and a `workspace_path`.
- Localhost control channel so the Windows Control Center can attach to an already running mesh.
- Persistent Control Center and mesh logs under `.runtime/logs`.
- Dynamic Ollama model dropdowns in both Agents and Settings, populated directly from the configured Ollama instance.
- Per-system-agent provider/model settings for Architect, Guardian, Evaluator, and Evolver.

### Changed

- Agent Architect no longer runs a six-question interview. It derives a complete draft from
  one sentence, uses at most one model call to improve the wording, and is refined by
  instruction rather than by answering questions.
- The Environment Evolver is a staged pipeline that opens a candidate generation on its
  first cycle and advances one stage per tick, parking at `await-human` until the candidate
  is promoted or discarded.
- System agents boot with a standing goal instead of an empty mind.

### Fixed

- Discarding a candidate generation left its directory behind while removing its
  metadata, so the next candidate collided with the leftovers and failed to open.
- The Environment Evolver never did anything: `EnvironmentEvolver` was never constructed by
  the runtime, so the agent was a chat echo with no pipeline behind it.
- Agent status was meaningless. Agents were persisted as `active` whether or not a loop was
  running, Architect was reported `active` while explicitly excluded from all loops, and a
  stale status from a previous run survived a restart. Status and phase are now separate,
  and an agent that cannot start reports `offline` with the reason.
- Agents lost their memory partway through a goal, because prompts carried no memory and
  were truncated by the model server from the oldest end.
- A goal could be closed by a small model rubber-stamping `DONE: yes` on its first look at
  it, leaving the agent idle forever.
- Guardian reported running agents as offline: its view of the mesh was snapshotted when it
  started rather than resolved per cycle, and it printed raw agent ids.
- A candidate generation that was never validated was recorded as failed.
- Candidate generations contained the live SQLite database and every agent's memory,
  because the workspace copy only skipped directories named `data` and `workspace`. It
  now excludes the configured state paths explicitly, which also removes a race between
  the copy and the running mesh.
- Every agent came back `stopped` after a restart: shutting the mesh down persisted the
  same status a human `/agent stop` does. A shutdown now leaves desired status untouched,
  and changing an agent's model no longer disables it.
- Agent Architect accepted whatever a small model returned, so a draft could be degraded
  to `name: D:/notes`, `name: agent`, or a purpose of `read`. Model output must now be a
  plausible improvement or the derived value stands.
- Reasoning-model `<think>` blocks leaked into stored memory and subsequent prompts.
- Saving settings from the Control Center silently dropped `workspace_path`, `runtime:`,
  and `evolution:` from `evomesh.yaml`.
- Robust Windows `uv.exe` discovery and actionable startup diagnostics.
- Explicit button foreground/background colors for readable labels across Windows themes.
- Settings model dropdown no longer closes while Ollama models are refreshed.

## [0.1.0-alpha.1] - 2026-08-30

### Added

- Local-first multi-agent runtime with persistent SQLite state and asynchronous messaging.
- Agent Architect interview flow for creating and starting agents.
- Per-agent Ollama and OpenAI-compatible provider/model selection.
- Built-in skills with explicit filesystem access grants.
- Candidate generation workspaces, validation, and supervisor metadata.
- Windows Forms Control Center for lifecycle, chat, agents, models, and settings.
- One-click Windows launchers for the Control Center and console.
- Self-contained Windows x64 release packaging and Windows CI validation.
- Repository-scoped NuGet configuration for deterministic public builds.

### Changed

- Agent model assignments can be changed at runtime by restarting only the affected agent.
- Restart-required settings are disabled in the Control Center while the mesh is running.

### Known limitations

- EvoMesh is experimental and its permissions are application-level controls, not an OS sandbox.
- Evolution promotion remains human-controlled.
- The packaged desktop application targets Windows x64; the Python runtime still requires `uv`.
- Local model weights and Ollama are not bundled.

[0.1.0-alpha.1]: https://github.com/Dev-Art-Solutions/EvoMesh/releases/tag/v0.1.0-alpha.1
