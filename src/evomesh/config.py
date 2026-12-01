from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from evomesh.contracts import McpServerConfig, TelegramSettings
from evomesh.git import (
    DEFAULT_AUTHOR_EMAIL,
    DEFAULT_AUTHOR_NAME,
    GitIdentity,
    PublishPolicy,
)
from evomesh.harness_tools import ToolLimits
from evomesh.memory import MemoryBudget

__all__ = ["McpServerConfig", "Settings", "TelegramSettings", "load_settings"]


class ProviderSettings(BaseModel):
    base_url: str
    model: str
    api_key: str | None = None
    # A name looked up in evomesh.secrets.yaml (gitignored, sibling to the
    # main config) instead of a literal key typed here. Exists so setting up
    # a new provider never means typing a real key into evomesh.yaml or,
    # worse, evomesh.yaml.example -- the latter IS committed (it is the
    # template every fresh checkout copies from), so a key pasted there by
    # habit during setup ships straight to the remote. When set, this wins
    # over `api_key` above -- load_settings() resolves it and overwrites
    # `api_key` with the real value, so every call site downstream
    # (Environment._build_providers, models.py) keeps reading the one field
    # it already knew. Two provider entries can point at two different refs
    # for the same underlying service (e.g. `openai_primary`/
    # `openai_backup`), which is how "more than one key for one provider"
    # is expressed -- an agent picks the key by picking the provider name
    # (AgentModelSettings.provider / AgentDefinition.provider), the same way
    # it already picks everything else about which endpoint it talks to.
    api_key_ref: str | None = None
    # Which wire dialect this endpoint speaks. "ollama" is Ollama's own
    # /api/generate + /api/chat; "anthropic" is Claude's Messages API;
    # "openai" is the OpenAI-compatible chat/completions shape that OpenAI
    # itself, OpenRouter, InferHub, vLLM and llama.cpp all speak. Unset falls
    # back to this provider's own key in `providers:` being literally
    # "ollama" (so an existing `providers: {ollama: ...}` block keeps working
    # unchanged) and to "openai" for every other key -- which is why
    # `inferhub`/`openai_compatible` in evomesh.yaml.example never had to
    # name a kind before this field existed.
    kind: Literal["ollama", "openai", "anthropic"] | None = None
    # Ollama only, on a local base_url: the mesh starts `ollama serve` when
    # nothing answers there (ollama_keeper.py). False leaves it to a human.
    autostart: bool = True
    # A 30B model on a busy GPU answers a full prompt in minutes, not seconds.
    # Too low a ceiling here reads to a human as "the agent is broken".
    timeout_seconds: float = 600
    # Anthropic's Messages API requires this on every request (there is no
    # server-side default); every other dialect here ignores it.
    max_output_tokens: int = 8192
    # Ollama's own default is 2048 tokens regardless of what the Modelfile's
    # trained context is, and every prompt budget in this project (RuntimeSettings,
    # HarnessSettings.transcript_chars) is sized in *characters* on the assumption
    # that the server actually has room for them. Leaving this unset means the
    # server silently truncates from the oldest end -- exactly the failure the
    # character budgets exist to prevent -- so a local model gets no context
    # widening unless this is set to match. None keeps a provider's own default
    # (an OpenAI-compatible server has no equivalent knob and ignores this).
    # 64k is a starting point, not a measurement of any particular card: this
    # class has no way to know free VRAM, so it cannot size the number itself.
    num_ctx: int | None = 65536
    # Same knob, keyed by model tag, for a provider that serves more than one
    # model on the same endpoint -- a bigger reasoning model alongside a small,
    # fast one, say. Checked before the provider-wide default above whenever a
    # call names a model this dict has an entry for; an agent's own num_ctx
    # (AgentDefinition.num_ctx / AgentModelSettings.num_ctx) outranks both.
    model_num_ctx: dict[str, int] = Field(default_factory=dict)


class ModelSettings(BaseModel):
    default_provider: str = "ollama"
    providers: dict[str, ProviderSettings] = Field(default_factory=dict)


class AgentModelSettings(BaseModel):
    provider: str
    model: str
    # Overrides the provider's num_ctx for this one agent -- the model it runs
    # may need a different window than its siblings on the same provider.
    # None defers to ProviderSettings.num_ctx instead.
    num_ctx: int | None = None


# The ratio this class's own defaults already assume, made explicit: 6000
# prompt_chars was picked so a 4096-token model is never silently truncated,
# once the system prompt, tool schemas and the model's own reply are left
# room for. RuntimeSettings.budget() applies that ratio uniformly to every
# agent, sized for the smallest model anyone in the mesh happens to be
# running -- safe, but only by accident for an agent on a genuinely small
# model whose own num_ctx nobody has told this setting about.
# budget_for_num_ctx() is what makes it deliberate.
SAFE_CHARS_PER_CONTEXT_TOKEN = 6000 / 4096


class RuntimeSettings(BaseModel):
    """How often agents think, and how much text they are allowed to think with.

    The character budgets exist for small local models. Raise them if the models
    configured above have a large context window; the defaults are sized so a
    4k-token model never has its memory silently truncated by the model server.
    """

    cycle_seconds: int = 60
    stagger_seconds: float = 1.5
    prompt_chars: int = 6000
    memory_chars: int = 3000
    context_chars: int = 1500
    inbox_chars: int = 1000
    beliefs_chars: int = 700
    preemption_enabled: bool = True
    preemption_minimum_score_delta: float = 50.0
    non_preemptible_goal_kinds: list[str] = Field(default_factory=list)
    preemption_deadline_override_seconds: float = 300.0

    def budget(self) -> MemoryBudget:
        return MemoryBudget(
            memory_chars=self.memory_chars,
            context_chars=self.context_chars,
            inbox_chars=self.inbox_chars,
            beliefs_chars=self.beliefs_chars,
            prompt_chars=self.prompt_chars,
        )

    def budget_for_num_ctx(self, num_ctx: int | None) -> MemoryBudget:
        """This agent's own budget -- shrunk below the configured defaults
        when its own resolved num_ctx is small enough to need it, never
        grown past them.

        Two agents in the same mesh can run genuinely different models (a
        35b generalist next to a 4b specialist kept small on purpose for
        cost or speed); a single global prompt_chars can only ever be safe
        for whichever one has the smallest window, wasting headroom for
        every other agent or -- worse, if a human raises it for the big
        model without noticing the small one -- silently truncating the
        small one's memory again, exactly the failure these budgets exist
        to prevent. Ungrown past the configured ceiling even for a large
        num_ctx: these are a deliberate cost/discipline choice (see
        evomesh.yaml's own comments), not "use all available context".
        """
        base = self.budget()
        if not num_ctx:
            return base
        safe_chars = num_ctx * SAFE_CHARS_PER_CONTEXT_TOKEN
        if safe_chars >= self.prompt_chars:
            return base
        scale = safe_chars / self.prompt_chars
        return MemoryBudget(
            memory_chars=max(200, round(base.memory_chars * scale)),
            context_chars=max(200, round(base.context_chars * scale)),
            inbox_chars=max(150, round(base.inbox_chars * scale)),
            beliefs_chars=max(150, round(base.beliefs_chars * scale)),
            prompt_chars=max(800, round(base.prompt_chars * scale)),
        )


class IdeaSettings(BaseModel):
    """The Idea Scout (ideas.py): the one agent that proposes backlog items.

    ``enabled`` lets it look for ideas in the code on its own; what humans and
    other agents send it is written up either way. ``max_pending`` is how many
    unreviewed ideas it lets pile up before it waits for a human.
    """

    enabled: bool = True
    max_pending: int = Field(default=10, ge=1)


class ProcedureSettings(BaseModel):
    """Typed procedures (architecture closure plan v2). Two switches only.

    ``enabled`` admits new typed executions; turning it off is the emergency
    stop -- executions already running still settle, pause or wait for
    reconciliation, and goals fall back to the legacy path. ``collect_traces``
    offers agents' harness jobs the contract-backed json tools and records
    verified occurrences as learning traces. Promotion is always manual.
    """

    enabled: bool = True
    collect_traces: bool = True


class EvolutionSettings(BaseModel):
    autonomous: bool = True
    cycle_seconds: int = 300
    auto_validate: bool = True
    # How many times the Evolver may fix its own candidate before a failure
    # becomes the human's problem. Zero reports the first failure as final.
    # Raised from 2 after a whole session's logs showed several generations
    # validate real, useful leaves and then lose the entire candidate on
    # repair attempt 2 of 2 for the last one -- one more attempt is cheap
    # next to discarding work already proven.
    max_repairs: int = 3
    # Let the verdict decide: promote what validated, discard what did not, and
    # move on without asking. A run with no verdict still stops for a human.
    auto_promote: bool = False
    # A landed generation is code this process is not running. Restart into it
    # instead of leaving a human to notice the flag and do it by hand.
    auto_restart: bool = True
    # Breathing room between the decision and the shutdown, so the cycle that
    # promoted the generation finishes writing its summary to every channel.
    restart_delay_seconds: float = 5.0
    # A validation that outruns this is stopped and reported as blocked rather
    # than failed: the candidate never got a verdict.
    validate_seconds: float = 1800.0
    # Off by default. Draft a plan, have it reviewed, and recursively split it
    # into minimal work items before authoring anything, instead of asking the
    # harness for one mutation directly. See EvolverBehavior.auto_plan.
    auto_plan: bool = False
    # Off by default. Once a candidate validates, a read-only harness job reads
    # its diff against the objective; INCOMPLETE is repaired under max_repairs
    # or discarded, never landed. See EvolverBehavior._review. The budget is
    # its own: a review reads, it does not author, and should not need a
    # mutation's.
    review: bool = False
    review_max_steps: int = 40
    review_max_seconds: float = 900.0
    # On by default. Before any objective is picked, the whole test suite runs
    # on the live tree (once per landed change, in its own venv under
    # .runtime/); a red suite becomes the objective, and after
    # MAX_TARGET_ATTEMPTS failed fixes evolution waits for a human.
    baseline_tests: bool = True
    # Off by default. The "write ONE small test for an untested export"
    # fallback: with it on, ~14 of every 20 generations were a 5-line test
    # (2026-09-25). Off, an evolver with nothing substantive to do waits.
    test_backlog: bool = False
    # Off by default (closure plan 18.1). With no eligible, evidenced
    # improvement -- a failing test, a logged fault, an open item in
    # docs/evolution/improvements.md, a human's objective -- the Evolver
    # reports IDLE and spends no model call. On, it goes looking: a
    # read-only scout generation, then the dead-module backlog.
    scout_when_idle: bool = False
    # On by default. With nothing evidenced to do and ideas waiting for a
    # human, try the oldest idea's first step on a candidate that is never
    # landed, and file the verdict and diff on the idea (/ideas). Approval
    # stays the human's alone (rule 24).
    preview_ideas: bool = True
    objective: str | None = None


class HarnessSettings(BaseModel):
    """A model that can look at the project before it answers.

    Off by default. Its tools can read, search and list; with ``allow_write`` on
    they can also edit and create files, inside the job's root and no further.
    The caps are not tuning knobs -- they are what turns a model that keeps
    asking for one more file into a job that ends and says why.
    """

    enabled: bool = False
    # Whether any harness job may change a file. Off by default and separate
    # from `enabled`, so turning the harness on to ask it questions never
    # quietly grants it the ability to edit the checkout.
    allow_write: bool = False
    # Steps, not tool calls: one step is one model turn, which may ask for
    # several tools at once. Raised from 24/300 after a session's logs showed
    # 204 of 276 discarded generations (74%) were a job hitting the step cap
    # having written nothing at all -- not a bad plan, just cut off
    # mid-thought, on a model slow enough that its worst capped run already
    # spent 290 of the 300 available seconds getting there. max_seconds is
    # raised in proportion so it does not just become the next cap.
    max_steps: int = 40
    max_seconds: float = 600.0
    # The plan pipeline's own stages -- draft, evaluate, decompose, and a
    # leaf's propose -- each write exactly one small file (PLAN_DRAFT_RULES
    # etc. in evolution.py all say so) and never need the exploration a
    # from-scratch mutation or a repair does. Giving them the full budget
    # above just gives a weak model more room to wander before that one
    # write, or to cap out at 40 steps having written nothing -- the same
    # failure the smaller 24-step budget already produced, just slower to
    # discover. A leaf task that truly cannot be done in ~12 steps should
    # fail fast and free the pipeline for the next one, not burn the same
    # ten minutes a real mutation gets.
    plan_max_steps: int = 12
    plan_max_seconds: float = 120.0
    # What the model may be sent in one turn. The tools cap their own output;
    # this caps the pile of it, which is the part that grows without asking and
    # is dropped by the model server from the oldest end -- where the objective
    # lives -- when nobody caps it here.
    transcript_chars: int = 12000
    # The skills catalog spliced in front of every job's objective. Past this,
    # the agent's own skills and those matching the objective keep their line
    # and the rest are listed by name only. Measured 2026-11-21: 23 skills
    # were 5930 characters on every job, half a transcript_chars of skills
    # before the job had read a file. 0 means no limit (the old behavior).
    skill_catalog_chars: int = 2400
    # Programs the shell tool may run, by bare name. Empty -- the default --
    # means the tool is not offered at all. This is an allow-list rather than a
    # deny-list because a deny-list is a promise that every dangerous command
    # has been thought of, and it is wrong the first time a tool is installed.
    shell_allow: list[str] = Field(default_factory=list)
    shell_seconds: float = 60.0
    # Run against a writing job's root, right before it is allowed to end,
    # whenever it actually changed a file -- e.g. "ruff check . && pyright"
    # is not one command this can run directly (see harness.py's own `shell`
    # tool: everything here is shlex.split, never a real shell), so point
    # this at a small wrapper script for more than one check. A non-zero
    # exit is fed back as one more turn so the job can fix it itself,
    # bounded by self_check_max_attempts (further bounded by the job's own
    # step budget either way) -- past that, the last failure is folded into
    # the job's own answer rather than silently disappearing. Empty (the
    # default) turns this off entirely; unlike shell_allow, this is a
    # command the human who owns this file chose, never one the model
    # picked, so it is trusted the same way harness.enabled/allow_write
    # already are.
    self_check_command: str = ""
    self_check_max_attempts: int = 2
    # When true, learn_skill/patch_skill (harness_tools.py) never write
    # straight to skills/ -- they stage the proposed content in
    # Environment.pending_skill_writes and a human commits it with
    # `/learn approve <n>` (or discards with `/learn reject <n>`). Off by
    # default: AgentDefinition.can_learn_skills is already the deliberate
    # per-agent grant; this is a second, mesh-wide dial for a human who
    # wants every write reviewed regardless of which agent made it, not a
    # requirement for the capability to work at all.
    skill_write_approval: bool = False
    # When true, a harness job that falls back to the text protocol (a model
    # with no native tool calling) has its generate() call constrained to
    # Ollama's own `format` field -- see harness.py's TEXT_PROTOCOL_FORMAT
    # and HarnessRunner.structured_fallback. Off by default: only
    # OllamaProvider honors it (see models.py, other dialects just accept
    # and drop the parameter), and it only ever touches the fallback branch
    # of _ask -- the native-tools path (chat() with tools=) is never
    # affected. Found live: a small model on the fallback path repeatedly
    # fabricated tool-call envelopes with invented field names or wrong
    # file paths, caught only after the fact by validation. Grammar-
    # constrained decoding makes an unparseable envelope structurally
    # impossible rather than merely unlikely.
    structured_fallback: bool = False

    def shell_programs(self) -> frozenset[str]:
        return frozenset(name.strip().lower() for name in self.shell_allow if name.strip())

    def transcript_chars_for_num_ctx(self, num_ctx: int | None) -> int:
        """This job's own transcript budget -- shrunk below the configured
        default when the agent it runs for has a smaller resolved num_ctx,
        never grown past it.

        Mirrors RuntimeSettings.budget_for_num_ctx: transcript_chars was
        sized in characters "on the assumption that the server actually has
        room for them" (see the field's own comment) -- true only for
        whichever num_ctx that sizing had in mind. A harness job for an
        agent on a genuinely smaller model (a per-agent num_ctx override, a
        provider default nobody raised, or an Ollama endpoint that falls
        back to its own built-in 2048) got the same flat 12000-char pile
        regardless, silently truncated from the oldest end by the model
        server -- the objective's own instructions, which live at the start
        of the transcript. Exactly the failure this project's character
        budgets exist to prevent, just not reached from this field before.
        """
        if not num_ctx:
            return self.transcript_chars
        safe_chars = round(num_ctx * SAFE_CHARS_PER_CONTEXT_TOKEN)
        return min(self.transcript_chars, max(1500, safe_chars))

    # How much of a file may enter the transcript. Rule of the house: the trim
    # is ours, and the tool says what it withheld so the model can ask again.
    tool_result_chars: int = 4000
    tool_result_lines: int = 200
    grep_matches: int = 40
    # Empty means .runtime/harness next to the checkout.
    session_path: Path = Path(".runtime/harness")
    # One tool loop at a time. Two on one card do not go twice as fast; they
    # queue inside the GPU, where nothing can see them, instead of in a queue
    # where /harness status can. The number is a setting because a second
    # card or a remote provider is a different bet, and a hard-coded 1 is an
    # argument nobody can test.
    workers: int = 1
    # A separate, dedicated worker that reads only priority jobs -- a human's
    # reactive question (bdi.py's respond(), submitted with priority=True),
    # never the Evolver's pipeline or an agent's own plan step. Without one,
    # a question asked while the background lane is deep into a
    # harness.max_seconds job waits out the rest of it even though it always
    # sorted first in the old shared queue: priority there only changed
    # order, never preempted a job already running. Raising this past 1 buys
    # nothing extra on the single-GPU setup `workers` above already warns
    # about; it exists as a lane, not a throughput knob.
    priority_workers: int = 1
    max_queue: int = 8

    def limits(self) -> ToolLimits:
        return ToolLimits(
            result_chars=self.tool_result_chars,
            result_lines=self.tool_result_lines,
            grep_matches=self.grep_matches,
        )


class BrowserSettings(BaseModel):
    """The ``browser`` tool and EvoMesh's own automation Chrome (browser.py)."""

    # Empty: found on PATH, in the registry, or the standard install folders.
    chrome_path: str = ""
    # Bridge registrations, the automation profile and its session file.
    # Relative to the project root; data/ is ignored by git and is never
    # inside a disposable generation directory.
    state_dir: str = "data/browser"
    # Added to the automation Chrome's command line.
    extra_args: list[str] = Field(default_factory=list)
    # One action's ceiling, waits included.
    action_timeout_seconds: float = 30.0
    # What a snapshot returns by default -- sized for a 4000-character tool
    # result, which is what harness.tool_result_chars gives a small model.
    snapshot_elements: int = 25
    snapshot_text_chars: int = 1200
    snapshot_links: int = 10
    # Screenshots land in the agent's own playground under screenshots/.
    screenshot_max_bytes: int = 5_000_000
    screenshot_keep: int = 20
    # A screenshot request with a "question" sends that one image to the
    # agent's own model, in a call of its own, and returns the answer (as
    # untrusted page content). Off: questions are refused, files still saved.
    vision: bool = True
    vision_answer_chars: int = 1500
    # The model's output cap for that call; a thinking model is told not to
    # think, or it can hold the GPU for minutes on one busy page.
    vision_max_tokens: int = 1024
    # The image the model is sent is shrunk so neither side exceeds this
    # (the saved file is that same image).
    vision_max_side: int = 1024
    vision_timeout_seconds: float = 180.0
    # How long a human's /browser approve stays valid.
    confirmation_minutes: float = 15.0
    # Keep the automation Chrome up: started with the mesh and again within
    # keep_running_check_seconds whenever it is gone (closed, crashed, a
    # reboot). Whatever lives in that profile -- an extension that collects
    # leads, say -- then keeps working with nobody watching. A human's
    # /browser stop holds it down until /browser start.
    keep_running: bool = False
    keep_running_check_seconds: float = 60.0


class ScrapingSettings(BaseModel):
    """The Web.Fetch skill: an agent asks for a URL, gets back readable text.

    Off by default, same as the harness. Scrapling itself is not a runtime
    dependency -- rule 16 in CLAUDE.md keeps that list at five, and Scrapling's
    fetchers extra alone pulls in a dozen more, several of them a browser
    automation stack. It runs from its own isolated environment instead,
    provisioned once by scripts/install-scrapling.ps1 / .sh, and this only
    points at the executable that produces -- an empty path leaves the skill
    unregistered even when `enabled` is true, rather than silently trying
    whatever `scrapling` happens to resolve to on PATH.
    """

    enabled: bool = False
    executable: str = ""
    timeout_seconds: float = 30
    # A fetched page can be any size, and it is about to sit in a model's
    # prompt -- the same character-budget discipline as everything else this
    # project hands a model (rule 3). The trim is ours, and the skill says
    # what it withheld, same as the harness's own tools.
    max_content_chars: int = 20000


class GitSettings(BaseModel):
    """Who signs a generation, and where it is published once it lands."""

    author_name: str = DEFAULT_AUTHOR_NAME
    author_email: str = DEFAULT_AUTHOR_EMAIL
    # Push a landed generation to the remote. A failed push never undoes the
    # commit: the generation is in the tree either way, only unpublished.
    auto_push: bool = True
    remote: str = "origin"
    # Empty means the branch the checkout is already on.
    branch: str = ""

    def identity(self) -> GitIdentity:
        return GitIdentity(name=self.author_name, email=self.author_email)

    def publish_policy(self) -> PublishPolicy:
        return PublishPolicy(enabled=self.auto_push, remote=self.remote, branch=self.branch)


class MailInboundSettings(BaseModel):
    """Where an account's mail is read from. IMAP is the one to prefer: POP3
    has no folders, flags or moves, so on POP3 the read tools work on the
    inbox and the manage tools refuse rather than pretend."""

    protocol: Literal["imap", "pop3"] = "imap"
    host: str
    # None: 993 (IMAP) / 995 (POP3) on ssl, 143 / 110 otherwise.
    port: int | None = None
    # ssl is implicit TLS; none is plaintext and only for a LAN server
    # (an hMailServer on the same network), never the default.
    security: Literal["ssl", "starttls", "none"] = "ssl"
    username: str = ""
    password: str = ""
    # None: the SMTP account's own password (same mailbox, same secret).
    password_ref: str | None = None
    folders: list[str] = Field(default_factory=lambda: ["INBOX"])
    archive_folder: str = "Archive"
    # IMAP folder a copy of each sent message is filed in. Empty: none (Gmail
    # files its own; hMailServer does not, so set "Sent" there).
    sent_folder: str = ""
    # 0: sync only on /email sync or when an agent searches.
    sync_interval_seconds: float = 300
    # How many of the newest messages the first sync of a folder fetches.
    initial_messages: int = 200
    # False keeps headers and a snippet only; bodies are fetched on mail_read.
    store_bodies: bool = True
    max_body_chars: int = 50000
    timeout_seconds: float = 30

    def resolved_port(self) -> int:
        if self.port is not None:
            return self.port
        if self.protocol == "imap":
            return 993 if self.security == "ssl" else 143
        return 995 if self.security == "ssl" else 110


class DataCollectorProducers(BaseModel):
    """Deterministic producers -- code, not a model, decides what is recorded."""

    # New articles seen by news_fetch's cache become news_article events.
    news: bool = False
    news_agent: str = "NewsWatcher"
    # Accounts whose mail *metadata* (sender, subject, date, folder, flags)
    # is exported. Off for every account unless listed (J4).
    mail_metadata: list[str] = Field(default_factory=list)
    # Accounts whose sanitized body excerpts are exported too. Must also be
    # in mail_metadata. Restricted collection; off unless listed.
    mail_bodies: list[str] = Field(default_factory=list)


class DataCollectorSettings(BaseModel):
    """The operator's own Data Collector. Lives in evomesh.yaml and
    evomesh.secrets.yaml, both gitignored -- never in the repository."""

    enabled: bool = False
    # e.g. https://data.example.com/api/v1 -- the path the records API is under.
    api_base_url: str = ""
    workspace_id: str = ""
    project_id: str = ""
    # Key in evomesh.secrets.yaml holding a DC API key (sent as X-API-Key).
    credential_ref: str | None = None
    api_key: str = ""
    verify_tls: bool = True
    connect_timeout_seconds: float = 10
    request_timeout_seconds: float = 30
    # The receiver has POST /collections/{cid}/records/upsert-batch (contract
    # v1, keyed by source_key). False: one create per event with an
    # Idempotency-Key, which the receiver only remembers for 24 hours.
    upsert_batch: bool = False
    # Without upsert-batch: POST /collections/{cid}/records/batch, many records
    # in one write. The collector limits writes per key (30 a minute by
    # default), so one-per-request cannot keep up with a busy producer. The
    # batch inserts unconditionally: a lost response can leave a duplicate.
    plain_batch: bool = False
    max_batch_records: int = 50
    # Pending rows the outbox holds before record_event refuses new ones.
    max_outbox_rows: int = 100_000
    # entity_type -> collection id. An event whose type has no collection
    # waits in the outbox as unroutable instead of being dropped.
    collections: dict[str, str] = Field(default_factory=dict)
    sync_interval_seconds: float = 30
    max_attempts: int = 12
    min_backoff_seconds: float = 5
    max_backoff_seconds: float = 1800
    producers: DataCollectorProducers = Field(default_factory=DataCollectorProducers)


class EmailAccountSettings(BaseModel):
    """One SMTP account an agent may send from -- see mailer.py.

    The password never has to sit in evomesh.yaml: ``password_ref`` names a
    key in evomesh.secrets.yaml, resolved by load_settings() the same way a
    provider's api_key_ref is."""

    # SMTP. An empty host is an account that only reads (incoming below).
    host: str = ""
    port: int = 587
    # starttls on 587, ssl (implicit TLS) on 465, none only for a local relay.
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str = ""
    password: str = ""
    password_ref: str | None = None
    from_address: str = ""
    from_name: str = ""
    # Reading: IMAP (folders, flags, moves) or POP3 (inbox only). None: send-only.
    incoming: MailInboundSettings | None = None
    # Every send waits for a human's /email approve. Addresses or "@domain"
    # here skip that for this account only -- for a transactional sender that
    # mails the same few addresses, never for anything a model chose.
    approval_exempt: list[str] = Field(default_factory=list)
    max_per_day: int = 100
    # Empty means any recipient. Otherwise each entry is a full address or a
    # "@domain" -- a guard against a model mailing a stranger, not a spam
    # filter.
    allowed_recipients: list[str] = Field(default_factory=list)
    # Sends per rolling hour for this account, across every agent using it.
    max_per_hour: int = 20
    max_recipients: int = 10
    max_body_chars: int = 20000
    timeout_seconds: float = 30


class EmailSettings(BaseModel):
    """Named SMTP accounts. An agent sends from none of them unless it is
    granted one by name (AgentDefinition.email_accounts, `/email grant`)."""

    accounts: dict[str, EmailAccountSettings] = Field(default_factory=dict)


class Settings(BaseModel):
    environment_name: str = "local"
    data_path: Path = Path("data/evomesh.db")
    generation_path: Path = Path("generations")
    workspace_path: Path = Path("workspace")
    log_level: str = "INFO"
    # A second EvoMesh against the same data races the first for the control
    # port, the git repo, and the generation counter -- see singleton.py. On
    # by default; a config that genuinely wants two (e.g. pointed at two
    # different data_paths from the same checkout) can turn it off.
    single_instance: bool = True
    lock_path: Path = Path(".runtime/evomesh.lock")
    models: ModelSettings = Field(default_factory=ModelSettings)
    system_agents: dict[str, AgentModelSettings] = Field(default_factory=dict)
    runtime: RuntimeSettings = Field(default_factory=RuntimeSettings)
    evolution: EvolutionSettings = Field(default_factory=EvolutionSettings)
    harness: HarnessSettings = Field(default_factory=HarnessSettings)
    procedures: ProcedureSettings = Field(default_factory=ProcedureSettings)
    ideas: IdeaSettings = Field(default_factory=IdeaSettings)
    scraping: ScrapingSettings = Field(default_factory=ScrapingSettings)
    browser: BrowserSettings = Field(default_factory=BrowserSettings)
    git: GitSettings = Field(default_factory=GitSettings)
    telegram: TelegramSettings = Field(default_factory=TelegramSettings)
    # Mesh-wide default MCP servers, merged with each agent's own
    # AgentDefinition.mcp_servers (agent wins on a name collision) -- see
    # McpServerConfig's own docstring and Environment.active_mcp_tools.
    # Unlike telegram above, there is no separate `enabled` flag: a list of
    # independently-named servers has no single on/off switch, so an empty
    # list (the default) is itself "off", the same shape HarnessSettings.
    # shell_allow already uses for its own allow-list.
    mcp_servers: list[McpServerConfig] = Field(default_factory=list)
    email: EmailSettings = Field(default_factory=EmailSettings)
    data_collector: DataCollectorSettings = Field(default_factory=DataCollectorSettings)

    def resolve(self, root: Path) -> Settings:
        clone = self.model_copy(deep=True)
        if not clone.harness.session_path.is_absolute():
            clone.harness.session_path = root / clone.harness.session_path
        for name in ("data_path", "generation_path", "workspace_path", "lock_path"):
            value = getattr(clone, name)
            if not value.is_absolute():
                setattr(clone, name, root / value)
        return clone


SECRETS_FILENAME = "evomesh.secrets.yaml"


def _load_secrets(root: Path) -> dict[str, str]:
    """A flat ``{ref: api key}`` map from evomesh.secrets.yaml next to the
    main config, or ``{}`` if that file does not exist -- gitignored on
    purpose (see .gitignore), so it is the one place a real key can live
    without ever being staged by an ordinary `git add`."""
    secrets_path = root / SECRETS_FILENAME
    if not secrets_path.exists():
        return {}
    raw = yaml.safe_load(secrets_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{secrets_path} must be a mapping of ref: key, got {type(raw).__name__}")
    return {str(ref): str(value) for ref, value in raw.items()}


def _resolve_api_key_refs(settings: Settings, root: Path) -> Settings:
    """Every ProviderSettings.api_key_ref resolved against evomesh.secrets.yaml
    into the real api_key, failing fast (not silently running unauthenticated)
    when a provider names a ref that file does not have."""
    refs_used = [
        (name, provider.api_key_ref)
        for name, provider in settings.models.providers.items()
        if provider.api_key_ref
    ]
    mail_refs = [
        (name, account.password_ref)
        for name, account in settings.email.accounts.items()
        if account.password_ref
    ]
    inbound_refs = [
        (name, account.incoming.password_ref)
        for name, account in settings.email.accounts.items()
        if account.incoming is not None and account.incoming.password_ref
    ]
    dc_ref = settings.data_collector.credential_ref
    if not refs_used and not mail_refs and not inbound_refs and not dc_ref:
        return settings
    secrets = _load_secrets(root)

    def secret(where: str, ref: str) -> str:
        if ref not in secrets:
            raise ValueError(
                f"{where} '{ref}' is not in {root / SECRETS_FILENAME}. "
                f"See {SECRETS_FILENAME}.example for the format."
            )
        return secrets[ref]

    for name, ref in mail_refs:
        settings.email.accounts[name].password = secret(f"email.accounts.{name}.password_ref", ref)
    for name, ref in inbound_refs:
        incoming = settings.email.accounts[name].incoming
        assert incoming is not None
        incoming.password = secret(f"email.accounts.{name}.incoming.password_ref", ref)
    if dc_ref:
        settings.data_collector.api_key = secret("data_collector.credential_ref", dc_ref)
    for name, ref in refs_used:
        if ref not in secrets:
            secrets_path = root / SECRETS_FILENAME
            raise ValueError(
                f"models.providers.{name}.api_key_ref '{ref}' is not in {secrets_path} "
                f"({'the file does not exist' if not secrets_path.exists() else 'no such key'}). "
                f"See {SECRETS_FILENAME}.example for the format."
            )
        settings.models.providers[name].api_key = secrets[ref]
    return settings


def load_settings(path: Path | None = None) -> Settings:
    config_path = path or Path("evomesh.yaml")
    if not config_path.exists():
        example = Path("evomesh.yaml.example")
        config_path = example if example.exists() else config_path
    raw: dict[str, Any] = {}
    if config_path.exists():
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    root = config_path.resolve().parent
    settings = Settings.model_validate(raw).resolve(root)
    return inherit_mail_credentials(_resolve_api_key_refs(settings, root))


def inherit_mail_credentials(settings: Settings) -> Settings:
    """Same mailbox, same secret: an incoming block with no password of its
    own reads with the SMTP account's username and password."""
    for account in settings.email.accounts.values():
        incoming = account.incoming
        if incoming is None:
            continue
        if not incoming.password:
            incoming.password = account.password
        if not incoming.username:
            incoming.username = account.username or account.from_address
    return settings
