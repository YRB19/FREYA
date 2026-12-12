# FREYA Repair Plan and Agent Roadmap

Baseline: 30 November 2026, commit `d44f55b`.

FREYA's knowledge pipeline is running, but the broader JARVIS goal still needs a project controller, durable tasks, tool execution, and a usable review workflow. Repair the execution and evidence boundaries before building autonomous behavior on them. The daemon stays in PLAN_ONLY during this work.

AI provider preference, updated 1 December: use OpenAI through the Responses API for model-backed reasoning, as requested after Anthropic API credit validation failed. Load credentials through local secret configuration such as `OPENAI_API_KEY`; keep credentials out of source, plans, logs and review prompts. Configure the model, token/cost limits, timeouts and retries explicitly. A live read-only OpenAI request now passes independently; model-directed actions remain future work. Anthropic is an explicitly selected alternative with separate credentials and no automatic fallback.

## Current condition

The baseline passes 265 pytest tests. Extractor version 2 has reprocessed 171 sources; the resulting plans contain 74 grouped reviews and one NO_CHANGE. Twenty-one earlier graph claims require review. Recovery reconciliation reports HEALTHY with zero active warnings, while preserving known historical recovery residue. These results establish the condition of the knowledge pipeline, not completion of a general agent.

Earlier repairs already cover test isolation, confirmation across distinct source files, extraction version invalidation, ambiguous prose and Claude export review, serialized watcher processing, isolated service releases, transient launchd activation failures, and reviewed recovery of four historical disposable test transactions. Keep these regressions covered.

## Audit findings and acceptance checks

The November 16 audit reproducer was rerun against the baseline in temporary state with a fake canonical adapter. The findings below define the repair scope. R1–R8 are now fixed in the checkout. Priorities describe repair order; the live daemon does not currently invoke the canonical executor. Product and integration gaps below remain open.

| ID | Priority | Defect and change | Acceptance check |
| --- | --- | --- | --- |
| R1 | P1 | The executor accepts PLAN_ONLY but falls through to the write path. Permit mutations only under explicit APPLY; reject unknown modes. | PLAN_ONLY and invalid modes cause no MCP calls, recovery creation, or path locks, even with a valid production proposal. |
| R2 | P1 | Caller plan metadata can override persisted origin. Several execution fields, including section and the planning snapshot, are not bound to the stored plan. Resolve the authoritative plan and compare the complete proposal contract before execution. | Forged origin, membership, section, snapshot, provenance, content, or dependencies fail before any canonical operation. A newer global fingerprint index cannot redefine an older plan's proposal. |
| R3 | P1 | Dependency ordering silently accepts cycles, missing references, and duplicate IDs. A blocked or escalated prerequisite is treated as successful. Validate the whole graph before execution and propagate failed prerequisites. | Malformed graphs execute nothing. An ESCALATE or BLOCKED prerequisite prevents downstream writes; legitimate NO_CHANGE prerequisites remain usable. |
| R4 | P1 | A legitimate append to a nonfinal section fails preservation verification because it checks for the entire old note as one substring. The test adapter appends at the end of the document. | A realistic section adapter passes a middle-section append while detecting changes to the preamble, other sections, and old target content. Define behavior for duplicate headings and fenced headings. |
| R5 | P1 | Two valid proposals for the same note leave the second STALE after the first changes the note. | Execute an ordered batch against verified intermediate snapshots, detect external edits between writes, and preserve independent recovery evidence. Never bypass the original snapshot check. |
| R6 | P1 | A LOW-confidence historical candidate can supersede an active relationship before the confidence gate. Relationship cardinality and repeated observations also need review. | LOW-confidence evidence cannot mutate an active relationship. Independent sources can confirm; replaying the same observation cannot inflate confidence. Multiple legitimate dependencies coexist. |
| R7 | P1 | ChatGPT export prose can still become USER_STATEMENT/IMPLEMENTED evidence without role or acceptance checks. Claude exports already require review. | Assistant suggestions and quoted history remain reviewable; only attributable user decisions or supported project evidence establish current facts. Test both export formats. |
| R8 | P2 | Execution CLI failure statuses omit some rollback, recovery, and dependency failures; health summaries do not consistently reflect executor events. Restart reconciliation needs a complete attestation and lock policy. | Every uncertain/failed outcome exits unsuccessfully and appears in health output. Restart never equates unavailable reads with absence or releases an unresolved recovery lock without a defined resolution. |

## Product gaps after the confirmed defects

These are capabilities or integration work, rather than bugs reproduced above.

| ID | Gap | Completion criterion |
| --- | --- | --- |
| G1 | Review decisions lack a complete accept/reject workflow. | Show the source excerpt, reason, intended diff and affected project; persist the decision and invalidate it when its source, plan, or canonical snapshot changes. |
| G2 | Project discovery relies on static registration. | Onboard an existing or newly created project, associate repositories/docs/chats explicitly, and resolve name collisions without silent cross-project attribution. |
| G3 | Chat ingestion lacks a shared role-aware conversation model. | Preserve speaker, timestamp, source location, quoted text, and explicit acceptance; connect decisions to documents without treating assistant output as user intent. |
| G4 | Configuration and runtime dependencies need consolidation. | A fresh supported environment can install and test FREYA, locate/configure the external enforcer and MCP adapter, and report missing dependencies clearly. Document Python support and run these checks in CI. |
| G5 | Retrieval and extraction efficiency need measured budgets. | Benchmark representative projects; track latency, cache reuse, tokens and failure rates. Reprocess changed content/rule versions, bound queues, and avoid model calls for unchanged inputs. |

G1 operator workflows now include [plan review](review-workflow.md) and
[candidate clarification](candidate-clarification.md): inspect, accept/reject,
clarify/dismiss/revoke, derive an immutable plan and review it independently.
Live snapshot/decision invalidation and reviewed CLI APPLY are available.
Clarifications are explicit operator Decisions, not automatic implementation
facts or graph changes. General typed-fact adjudication remains open. G2 now has a
[reviewed, vault-scoped onboarding workflow](project-onboarding.md), including
explicit repository/document/chat associations, collision checks and catalog
invalidation. External repository watching, project migration and new enforcer
write scopes remain open. G3 now has an
[explicit structured-conversation path](structured-conversations.md) preserving
roles, timestamps, quotes/replies and source locations, with operator confirmation
of direct user decisions into separately reviewed plans. [Source-linked project
context](project-context.md) now provides a read-only inventory and literal cached
evidence search, including recorded operator statements and optional bounded
source hash checks. [Fresh-install/CI validation](runtime-setup.md) now closes G4;
[OpenAI reasoning](project-reasoning.md) has an independently live-validated read-only path.
G5 now has [measured pilot budgets](processing-budgets.md), a bounded application
debounce queue and extraction reuse while awaiting review. Original-provider
export conversion, richer retrieval and larger/longer performance trials remain open.
No production registration, chat confirmation or canonical write
was made by these rollouts.

## Repair sequence

1. **Execution boundaries (completed 30 November): R1–R3.** Added isolated regressions, made persisted records authoritative and immutable, and validated graphs before side effects. The plan was committed before implementation.
2. **Canonical correctness (completed 30 November): R4–R5 and R8.** Added section boundaries, verified intermediate batch snapshots, durable quarantine and restart attestation. Exercised failures and external edits in temporary notes and state.
3. **Evidence correctness (completed 30 November): R6–R7.** Confidence checks precede graph changes, observations are deduplicated, and unattributed conversation claims require review. Reprocessed all 171 sources in a copied database before updating the live pipeline.
4. **Review and operational integration: G1, G4 and G5.** Complete decisions, fresh-install checks, health visibility and measured performance. Refresh the audit status and operating documentation.

Each batch must pass its regressions and the existing suite, receive a diff review, and use granular commits. Use OpenCode for review/commit/push when its connection and quota work; otherwise record the blocker and verify any normal Git push directly. Never include unrelated work or production state in commits.

Before enabling canonical APPLY, close R1–R8, verify a complete reviewed proposal through read-back and recovery in an isolated integration environment, and review the pending source evidence. Preserve canonical note hashes, existing transaction history and recovery artifacts during tests and deployments. Roll out the repaired daemon in PLAN_ONLY first. Existing permission controls remain in force for later agent actions.

## Roadmap toward JARVIS

The original goal is an assistant that understands a natural-language goal, finds context across projects and chats, chooses tools, acts, verifies the result, remembers it, and resumes interrupted work. Keep this controller separate from the file-watching knowledge pipeline.

| Milestone | Work | Demonstration required |
| --- | --- | --- |
| 1. Project assistant | G2–G3; project overview and source-linked retrieval; text command interface. | Create a project, add a document and chat, and retrieve its accepted decisions with correct source links. No manual registry editing. |
| 2. Verified task runner | Controller loop; explicit tool schemas for files, terminal and selected services; action limits; result verification. | Complete one requested project task, check its result independently, and record what changed. Failed actions have a visible recovery path. |
| 3. Persistent assistant | Durable task journal; restart/resume, cancellation, bounded retries and idempotent actions; preferences separate from project facts. | Interrupt a task and resume it without duplicating a write or losing the user's instruction. Cancellation stops subsequent actions. |
| 4. Bounded project autopilot | Task queues and priorities across projects; reporting; cost/time budgets; evaluation on three representative projects. | Maintain documents and follow agreed tasks across three projects for a trial period, with attributable decisions and observable failures. |
| 5. Broader personal agent | Additional app/browser integrations and cross-project planning; optional voice and proactive workflows. | Meet explicit reliability and user-control criteria for each added capability before enabling it. |

With focused development and working model/chat access, a useful project-assistant pilot may take roughly 1–2 weeks after the core repairs; a bounded autopilot may take another 4–8 weeks. A broad laptop-and-internet JARVIS remains a multi-month effort. These are planning ranges, not delivery commitments; revise them after the repair batches and first end-to-end demonstration.

## Next product milestone: a second brain for a new project

The operator selected this milestone on 11 December 2026: create a project and
code while FREYA maintains fresh context, provides source-linked opinions,
remembers explicit decisions and prepares useful documentation updates. Follow
[the second brain implementation plan](second-brain-workflow.md). The first slice
uses an explicit project folder and private session, fresh bounded source reads,
operator notes, opt-in advice and review-only documentation drafts. Production
data, catalog, canonical permissions and services remain untouched.

Success requires a real end-to-end coding session, independently checked context
freshness and useful documentation, with restart and change handling. First
validate the workflow on disposable projects; then select a real pilot. Exact
reviewed documentation application and proactive/conversational integration are
later stages. This is the immediate product priority across milestones 1–4;
broader laptop/web/app capabilities remain milestone 5 work. Existing source
association acceptance, FMDS provenance and cache cleanup remain separate work
and must not silently alter production during this implementation.

## Progress record

The [advice and coding-session trial](second-brain-advice-trial.md) is partial:
concurrent source-change handling passes, but opinion/documentation usefulness
and finding-level citation support need further work. NetOS remains read-only.

The [cited documentation and design-context repair](second-brain-documentation-support.md)
is implemented and validated: design retrieval selects both routing and GET code;
model-assisted drafts use cited prose and exact supporting quotes. All 2826 tests,
eight standalone suites and seven installed workflows pass. The fresh NetOS live
trial stops on its first design answer with `INVALID_CITATION`, withholding it
without retry. Live documentation and missing-context cases are unattempted;
usefulness remains unproven. NetOS and protected production hashes match over the
live window. No project write or service activation occurred.

Next improve packet-bound citation-ID generation reliability before a separately
bounded fresh live evaluation. Preserve both stopped trials without replay;
documentation application and conversational/proactive operation stay later work.

### Advice trial and local validation diagnostics — 12 December

Six bounded NetOS question previews independently match 66 source excerpts.
Twenty-four offline polls detect changes across six console files, defer one
racing scan, retain four private drafts and stale the original draft. Snapshot
change lists and the final 21-file source manifest match independently; restart
is unchanged. The edits are not manufactured or attributed to an editor/process.
Stored-source ASTs match after removing docstrings, so feature/behavior-change
observation remains unevaluated.

Two live OpenAI calls cost an estimated $0.0023754. One routing answer is retained;
the second completed response fails local answer validation and is withheld,
without replay. Independent review finds an over-specific path claim in the
accepted answer, mostly generic suggestions and a provenance-heavy documentation
summary. These results do not satisfy useful independent opinions/documentation
or whole-project understanding. Remaining live cases stay unevaluated.

The discovered diagnostic gap is repaired: completed answer failures now return
fixed JSON/schema/citation reason codes, separately from provider/configuration
failures, while preserving shared `ReasoningError` compatibility. Model text,
provider bodies and JSON decoder exception contexts are withheld; no new advice
or draft is published after validation failure, and no retry is introduced.
Production hashes match over the separate offline/live windows. Concurrent NetOS
changes are preserved and reported separately; no NetOS writes, project code/tests,
production connections, canonical application or service activation occurred.

All **2786 tests**, including 108 second brain cases, eight standalone suites,
seven installed workflows, performance/controller checks and isolated release
preparation pass. Eleven new pytest cases cover safe validation-stage diagnostics,
and the installed brain trial adds a rejected-citation case (21 operations / 42
guard checks, six synthetic HTTP requests, zero live requests). Original private
NetOS session status remains readable without changing retained bytes/mtimes.
The initial full-suite permission fixture was masked by the validation harness's
umask 077; it is retained separately, and the corrected CI-like umask 022 run
passes without runtime/test changes for that harness issue. During this longer
validation window database bytes change, while protected source/canonical/recovery
hashes match. Validation children cannot read/write NetOS or production data;
record the database activity without attribution or restoration. The shorter
offline/live trial database matches do not claim continuous preservation.

### Bounded scopes and NetOS rerun — 12 December

The [scope/excerpt repairs and guarded rerun](second-brain-workflow.md#bounded-scope-repair-and-netos-rerun--12-december-2026)
retain the original pinned project root and fixed budgets. Explicit persisted
file/directory selections report scoped coverage, missing paths and omitted
boundary entries. Legacy session records remain readable without rewriting.
Deterministic ranked windows reach relevant later code, with exact citations and
visible file/window omissions; a filename match remains usable across packet caps.

The NetOS root-bound session observes 21 supported files / 239,853 bytes across
console source, frontend, setup/docs and a console test. Two natural-language
previews now select routing/GET handlers and rejection/Host/bind boundaries;
20 excerpts independently match source hashes and lines. Thirteen guarded CLI
operations, six offline observations, restart, unchanged reuse and private-note
draft invalidation pass. No source edit was manufactured. All observed source
manifests and protected production database/source/canonical/recovery hashes
match in the measured trial. Two concurrent NetOS `build` additions are retained
separately without attribution or restoration; full-tree equality is not claimed.
The longer implementation-window comparison separately records changed database
bytes and matching protected source/canonical/recovery hashes, without restoration
or process attribution; the database hash match covers the measured trial only.

All **2775 tests**, including 101 second brain cases (40 added), eight standalone
suites, seven installed flows and isolated release checks pass. The expanded
installed trial checks root-bound source/document/test scopes, whole-scan refusal
and late multi-window excerpts through 20 CLI operations / 40 audit self-checks.
NetOS writes, project code/test execution, production connections/registrations,
live requests and service activation remain zero in the real-project pilot.
Useful model opinions, actual coding-change observation, reviewed documentation
application and conversational/proactive integration remain subsequent work.

### NetOS read-only second brain pilot — 12 December

The operator selected NetOS with an explicit prohibition on all writes inside
the project. Whole-project initialization refused with
`PROJECT_TEXT_BUDGET_EXCEEDED`; no partial snapshot was published. An independent
diagnostic found 568 eligible files and 4,625,641 bytes after exclusions, beyond
the first slice's 200-file and 512,000-byte limits. No budget was bypassed.

A separately labelled `console_api` component session covers seven files and
67,679 bytes. Thirteen CLI operations, 26 audit self-checks, seven independently
checked source citations, restart, unchanged-refresh reuse and private draft
verification pass. Six bounded observations completed without source changes or
model calls. A private checkpoint note invalidated the old draft; its replacement
verified current. No NetOS source edit was manufactured to test change handling.

Initial full-tree manifests matched 63,140 entries and 1,089,552,506 hashed bytes.
The longer interval separately observed 714 added entries under `build` and
changed metadata on that directory; every entry outside `build` matched. Preserve
those concurrent artifacts without attributing them to a process or restoring
data. CLI children had macOS sandbox write confinement to external private
storage plus audit tripwires; no NetOS writes, code/tests, provider requests,
production connection/registration or service activation occurred in this pilot.

The pilot does **not** establish whole-project assistance or model advice quality.
The natural-language console question selected `server.py` lines 1–40, omitting
later relevant method handlers. Offline drafts remain inventories. Separate
static inspection found conflicting developer setup/version/status documentation;
review proposals stay private and unapplied. Next implement explicit persisted
bounded scopes under the original root, visible coverage/omissions and improved
multi-match excerpts, then repeat the real coding-session trial. Retain existing
source, packet, history and cost limits. See the
[pilot evidence and limitations](second-brain-workflow.md#netos-read-only-pilot--12-december-2026).

### New-project second brain first slice — 11 December

[Second brain sessions](second-brain-workflow.md) implement the next selected
product milestone's first slice: explicit project folders outside or inside the
vault, private fresh source snapshots, retained operator notes, bounded foreground
watch, opt-in source-linked advice and review-only Markdown documentation drafts.
Watch can refresh offline drafts while the operator codes; it makes no model
calls and reports deferred scans without claiming freshness. Draft verification
checks private bytes and current source context; source/note changes stale older
drafts. In-flight context changes withhold advice. Model findings and supplied
notes grant no implementation or execution authority.

The session does not register production projects, open production SQLite, edit
project/canonical files or activate services. Sources and private roots are
confined and bounded; exclusions, coverage, immutable history and stop conditions
remain visible. This is a tested CLI pilot foundation. Real-project usefulness,
exact reviewed documentation application and proactive/conversational integration
remain the next stages; this does not close milestone 4.

All **2735 tests**, including 61 new workflow cases, eight standalone suites,
seven installed flows, processing/controller checks and isolated release
preparation pass. The guarded installed trial preserves database main/WAL bytes,
106 protected sources, three canonical notes and 3117 recovery files within its
measured window. Background database activity during the longer implementation
interval is recorded separately without restoring data. OpenCode's resumed
review returned `provider.quota` (HTTP 429); recorded local review and directly
verified Git publication are the roadmap fallback.


### FREYA/ProfileOS source-association inspection — 11 December

[Association review](source-association-review.md) records exact, alias-free
manifests for four FREYA document/artifact files and two ProfileOS chat exports.
The operator selected absent targets `Notion/FREYA/FREYA.md` and
`Notion/ProfileOS/ProfileOS.md`. Independent checks preserve file boundaries,
source hashes, supplemental artifact roles and unverified speaker authority.
Private preparation leaves non-request tables intact. Disposable acceptance
refuses the stale second request; re-preparation is required. All 392 copied
historical plan payloads remain intact but fail the changed-catalog check, and
all five simulated project inventories exclude catalog-stale cached evidence.
Separate synthetic clarified APPENDs remain blocked by new-project write scope.

Database main/WAL bytes, 106 sources, three canonical notes and 3117 recovery
files matched within the guarded inspection window; both targets remain absent.
All **2674 tests and eight standalone suites pass**. No production request,
registration, reprocessing, canonical/recovery write or activation occurred.
Next is coordinated registration and bounded reprocessing review, including
fresh source hashes, request sequencing and global cache/plan invalidation.
Production acceptance remains separate; FMDS, cache cleanup and longer trials
remain open. OpenCode review returned `provider.quota` (HTTP 429); the roadmap
fallback uses recorded local review and directly verified Git publication.

### Finder metadata exclusion and format diagnostics — 10 December

[Eligibility diagnostics](source-eligibility-diagnostics.md) fix exact `.DS_Store`
basename exclusion before pipeline content scanning/extraction. Read-only context
adds current filename-based `extraction_eligibility`, excludes metadata, ignored
paths and unsupported formats from every evidence kind, and retains raw rows,
counts, cached classification/status, plan/review history and existing hash checks.
Native conversation JSON retains its separate validation; generic JSON, PDF and
ZIP remain unsupported. No migration, extraction refresh or source association
is part of this change.

A fresh installed comparison preserves exact search results and inventory totals
across UsageOS, ResearchOS and StudioOS while identifying two metadata records
and 47 unsupported formats. Database main/WAL bytes, 106 sources, three canonical
notes and 3117 recovery files matched over that comparison window. No production
write or service activation occurred. All **2674 tests**, eight standalone suites,
fresh-install checks, seven installed flows, processing budgets and isolated
release preparation pass. The later
[association review](source-association-review.md) records independently inspected
FREYA/ProfileOS drafts; production acceptance remains separate. FMDS remains
pending provenance and planning review. OpenCode review returned `provider.quota`
(HTTP 429); recorded
local review and directly verified Git publication provide the roadmap fallback.
Cache cleanup and longer unattended trials remain open.

### Source ownership and extraction eligibility review — 10 December

[Source review](source-eligibility-review.md) inspected all seven uncached files
and the three legacy metadata/PDF records without production writes. The seven
files are readable and match their discovery hashes; ambiguous entity resolution
stops the pipeline before extraction. Four are FREYA audit artifacts, two are
ProfileOS exports and one is an FMDS planning draft. Their eleven trial-inventory
appearances are incidental mentions, not accepted ownership or current facts.
Generic result JSON has no fact parser; the PDF has no text parser and exceeds
the verification limit. Finder `.DS_Store` misses the intended suffix noise rule.

Database main/WAL bytes, 106 sources and three canonical notes matched across the
inspection window. No association, ingestion, cache, review or service change
occurred. The review defines desired metadata/unsupported-format presentation;
the subsequent [diagnostics change](source-eligibility-diagnostics.md) implements
that presentation and exact Finder-basename exclusion. Independently inspected
FREYA/ProfileOS associations remain next. FMDS remains pending provenance/planning review.
The review does not authorize production cache cleanup or close milestone 4.

### Read-only existing-project shadow evaluation — 10 December

[Shadow evaluation](shadow-evaluation.md) observed UsageOS, ResearchOS and StudioOS
eleven times over 300.304 seconds. All 33 observations passed. Before/after checks
of that measured trial window matched database main/WAL bytes, 106 distinct sources
and three canonical notes; later database activity is recorded separately. Eight
disposable-fixture guard checks passed; the trial made no model calls, production
data writes, review decisions or service activation.

The real inventory exposes unresolved evidence quality: seven distinct files lack
extraction snapshots (eleven entries across overlapping project inventories), two
Finder metadata records are cached, and one PDF exceeds the source-byte limit.
Verified retrieval now names absent snapshots `SNAPSHOT_UNAVAILABLE` instead of
claiming a disk change, without reading those sources or granting evidence
authority. A fresh installed comparison preserves exact result hashes and totals.
The 20 candidate/one historical-fact literal-query hits do not establish current
implementation. All inventory entries still require review; no explicit source
associations were accepted. The later [ownership/extraction-eligibility
review](source-eligibility-review.md) records the seven files and remaining
diagnostic work. Longer maintenance trials and
milestone 4 remain open. The [private machine-local evidence](/Users/yoboxo/freya_backups/read_only_shadow_20261210/validation.json)
requires access to this operator's machine and is separate from the checkout.

### Reviewed source-document maintenance (milestone-4 slice) — 10 December

[Document maintenance](document-maintenance.md) adds a separate offline operator
workflow for one exact Markdown replacement inside an explicitly accepted
repository. An immutable plan binds original/result bytes, exact diff, catalog,
paths, identities and basic mode/group. Applying requires its inspected hash and an
explicit assertion of exclusive source/catalog access. Advisory directory/file
leases coordinate participating FREYA writers; arbitrary external writers must
be stopped. Model selectors, task sequences and execution queues cannot admit
this source-writing schema.

Private staging, durable write intent, atomic replacement, directory fsync and
independent read-back precede the success receipt. Stale/conflicting previews
fail without source changes. Failed or interrupted writes are never automatically
retried, rolled back or adopted. Read-only reconciliation distinguishes byte
observations from completion authority; unavailable coverage is partial and
unsuccessful. Completed replay remains historical and local. ACLs, user xattrs,
file flags and other unsupported metadata are refused; basic mode/group and bytes
outside the exact replacement are preserved. New inodes/timestamps and macOS
bookkeeping metadata are expected.

All **2637 pytest tests**, including 80 document regressions, and eight standalone
suites pass. A constrained fresh install, seven installed flows, processing
budgets, the 20-cycle controller evaluation and isolated release preparation pass.
The installed three-project document trial confirms exact reviewed edits,
stale/conflicting preview refusal, a fresh preview preserving an external edit,
historical replay and a missing success receipt remaining unadopted. Evidence:
[validation report](/Users/yoboxo/freya_backups/document_maintenance_20261210/validation.json).

No production document edit, service activation, canonical operation, model call
or old recovery rewrite is part of this rollout. This closes a manual source-edit
pilot, not unattended document maintenance or milestone 4 as a whole. Broader
editing, authenticated review integration and longer production evaluation remain open.

### Shared planning reservations (milestone-4 slice) — 9 December

[Planning budgets](planning-budgets.md) introduce explicit, private, vault-bound
USD/request caps shared by participating model asks across projects and processes.
Both providers reserve the full configured input/output token ceilings, including
retry capacity, before any token-count or generation request. Exact rational
arithmetic rounds upward to integer nanodollars. Existing per-request gates and
task/queue schemas remain unchanged. The opt-in `--budget-dir` is supported by
project reasoning and the three model-backed task preparation commands.

**2557 pytest tests pass**, including 74 new reservation regressions. The fresh
installed three-project trial keeps an ambiguous timeout charged and rejects an
exhausted fourth ask before token counting. Six competing processes admit exactly
two requests into a two-slot ledger. Eight standalone suites, all six installed
flows, processing budgets and isolated release preparation pass. OpenCode returned
provider.quota (HTTP 429); the recorded local diff review and directly verified
Git publication provide the roadmap fallback.

Evidence: [validation record](/Users/yoboxo/freya_backups/planning_budget_20261209/validation.json)
and [installed budget trial](/Users/yoboxo/freya_backups/planning_budget_20261209/installed-budget-final.json).

Durable append-only reservations and head checkpoints are validated under a
process lease. Failed/ambiguous calls retain the entire reserve; partial writes,
truncated history, unsafe entries and checkpoint mismatches prevent further
admission. There is no reset, refill, automatic repair, refund or settlement.
Inspection and offline/execution flows create no reservations. The local ledger
does not enforce provider invoices, current pricing, external calls or independent
ledgers. No production activation, canonical operation, credential access or
recovery rewrite is part of this slice. Reviewed source-document maintenance,
longer production evaluation and unattended execution remain open.

### Repeated three-project controller evaluation (milestone-4 slice) — 8 December

[Controller evaluation](controller-evaluation.md) adds an installed, offline
command with 1–30 temporary cycles across three explicitly registered fixture
projects. Each cycle scopes a model-selected JSON check and evidence brief,
binds claimed continuations to priorities and observes normal execution,
cancellation, admission-budget exhaustion, lost queue receipts or invalid JSON.
Source changes between cycles must invalidate earlier result verification with
the expected stale-source code. Independent checks, exact bindings and immutable
history remain in force; only still-prepared targets enter an explicit new queue.

The real OpenAI client and selection validators use a closed in-memory transport
and explicit synthetic credential. Exact cost-ceiling admission and below-ceiling,
retry-reserve and token-capacity rejection exercise existing per-request gates.
Observed simulated cost/token counters remain separate from zero live requests
and spending. Execution, verification, reporting and replay add no model calls.
This does not add a durable shared planning budget across separate requests or
provider invoice enforcement. Exported user-role decisions retain unverified
metadata authority; the trial does not authenticate roles or establish project
implementation facts.

**2483 pytest tests pass**, including 37 evaluation regressions covering all five
scenarios, the 30-cycle bound, real queue/reporting behavior under injected faults,
closed transport, cost gates, observed counters, stale-error specificity, source,
database and history preservation, cleanup, report privacy/limits and safe CLI
output. A fresh installed 20-cycle trial observed 60 targets: 56 independently
verified successes and four expected failed-child diagnostics. Four completed
targets with lost queue receipts remained unadopted; 32 untouched targets ran only
through explicit new queues. Forty cost and twenty token probes rejected before
generation. Main/WAL database hashes, logical state and source bytes remained
unchanged during controller work, and earlier task history remained unchanged
across cycles. Eight standalone suites, all five installed flows, processing
budgets and isolated release preparation pass. CI now runs all five scenarios in
every supported Linux/macOS and Python 3.10–3.14 combination.

No production activation, canonical operation, live credential use or production
recovery rewrite occurred. This is a multi-cycle synthetic evaluation, not an
unattended wall-clock production trial. Optional [shared planning reservations](planning-budgets.md)
are now available; source-document maintenance, longer production evaluation and
unattended execution remain open.

Evidence: [validation record](/Users/yoboxo/freya_backups/controller_evaluation_20261208/validation.json)
and [installed controller trial](/Users/yoboxo/freya_backups/controller_evaluation_20261208/installed-controller.json).

### Cross-project queue status and reporting (milestone-4 slice) — 7 December

[Queue reports](queue-reporting.md) add read-only `report-queues --queue` for one
to ten explicit execution-queue v1/v2 IDs. Under each queue's ordinary and control
leases, existing validators check plans, journals, timing and cancellation. The
compact redacted report binds exact observed plan/journal hashes, project/goal
labels, recorded stops, next inspection steps, priorities and recorded budgets.
It groups durable completion receipts, admissions without completion receipts and
entries without admission receipts. These are historical observations; all target,
result, source and lineage freshness remains NOT_CHECKED. Reports open no target,
child, ancestor, source, live registry, model, clock or network.

Project totals count available queue-entry occurrences. Repeated target IDs are
flagged with separate queue/plan bindings and receipt categories, preserving an
older queue's missing admission alongside another queue's completion. No history
is merged and no current untouched-work or rescheduling authority is inferred.
Snapshots are coherent per queue, not atomic across queues. Busy/missing/invalid
or unsupported queues produce bounded unavailable rows without unvalidated plan
content. Valid observations remain visible, while PARTIAL reports exit 2.
REPORTED/exit 0 describes full observation coverage, including stopped outcomes.
A deterministic hash binds the redacted report; encoded output is bounded.

**2446 pytest tests pass**, including 101 new regressions for eligible successor
schemas, both queue versions, three registered fixture projects, priority order,
all recorded state boundaries, actual interruption windows, partial coverage,
closed forged schedules/receipts, exact hashes, overlap counts, queue leases,
input/output bounds, clock/target-free reads and missing-workspace refusal. Eight
standalone suites, four installed CLI flows, constrained fresh installation and
dependency checks, processing budgets and isolated release preparation pass.
The installed trial reports success, recovery and budget stops together, preserves
overlapping histories, checks deterministic hashes and partial-coverage exit codes
in fresh CLI processes, and preserves source/database fingerprints.

OpenCode returned provider.quota (HTTP 429); local diff review and directly
verified Git publication provide the roadmap fallback. No production activation,
canonical operation, credential access or old recovery-history rewrite occurred.
A [repeated synthetic three-project evaluation](controller-evaluation.md) is now
available. Shared planning budgets, a longer production trial, discovery and
unattended execution remain open.

Evidence: [validation record](/Users/yoboxo/freya_backups/queue_reporting_20261207/validation.json)
and [installed task trial](/Users/yoboxo/freya_backups/queue_reporting_20261207/installed-task.json).

### Explicit priorities and elapsed admission budgets (milestone-4 slice) — 6 December

[Queue scheduling](queue-scheduling.md) adds opt-in execution-queue v2 through
`prepare-execution --max-seconds`, with optional per-target `--priority` values.
Priorities 0–9 run higher first, with stable input order for ties. The inspected
hash binds priorities, original positions, full target plans and a 1–3600 second
budget. Existing v1 queues retain their format and behavior. The three-target,
nine-child and full historical continuation limits remain unchanged.

A monotonic clock limits new target admissions, checked before target access and
again immediately before the durable admission receipt using one shared sample.
An admitted target may finish its bounded children and independent verification
after the deadline. Later unadmitted targets remain untouched when the queue
records terminal BUDGET_EXHAUSTED; all completed targets still yield success.
Cancellation takes precedence at the same check. Failures and uncertain results
retain their own causes. Every interrupted run requires inspection without
starting another clock or resuming actions. Replay stays local, remaining-target
freshness is NOT_CHECKED, and only a new explicit queue authorizes untouched work.

**2345 pytest tests pass**, including 103 new regressions for all supported
successor routes, stable priorities across three registered fixture projects,
exact deadline boundaries, precheck/verification time, admitted-target overrun,
cancellation, clock failures, interruption windows, forged schedules/timing,
leases and bounded service reads. The 236-case execution/restart compatibility
subset passes. Eight standalone suites, four installed CLI flows, fresh constrained
installation/dependency checks, processing budgets and isolated release preparation
pass. The installed priority/budget trial preserves source/database fingerprints,
replays a stop in a fresh process and explicitly requeues only untouched work.
OpenCode review returned a quota error (HTTP 429); local diff review and direct Git
publication verification provide the documented fallback.

No production activation, canonical operation, credential access or old production
recovery-history rewrite occurred. This is an explicit operator scheduling policy;
[cross-project queue reporting](queue-reporting.md) is now available. A longer
representative trial remains open, along with cost budgets, discovery and unattended execution.

Evidence: [validation record](/Users/yoboxo/freya_backups/queue_scheduling_20261206/validation.json)
and [installed task trial](/Users/yoboxo/freya_backups/queue_scheduling_20261206/installed-task.json).

### Bounded execution of inspected successors (milestone-3 slice) — 5 December

[Execution queues](execution-queue.md) add `prepare-execution` for one to three
explicit prepared continuation v9/v11/v12 task/plan/journal bindings. Their full
immutable plans preserve project intent and all historical caps. Duplicate or
overlapping work refuses before creation; preparation performs no child action.
The inspected queue hash grants only those fixed target runs, at most nine child
actions, with independent target verification before durable completion receipts.
The target journal lease remains held through admission, normal guarded execution,
verification and queue receipt publication. Changed targets and competing queues
cannot silently adopt completed work under old prepared hashes.

Failure, uncertainty or verification errors stop later targets. Cooperative queue
cancellation uses its control lease and stops later target admissions; current
target cancellation separately stops its later child admissions. Every interrupted
queue requires inspection without target access or action resumption, including
success before a lost queue receipt. Operators inspect target results and prepare
a new explicit queue for only untouched work. Terminal replay is local; explicit
verification binds terminal journals and freshly checked results. Reconciliation
remains read-only with NOT_CHECKED result/lineage freshness.

**2242 pytest tests pass**, including 130 new regressions covering all supported
successor routes, fixed mixed order, action limits, exact prepared bindings,
disjointness, changed claims/history/prefix/suffix, leases through execution and
verification, every queue/target journal crash boundary, competing queues,
cancellation, partial failure, unverified results, closed forged plans/journals,
byte limits, bounded GETs and local replay. The 321-case sequence/claimed/restart
compatibility subset passes. The installed CLI trial executes a two-target queue,
independently verifies it, then exercises a completed target whose queue receipt
was interrupted. Fresh processes require inspection, preserve outputs and execute
only the untouched target in a new explicit queue. Eight standalone suites, four
installed CLI flows, constrained fresh installation/dependency checks, processing
budgets and isolated release preparation pass.

No production activation, canonical operation, credential access or old production
recovery-history rewrite occurred. Fixed operator ordering was subsequently extended
with [explicit priorities and elapsed admission budgets](queue-scheduling.md). Unattended
scheduling and automatic resumption of partly executed actions remain open.

Evidence: [validation record](/Users/yoboxo/freya_backups/execution_queue_20261205/validation.json)
and [installed task trial](/Users/yoboxo/freya_backups/execution_queue_20261205/installed-task.json).

### Claimed continuation for original and legacy chains (milestone-3 slice) — 5 December

[Claimed continuation](claimed-continuation.md) adds explicit
`prepare-continuation --claimed` and v12 for safely stopped original v1–v4,
legacy v5/v6 and repeated claimed sources. Its flat four-source allowance includes
all legacy history. Root intent, exact admitted successful prefix and untouched
child bindings remain fixed; failures and uncertain work receive no retry or
replacement authority. New immutable generic successor claims support idempotent
publication and refuse competing legacy policies. Historical unclaimed edges
remain fully checked without retroactive claims or old plan/journal rewrites.

The restart coordinator now routes these sources to exact v12 previews, retaining
its three-publication cap and zero child actions. Newly completed admitted work
cannot alter the inspected preview. Publication interruption returns the same
durable successor; each successor requires separate inspection and its execution
hash. Read-only reconciliation distinguishes local eligibility, exhausted depth
and existing successors while preserving NOT_CHECKED freshness/lineage.

**2112 pytest tests pass**, including 138 new regressions covering all original
schemas, mixed v5/v6 histories, shared bounds, exact admissions, immutable claims,
forged policy switches, legacy siblings, all ancestor/control/member leases,
both claim crash windows, cancellation/fail-stop, bounded service GETs and local
completed replay. The 389-case legacy/replacement compatibility subset passes.
The installed original and v5→v6 trial interrupts after claim durability, resumes
through a fresh CLI, proves no child action before separate execution and preserves
old histories without ancestor claim backfill. Eight standalone suites, four
installed CLI flows, constrained installation/dependency checks, performance
budgets and isolated release preparation pass. OpenCode returned quota HTTP 429;
local diff review and verified Git fallback apply.

No production activation, canonical operation or production recovery-history
rewrite occurred. Bounded execution of explicitly inspected successor hashes was
added subsequently through [execution queues](execution-queue.md); automatic
child restart remains open.

Evidence: [validation record](/Users/yoboxo/freya_backups/claimed_continuation_20261205/validation.json)
and [installed trial](/Users/yoboxo/freya_backups/claimed_continuation_20261205/installed-task.json).

### Bounded restart preview coordination (milestone-3 slice) — 5 December

[Restart coordination](restart-coordination.md) adds `prepare-restart` with one to
three explicit v7–v11 source plan/journal bindings. A separate restart-task v1
stores the exact ordered continuation previews. Running the inspected batch hash
publishes continuations only, rechecking each complete preview under its existing
historical/current child and ancestor/control leases. Both failed attempts,
original intent and all replacement/continuation caps remain bound. Newly
completed admitted work cannot silently change the inspected preview. Concurrent
batches adopt only an exactly matching immutable successor.

Exact durable admission/publication receipts allow interrupted preview publication
to resume after journal/claim crash boundaries without child actions. Failures
stop later admissions and preserve already published previews; cooperative
cancellation works through the control lease while the batch journal is held.
Completed replay is local and ancestor-independent. Explicit verification checks
publication/history/fresh prefix, reports successor states separately and keeps
child results NOT_VERIFIED. Child execution still requires each successor's
inspected hash. Original/v5/v6 coordination was added subsequently through the
[claimed continuation policy](claimed-continuation.md); automatic child restart remains open.

**1974 pytest tests pass**, including 106 new regressions covering all schema
routes, order/bounds, changed source and
preview data, caps, leases, claim races, journal/publication crashes, cancellation,
partial failure, closed forged journals/plans, byte limits and bounded fresh GETs.
The installed trial interrupts after successor-claim durability, resumes through a
fresh CLI process, reuses that successor and proves no child action before
separate explicit execution. Historical plans/journals/reports and source/database
fingerprints remain intact. Eight standalone suites, four installed CLI flows,
constrained fresh installation/dependency checks, budgets and isolated release
preparation pass. OpenCode returned quota HTTP 429; local review and verified Git
fallback apply. No production activation, canonical operation or production
recovery-history rewrite occurred.


### Safe continuation after continued replacement (milestone-3 slice) — 5 December

[Post-replacement continuation](post-replacement-continuation.md) adds explicit
`prepare-continuation --continued-replacement` and v11 for safely stopped v10/v11
work. Earlier safe stops and new sources share the original four-source limit;
both replacements stay consumed. The complete v10 failure/continuation lineage,
owned reports, claims and fresh successful prefix remain pinned. Only the exact
untouched suffix runs. All unique historical/current child and ancestor/control
leases remain held, one immutable claim prevents sibling successors, and both
publication crash windows preserve inert-orphan/same-successor behavior.
Completed replay stays local and ancestor-independent; explicit verification
rechecks the full history. Reconcile reports local eligibility separately from
NOT_CHECKED lineage/freshness and never executes restart work.

**1868 pytest tests pass**, including 116 new regressions covering old/new depth,
original roots and selection,
brief/JSON failures and confirmed recovery, exact interrupted admissions, prefix
growth, changed history/claims, all leases, forged plans, crashes, byte bounds,
cancellation, fail-stop and no-network replay. The installed fresh-process trial
cancels v10 after a failed v9, stops a first v11 and completes its successor while
preserving historical plans/journals/diagnostics/claims and source/database
fingerprints. Eight standalone suites, four installed flows, constrained fresh
installation/dependency checks, budgets and isolated release preparation pass.
OpenCode returned quota HTTP 429; local diff review and verified Git fallback
apply. No production activation, canonical operation or recovery-history rewrite
occurred. Automatic restart orchestration remains open.


### Remaining replacement after continuation failure (milestone-3 slice) — 4 December

[Continued replacement](continued-replacement.md) adds explicit
`prepare-replacement --continued` and v10 plans for an exact admitted failed local
child in v9. The original v7/v8 anchor must have used exactly one replacement;
this consumes the remaining allowance within the original two-replacement total.
The complete failure/continuation lineage, historical owned reports, immutable
claims and verified prefix remain pinned. Only a fresh candidate for the same
intent and the exact untouched suffix run. All unique ancestor/control/member
leases remain held; one immutable successor claim prevents competing attempts.
Completed replay stays local and ancestor-independent, while explicit verification
rechecks the full history and fresh evidence. No existing policy can reset v10.

**1752 pytest tests and eight standalone suites pass**, including 96 new cases,
343 focused legacy compatibility cases, four fresh installed CLI flows,
constrained installation/dependency checks, performance budgets and isolated
release preparation. The installed trial fails v9 after a stopped one-hop v8,
fixes only a fixture input and completes v10 while preserving historical
plans/journals/diagnostics/claims and source/database fingerprints. It also proves
cross-process ancestor lease refusal and idempotent current-state preparation.
OpenCode returned quota HTTP 429; local diff review and verified Git fallback
apply. No production activation, canonical write or recovery-history rewrite
occurred. Safe continuation after v10 and automatic restart execution remain open.


### Inspected continuation for replacement chains (milestone-3 slice) — 4 December

[Replacement-aware continuation](replacement-continuation.md) adds explicit v9
previews for safely cancelled/interrupted v7/v8 chains and later v9 stops. It
retains all failed replacement snapshots, owned historical reports and original
claims, verifies the complete successful prefix and runs only the exact untouched
suffix. Unflushed child success requires its exact admitted boundary and fresh
verification. One durable continuation successor per source and a flat four-source
limit prevent sibling preparations or unbounded continuation. Existing replacement
limits and legacy continuation policies remain intact. All unique historical/
current child and ancestor/control leases remain held through publication and
execution; completed replay is local and ancestor-independent.

**1656 pytest tests and eight standalone suites pass**, including 88 new cases,
four fresh installed CLI flows, constrained fresh install/dependency checks,
performance budgets and isolated release preparation. The installed trial cancels
a second v8 replacement, continues it through two explicit v9 stops and verifies
successful suffix completion while preserving diagnostic reports, plans/journals,
claims and source/database fingerprints. Read-only restart eligibility also checks
cancellation presence, admission and depth while retaining NOT_CHECKED freshness.
OpenCode returned quota HTTP 429; local diff review and verified Git fallback
apply. No production activation, canonical write or recovery-history rewrite
occurred. Further replacement after v9 failure and automatic restart execution
remain open.

### Bounded repeated local replacement (milestone-3 slice) — 3 December

[Repeated replacement](repeated-replacement.md) adds opt-in v8 plans with at most
two local replacement hops total, counting a prior v7 hop. Flat source/failure
receipts reconstruct each exact admitted failure edge, preserve the root goal
and original local request/selection scope, and accumulate a freshly verified
prefix. One durable successor claim per source prevents sibling attempts; all
unique ancestor/control/historical/current child leases stay held through
publication and execution. Both failed replacements and later failed local steps
are supported. Historical success is never replaced. Completed replay remains
local and ancestor-independent; explicit verification checks the full lineage.

**1568 pytest tests and eight standalone suites pass**, including 89 new cases,
four fresh installed CLI flows, constrained fresh install/dependency checks,
performance budgets and isolated release preparation. The installed task trial
fails an original and first replacement, then completes the second after an
explicit fixture input fix. It proves idempotent preparation, cross-process
ancestor lease refusal and unchanged historical plans/journals/diagnostics plus
source/database fingerprints. OpenCode returned quota HTTP 429; local review and
verified Git fallback apply. No production activation, canonical operation or
production recovery-history rewrite occurred. Replacement-aware continuation
for safely stopped chains and automatic restart execution remain open.

### Inspected local child replacement (milestone-3 slice) — 3 December

[Child replacement](child-replacement.md) adds v7 previews for one admitted failed
or confirmed recovered brief/JSON child in an original v1–v4 sequence. The parent
project/goal, freshly verified completed prefix, original selection request and
exact untouched suffix remain bound. JSON inputs may refresh without changing
paths or repository/catalog scope. Historical successes are never replaced; an
owned failed JSON report can remain as unchanged evidence. One create-only
successor claim per source bounds this initial policy to one replacement hop.
All source/control/original-child/candidate leases stay held through publication
and fresh execution. Cancellable fail-stop execution runs only new work. Replay
is local; explicit verification also rechecks source history and freshness.

**1479 pytest tests and eight standalone suites pass**, including 77 new cases,
four installed CLI flows, constrained fresh install/dependency checks, budgets
and isolated release preparation. The installed task trial performs a failure →
explicit fixture fix → replacement across fresh CLI processes, proves busy-source
refusal and idempotent preparation, and preserves old parent/prefix/failed-child
plans, journals and diagnostics plus source/database fingerprints. Local review
closed a full candidate-binding check in repeated preparation. OpenCode returned
quota HTTP 429; local review and verified Git fallback apply. No production
activation, canonical write or recovery-history rewrite occurred. Multi-hop
replacement, other tool policies and automatic restart execution remain open.

### Explicit bounded GitHub check retries (milestone-3 slice) — 3 December

[Service retries](service-retries.md) add offline v3 previews for eligible
transient GitHub check failures or confirmed owned-output recovery. Exact source
plan/journal snapshots, original catalog/request/profile/tools and selected goal
bind each new inspected task. Create-only successor claims prevent sibling
attempts and cap the supported chain at two retries. All ancestor/control leases
remain held through fresh reads and result journaling. Interrupted preparation
leaves either an inert orphan or a discoverable existing successor. Completed
replay remains local; explicit verify checks lineage and fresh remote metadata.

**1402 pytest tests and eight standalone suites pass**, including 63 new cases,
four fresh installed CLI flows, budgets and isolated release preparation. The
installed service trial performs two offline fresh-process retry previews after
synthetic HTTP 429/503 failures, then completes and verifies the final check.
It proves process-level source leases, idempotent preparation, no-network replay
and unchanged ancestor plans/journals/claims, source files and database. OpenCode
returned quota HTTP 429; local review and verified Git fallback apply. Production
was not activated; no canonical write or recovery-history rewrite occurred.
This is a read-only service retry policy. General child replacement, other tool
retry policies and automatic restart execution remain open milestone-3 work.

### Durable presentation preferences (milestone-3 slice) — 3 December

[Preferences](durable-preferences.md) persist two typed presentation settings in a
private vault-bound store outside project evidence: response detail and suggestion
visibility. Global defaults and accepted-project overrides have hash-linked audit
revisions, inspected-head updates, nonblocking leases and atomic publication.
Explicit `--preferences-dir` reasoning captures and hashes only the effective
presentation snapshot, separately from citations. Suggestion omission is enforced
locally; evidence authority, unknowns, providers/budgets and task execution stay
under their existing contracts. No preferences are inferred from chats or models.

**1339 pytest tests and eight standalone suites pass**, including 65 new cases,
four fresh installed CLI flows, budgets and isolated release preparation. A
cross-process trial persisted global/project overrides, refused a stale update
and applied them through synthetic OpenAI transport while preserving citations,
unknowns, preference history, source files and the project database. OpenCode
returned quota HTTP 429; local review and verified Git fallback apply. Production
was not activated; canonical notes and recovery history were not touched. Child
retry/replacement policy and automatic restart execution remain open. The pilot's
32 active scopes, 256 revisions and 256000-byte limits require explicit future
migration rather than automatic history pruning.

### Bounded repeated continuation and restart inspection — 3 December

[Repeated continuation](repeated-continuation.md) adds opt-in v6 previews with at
most four stopped ancestor sequences, including migration from v5. Flat receipts
bind all ancestor snapshots, original goal/order and verified completed prefixes;
every boundary requires durable parent admission. Preview and pre-action checks
hold all ancestor/control/child leases and verify each completed child once.
Only untouched suffix actions run. Legacy v5 retains its one-hop contract.
Read-only `reconcile` reports stored restart state and next steps without actions,
freshness verification, recovery or journal changes.

**1274 pytest tests and eight standalone suites pass**, including 48 new cases,
fresh installed CLI chains, budgets and isolated release preparation. An installed
cross-process trial cancelled twice during active work, completed only the final
untouched JSON check, verified all outputs and replayed. Ancestor/prefix records,
source files and database stayed unchanged. OpenCode returned quota HTTP 429;
local review and verified Git fallback apply. No production activation or
canonical/recovery-history change occurred. Automatic restart execution,
child retries/replacements and durable preferences remain open milestone-3 work.

### Inspected sequence continuation (milestone-3 slice) — 3 December

[Continuation](sequence-continuation.md) prepares a new cancellable v5 plan for the
exact untouched suffix of a cancelled or safely interrupted v1–v4 sequence.
Source plan/journal/cancellation hashes, original goal/order and fresh prefix
verification bind preparation and pre-action checks under source/control/all-child
leases. An admitted child with an unflushed parent success receipt is adopted only
after independent verification; uncertain/failed/recovered children are rejected.
Source history stays intact. Execution, cancellation and no-network replay use
existing fixed task boundaries; one remaining child is supported.

**1226 pytest tests and eight standalone suites pass**, including 41 new cases,
fresh installed CLI flows, budgets and isolated release preparation. A fresh-process
trial cancelled after one JSON check, prepared and executed the remaining two,
verified all three outputs and replayed with unchanged source/prefix journals,
source files and database. OpenCode returned quota HTTP 429; local review and
verified Git fallback apply. No production activation or canonical/recovery-history
mutation occurred. Repeated continuation from v5, automatic restart, child retries
and durable preferences remain open.

### Cooperative sequence cancellation (milestone-3 slice) — 3 December

[Cancellation](sequence-cancellation.md) adds opt-in v3/v4 sequence plans and an
immutable hash-bound request. A separate control lease serializes acknowledgement
with step admission without taking the active execution lease. An admitted child
may finish; later admissions observe the request and stop. Cancelled parents do
not resume, uncertain children still require recovery, and late requests cannot
rewrite successful history. Default v1/v2 contracts remain exact.

**1185 pytest cases and eight standalone suites pass**, with 30 new cases, fresh
installed CLI flows, budgets and isolated release preparation. A real installed
CLI request from another process stopped a three-check sequence after its first
admitted task, leaving later tasks PREPARED and source/database bytes unchanged.
OpenCode returned quota HTTP 429; local review and verified Git fallback apply.
No production activation, canonical write or recovery-history change occurred.
This closes cooperative between-step cancellation only; inspected continuation,
restart/resume and broader persistent preferences remain open.

### Model-suggested fixed sequence order (milestone-2 slice) — 2 December

[Sequence ordering](sequence-ordering.md) adds one opt-in bounded OpenAI completion
that permutes exactly the operator's two or three prepared tasks, or clarifies
without a parent. Candidate validation and leases precede credentials; post-request
checks precede persistence. Temporary aliases and fixed descriptions minimize the
prompt. Sequence v2 binds the complete proposal, candidates, goal and budget/usage
receipt, preserving operator v1. Execution/verification/replay call no model and
retain inspected-hash, fail-stop and recovery boundaries.

**1155 pytest tests and eight standalone suites pass**, including 36 new cases,
real-client synthetic transport and installed CLI ordering/clarification flows.
Fresh installation, dependency checks, budgets and isolated release preparation
pass. Live model ordering remains unvalidated without local credential
configuration. No production activation or canonical/recovery-history mutation
occurred. Milestone-3 cancellation/resume remains open.

### Bounded fixed-task sequences (milestone-2 slice) — 2 December

[Task sequences](task-sequences.md) bind two or three prepared child task hashes
in an explicit operator order, with a new strict parent schema. All children must
be PREPARED in one project/vault/workspace. Every child lease and plan validation
is acquired before the first action; existing backend actions and verifiers run
under those held leases. Durable ordered receipts, fail-stop behavior and bounded
resource counts prevent later actions after a failed or uncertain step. Completed
replay verifies child artifact integrity without actions or networking; interrupted
parents require inspection and never resume automatically. Earlier successful
outputs remain available; this is not an atomic rollback transaction.

**1119 pytest cases and eight standalone suites pass**, including 77 new cases,
all mixed orders and eight existing child schemas, concurrency, receipt/hash
binding, interruption and owned child recovery. Fresh installed CLI flows,
processing budgets and isolated release preparation pass. A live JSON → public
GitHub sequence stopped with FAILED on HTTP 403 after the JSON task succeeded;
full successful live execution remains unvalidated. OpenCode returned quota HTTP
429; local review and verified Git fallback are recorded. No production activation,
canonical change or recovery-history mutation occurred. Model-suggested bounded
sequences and milestone-3 cancellation/resume remain open.

### Service checks in scoped goal selection (milestone-2 slice) — 2 December

[Service goal selection](service-selection.md) adds the fixed public GitHub check
to the explicit capability allowlist. Complete operator scope is validated before
credentials; preparation performs no GitHub requests. Selection receipt v2 binds
the catalog, fixed profile and exact remote scope. Selected brief/JSON v3 and
GitHub v2 plans preserve all older schema contracts and require an inspected hash
before execution. Selection can choose one capability or clarify; it cannot supply
arguments or run actions.

**1042 pytest tests and eight standalone suites pass**, with 50 new cases,
fresh installed-package flows, processing budgets and isolated release preparation.
An isolated anonymous selected-service trial passed run, independent verification
and network-free replay with unchanged source/database bytes. OpenAI transport was
tested with synthetic HTTP; live model selection was not exercised because no
local credential configuration was available. Production remains PLAN_ONLY without
activation. Bounded multi-action planning, milestone-3 cancellation/resume and
broader project evaluation remain open.

- [x] Record the baseline, reproduced defects, repair order and post-repair milestones.
- [x] Close R1–R3 and publish validation results.
- [x] Close R4–R5 and R8.
- [x] Close R6–R7 and review the extraction trial.
- [x] Complete the deterministic pipeline's review and operational integration pilot (G1/G4/G5).
- [x] Demonstrate milestone 1's source-linked project assistant with explicit read-only reasoning.
- [x] Demonstrate milestone 2's first create-only file task with independent verification and recovery.
- [ ] Demonstrate milestones 2–4 in sequence.

### First bounded service check (milestone-2 slice) — 2 December

The [public GitHub Actions check](service-checks.md) pins an operator-supplied
repository, run attempt and commit in an offline immutable preview. A run makes
two bounded, credential-free GET requests to one fixed GitHub endpoint, creates
`service.json` in the private task workspace and compares independently fetched
normalized metadata with exact owned-file read-back. Non-success conclusions
retain a verified FAILED report. Completed replay makes no request; interrupted
work requires explicit owned-output recovery. Existing brief/JSON plans and the
two-capability goal selector retain their contracts.

**992 pytest tests and eight standalone suites pass**, with 88 new service cases
and an installed success/failure flow included in the ten-job CI matrix. A live
public FREYA run check succeeded anonymously in under a second, with a
505-byte verified report and unchanged synthetic source database. Processing
budgets and isolated release preparation pass. Production remains PLAN_ONLY
without activation; canonical notes and recovery records are unchanged. This
checks remote run metadata, not job completeness or deployment health. Service
writes, selector expansion, multi-action control and cancellation/resume remain
open.

### Bounded goal-to-task selection (milestone-2 slice) — 2 December

The [goal-preparation workflow](task-selection.md) selects one existing brief or
JSON-check task inside an operator-supplied capability allowlist and exact input
scope. Explicit/single-capability choices are offline; opt-in OpenAI selection
returns only a capability ID and unverified explanation. The prompt excludes
source excerpts, JSON values, file paths and queries. Local schema/scope checks,
fresh candidate snapshots and a backend snapshot match gate preparation.
Version-2 plans hash-bind the original goal, choice, candidate hashes and model
budget/usage receipt; version-1 contracts remain compatible. Actions still need
the inspected expected plan hash and retain independent verification, replay
and recovery with no model calls during execution.

**904 pytest tests and eight standalone suites pass**, including 60 new selection
regressions. The installed CLI smoke flow covers both selected task kinds,
read-back verification, replay and unchanged source/database fingerprints across
the supported ten-job CI matrix. Live selection is not validated in this batch:
no OpenAI credential is configured in the process. The real transport is tested
with synthetic responses. Production was not redeployed and remains PLAN_ONLY.
Selected service contracts, multi-action control and milestone-3 cancellation/
resume remain open.

### First bounded terminal task (milestone-2 slice) — 1 December

The [fixed JSON terminal profile](terminal-checks.md) validates explicitly selected
files under accepted repository associations. Immutable plans bind source/catalog
snapshots, repository/file identities, interpreter and worker hashes, tool schemas
and resource ceilings. A subprocess receives only selected bytes through bounded
pipes, a minimal environment and an inherited task lease. Independent parent
decoding, fresh source checks and owned report read-back gate success. Invalid
JSON retains a verified FAILED diagnostic report; replay never starts another
process. Interrupted work requires explicit recovery, preserving unknown or
changed artifacts. No source edit, model call or canonical operation is available.

**844 pytest tests and eight standalone suites pass**, including 60 new terminal
regressions. A fresh Python 3.14 installation passed dependency checks and both
success/failure CLI flows outside the checkout, including verification and replay;
source/database fingerprints were unchanged. The installed flow now runs in the
ten-job Linux/macOS × Python 3.10–3.14 CI matrix. Processing budgets and isolated
release preparation also pass. OpenCode review returned `provider.quota` (HTTP
429); local diff review and verified normal Git push are the fallback. Production
was not redeployed and remains PLAN_ONLY.

Hosted ARM capacity cancelled the Python 3.14 macOS job before any test step.
Its Intel replacement passed, but a later Python 3.10 ARM job was cancelled for
the same reason. The ten-job Linux/macOS matrix now uses standard macOS 26 Intel
for Python 3.10–3.14. Preceding runs passed ARM Python 3.10–3.13 on the same
application code; the local ARM Python 3.14 trial also passed. Restore hosted ARM
coverage when capacity returns. This preserves check scope without depending on
the unavailable runner pool.

This adds one fixed parser contract. General command/service contracts, model
tool selection and milestone-3 cancellation/resume remain open. It does not run
project code or provide a general OS sandbox.

### First verified project task (milestone-2 slice) — 1 December

The [project-brief controller](verified-tasks.md) now has fixed evidence-read,
create-only artifact and independent verification tool contracts. It prepares an
immutable preview and plan hash, then an explicit run creates one Markdown brief
in a private workspace outside the source vault. Exact read-back, recorded file
identity and a second fresh evidence-packet comparison are required for success.
Per-task leases serialize actions; completed replay never rewrites the artifact
or calls the model. Durable events expose failed/interrupted writes without
automatic replay. Recovery removes only a matching artifact with attested task
ownership, preserving external edits and unconfirmed writes for inspection.

**784 pytest tests and eight standalone suites pass**, including 40 new task
regressions. A live GPT-6 Luna trial created and verified a 2,285-byte cited brief:
840 input / 246 output tokens, 7.248 seconds, estimated $0.000207. The local
action/verification sequence took about 8 ms; completed replay passed. The
synthetic source and database were unchanged, with zero canonical or production
operations. OpenCode review returned `provider.quota` (HTTP 429); local review and
verified normal Git push are the fallback. Production was not redeployed.

This demonstrates one fixed project task; general model tool selection,
terminal/service contracts, broader source edits and milestone-3 resume,
cancellation and preferences remain open. Task artifacts carry no approval,
implementation or canonical authority. The watcher stays in PLAN_ONLY.

### Measured processing budgets (G5 pilot) — 1 December

The watcher now uses one worker and a bounded application debounce map (default
1,024 pending paths), with coalescing, overflow counters and reconciliation flags.
Shutdown cancels pending callbacks and reports an in-flight callback exceeding
the join timeout. Reconciliation and live processing retain serialized state
access. Unchanged completed extraction awaiting human review skips the pipeline;
content, extractor/parser and registry changes, incomplete extraction and failures
still invalidate reuse. Recorded review decisions and plans remain intact.

An [offline benchmark CLI](processing-budgets.md) covers three synthetic projects
with documents, code and native chats, plus explicit read-only real-project
retrieval. Local p95 timings were 16.206 ms initial settlement, 2.116 ms unchanged
settlement and 16.737 ms source-verified synthetic search. All nine correctness
checks passed, including 150/150 extraction cache hits, changed content/rule
reprocessing, stale-source exclusion and queue overflow accounting. Sixty real
project searches had zero operation failures, a 19.425 ms verified-search p95 and
an unchanged database fingerprint; two projects had no matches for the chosen
query, with exclusions reported explicitly. Model calls and token usage were zero.

**744 pytest tests and eight standalone suites pass**, including 29 new queue,
cache and benchmark regressions. CI now enforces published p95 budgets on an
isolated workload for all supported platform/interpreter combinations. OpenCode
review returned `provider.quota` (HTTP 429); local diff review and verified normal
Git push are the fallback. The production daemon was not redeployed; PLAN_ONLY,
canonical notes and recovery history were preserved. Larger catalogs, upstream
OS/watchdog event buffers, long-running trials and future controller model/action
budgets remain outside this pilot. The next product milestone is the verified
task runner (milestone 2).

### OpenAI provider switch and live validation — 1 December

The user selected OpenAI after an Anthropic token-count request was blocked by
insufficient API credits. OpenAI is now the default for the explicit reasoning
CLI. Shared bounded transport retains provider-specific credentials and fixed
endpoints; recognized billing errors stop without retry, and failures never
switch providers. OpenAI uses strict structured Responses output, token-count
preflight, explicit input/output/cost limits, no tools, no stored response and no
implicit cache writes. Citations still resolve locally.

**715 pytest tests and eight standalone suites pass**, including 36 new OpenAI
regressions. Live GPT-6 Luna validation used a synthetic recorded-decision fixture:
848 input / 207 output tokens, 6.357 seconds, estimated $0.0001883 against a $0.02
command ceiling. The database and source bytes were unchanged; zero canonical
operations occurred. The key was used only in the test process. See the
[reasoning guide](project-reasoning.md) and
[local report](/Users/yoboxo/freya_backups/runtime_reasoning_20261201/openai_live_validation.json).
The production daemon remains PLAN_ONLY; canonical notes and recovery history
were untouched. General G5 evaluation and the task controller remain open.
OpenCode review again returned `provider.quota` (HTTP 429); the diff was reviewed
locally, with normal Git push and remote verification as the documented fallback.

### Initial Claude project-reasoning implementation — 1 December

An explicit [read-only Claude CLI](project-reasoning.md) now previews bounded,
redacted, source-hash-checked evidence, then optionally asks Anthropic with a
configured model, token rates, estimated cost ceiling, timeout and bounded
rate-rejection retries. Source citations are resolved locally; findings remain
UNVERIFIED_MODEL_REASONING and grant no approval or execution authority. No tools,
write-capable store or watcher integration is provided. **679 pytest tests pass**,
including 52 provider/reasoning regressions. At that checkpoint, no live provider
request had been made; the later provider switch and live result are recorded
above. G5 measurement, export conversion and
the general task controller remain open.

### Fresh-install validation — 1 December

[Runtime setup](runtime-setup.md) now covers package installation, Python
3.10–3.14 support, shared environment defaults and explicit external enforcer/MCP
configuration. The default doctor performs no external access; the optional
external probe only initializes MCP. Portable tests use a frozen real enforcer
contract confined to temporary roots, with an opt-in installed-enforcer run and
no runtime fixture fallback. CI covers Linux/macOS and each supported Python,
including isolated release preparation. Local clean-wheel installation,
dependency checks, **627 pytest tests**, eight standalone suites and release
smoke passed. All 627 tests also pass against the installed enforcer in isolation.
OpenCode review returned a 429 quota error; local review and normal Git are the
documented fallback. All ten hosted Linux/macOS × Python 3.10–3.14 jobs passed
for `a115c16`: [CI run](https://github.com/YRB19/FREYA/actions/runs/46611624612).
The live service and canonical/recovery records were not touched by these checks.

### Source-linked retrieval validation — 1 December

The project-assistant CLI can now connect processed documents and native chat
blocks to recorded operator statements and separately reviewed plans. An isolated
onboarding → document/chat ingestion → user decision confirmation → independent
plan acceptance → source-linked retrieval trial passed; revocation removed the
recorded statement, without execution or canonical writes. A 300-message search
took about 26 ms locally. Thirty production overview-plus-search pairs across
three built-in projects averaged about 10 ms (maximum 14 ms); source, plan, graph,
review and execution table fingerprints were unchanged. These are local warm
cache measurements, not a general performance guarantee. All **623 pytest tests**
and the existing eight standalone suites pass. Evidence: [validation report](/Users/yoboxo/freya_backups/project_retrieval_20261201/validation.json).

This implements a deterministic retrieval slice of milestone 1; it does not close
the general project controller, provider converter, fresh-install/CI gate or
long-running task milestones. Cached statements and recorded ACCEPT decisions are
explicitly not live execution authorization. Production remains PLAN_ONLY.

### First repair batch validation

On 30 November, all **340 pytest tests** and the eight standalone legacy suites passed. The 75 new regression cases cover mode boundaries, complete proposal binding, immutable plan IDs, membership, malformed inputs and dependency graphs, downstream skips, CLI failures, and a 2,000-proposal graph without recursive traversal.

A copied live database contained 179 latest plans (including empty plans). Executing those in PLAN_ONLY produced eight PLAN_ONLY outcomes and 75 NOT_APPLICABLE outcomes, with no external adapter or enforcer access. The production plans, transaction/event/lock tables, canonical Markdown notes and recovery files had identical fingerprints before and after validation. Evidence: [validation report](/Users/yoboxo/freya_backups/executor_boundaries_20261130/validation.json).

Saved plan IDs now identify immutable snapshots. Create a new plan ID when replanning; execute a dependent proposal through `execute_plan` so its prerequisites are checked in the same run. The single-proposal API refuses unsatisfied dependencies. PLAN_ONLY records a terminal result without accessing canonical storage; DRY_RUN retains its existing read/recovery checks and performs no canonical writes. CLI execution returns failure for unknown, dependency-failed, rolled-back and recovery-required outcomes. The second batch below completes the broader R8 health/recovery work.

### Second repair batch validation

All **403 pytest tests** and eight standalone suites pass. A copied live database again produced eight PLAN_ONLY and 75 NOT_APPLICABLE outcomes across 179 latest plans, including empty plans. Tests and the copied-plan trial preserved production plans, transaction/event/lock tables, canonical Markdown notes and recovery files. Evidence: [validation report](/Users/yoboxo/freya_backups/canonical_correctness_20261130/validation.json).

- **R4:** Verification checks the exact target body and preserves the original heading, preamble and following content. The test adapter now patches the named section. Unique level-two ATX headings are supported; duplicate names at any level, missing targets and other target levels are rejected before recovery creation. Headings in fenced code or YAML frontmatter are ignored. Only newline separators at the edited body's boundaries may be normalized.
- **R5:** Same-note edits must share an original snapshot. Each committed write advances an internal expected snapshot using its verified read-back, and its successor records the preceding transaction ID. Every write receives its own recovery point. Failed target changes skip later writes to that target; changed canonical content stops the batch. Mixed CREATE/edit batches, inconsistent snapshots and overlapping replacements require replanning. Multiple appends to one section remain supported. DRY_RUN checks the original note and does not invent intermediate content.
- **R8:** Unconfirmed writes and failed rollbacks retain quarantine. A retained or lost lock does not permit another proposal to overwrite an unresolved transaction. Explicit reviewed recovery can reuse that transaction's own lock; an invalid review preserves it. A nonblocking process-scoped advisory lease prevents concurrent restores of the same transaction and releases on process exit. Restart completion requires a matching fresh canonical hash, approved matching manifest, intact confined pre-state, an uninterrupted verified enforcer lifecycle, and a second read after attestation. Only confirmed commits release their lock. Health reports expose executor outcomes, unresolved counts and verified commit timestamps; read-only reconciliation remains read-only.

The MCP heading API has no atomic compare-and-swap. A fresh pre-write read detects changes during recovery preparation, but an edit after that last read can still race with a patch. Canonical APPLY therefore still requires coordinated writer ownership and an isolated integration trial. Batches interrupted after partial completion require replanning rather than silently rebasing against an unknown note; a fully committed batch remains idempotent. Historical terminal failure manifests remain preserved and quarantined when the external enforcer cannot resume them; no history is rewritten to force recovery.

### Third repair batch validation

All **437 pytest tests** and eight standalone legacy suites pass. Extractor version 3 reprocessed **171 sources** in a copied production database through a read-only canonical adapter. Its new plans contain **74 grouped reviews and one NO_CHANGE**; PLAN_ONLY returned 75 NOT_APPLICABLE outcomes without external execution access. All **194** historical production plans for those sources were rejected as STALE before adapter access; another **12** historical plans were blocked by their nonproduction/unknown origin. The graph retains one ACTIVE relationship and 21 NEEDS_REVIEW relationships. Production source/plan/graph/transaction/event/lock tables, canonical Markdown and recovery files remained unchanged during this trial. Evidence: [trial report](/Users/yoboxo/freya_backups/evidence_correctness_20261130/trial.json).

- **R6:** MEDIUM/HIGH confidence is required before graph addition, confirmation or historical supersession, including direct store calls. Multiple USES and DEPENDS_ON targets can coexist; conflicting single-runtime claims still require review. Noncurrent claims cannot confirm current edges. Confirmation counts reflect distinct recorded source identities rather than repeated reads. A source-version observation ledger preserves content hashes, temporal state and extractor versions, while merged evidence and source history remain intact.
- **R7:** ChatGPT and Claude export folders, including nested/case-varied paths, remain review-only even when documents declare themselves accepted. AI or unknown authority metadata also requires review. Quotes, lazy quote continuations, fenced examples and indented examples cannot establish implementation facts. Ordinary supported project prose carries PROJECT_DOCUMENTATION provenance rather than USER_STATEMENT. A bare provider-key detector redacts supported API-key formats before extraction and review packets; regression fixtures contain synthetic credentials only.

These repairs do not provide the G1 acceptance workflow or G3 structured conversation ingestion. Unlabelled AI prose outside known export paths and authority metadata cannot be reliably attributed; explicit source registration and speaker-aware ingestion remain necessary. Recorded source counts are historical provenance, not a continuously audited measure of independent current support. Existing plan history is retained; extractor-version checks prevent old proposals from executing after the upgrade.

## Project references

- [Original product vision](/Users/yoboxo/Developer/Developer/ChatGPT%20Data/FREYA/2026-11-16-product-vision.md)
- [November 16 project review](/Users/yoboxo/Developer/Developer/ChatGPT%20Data/FREYA/2026-11-16-project-review.md)
- [November 16 change plan](/Users/yoboxo/Developer/Developer/ChatGPT%20Data/FREYA/2026-11-16-change-plan.md)
- [Audit reproducer](/Users/yoboxo/Developer/Developer/ChatGPT%20Data/FREYA/evidence/reproduce_findings.py)
- [November 30 deployment evidence](/Users/yoboxo/freya_backups/extraction_quality_20261130_activation.json)
