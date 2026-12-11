# FREYA - The autonomous AI

## Bounded second brain scopes — 12 December 2026

Larger repositories can now use repeated `init --include` selections while
retaining their original project root, fixed budgets and explicit scope/omission
diagnostics. Ranked excerpts include up to three nonoverlapping windows per file
with exact source hashes and line ranges. Existing sessions remain readable.
The [NetOS scoped rerun](docs/second-brain-workflow.md#bounded-scope-repair-and-netos-rerun--12-december-2026)
observes 21 source/document/test files, retrieves previously missed routing and
later handler code, and verifies private draft/restart/invalidation behavior.
No NetOS edits, production connections or service activation occurred. This is
scoped offline assistance, with model advice quality and documentation application
still open. **2775 tests and eight standalone suites pass**, including 101 second
brain regressions and the expanded installed trial.

## New-project second brain — 11 December 2026

The [second brain workflow](docs/second-brain-workflow.md) is the next product
milestone. Its first CLI slice binds an explicit project folder, including one
outside the vault, to a private session. It refreshes bounded code/document
context while you code, remembers supplied notes, answers explicit source-linked
questions and creates private Markdown documentation drafts. Watch can refresh
offline drafts without model calls. Source changes invalidate old drafts and
withhold in-flight advice. Project files, production SQLite, canonical notes and
services remain outside this workflow's writes. Real-project evaluation,
reviewed documentation application and conversational/proactive integration
remain next stages. **2735 tests and eight standalone suites pass**, including
61 new workflow cases and an installed empty-project → coding → advice → draft
→ stale-verification trial.

## FREYA/ProfileOS association drafts inspected — 11 December 2026

[Association review](docs/source-association-review.md) validates four FREYA
file associations and two ProfileOS chat associations with the selected absent
canonical targets. Exact scopes preserve source-authority boundaries. Private
simulation exposes global cache/plan invalidation and the need to reprepare the
second request after the first acceptance. **2674 tests and eight standalone
suites pass**; measured production database/source/canonical/recovery hashes
match. No production request, registration, reprocessing or activation occurred.
Next is a coordinated registration and bounded reprocessing review.

## Finder metadata exclusion and format diagnostics — 10 December 2026

[Eligibility diagnostics](docs/source-eligibility-diagnostics.md) exclude exact
`.DS_Store` files before pipeline scanning/extraction and add separate metadata,
ignored-path and unsupported-format reasons to read-only context. Legacy rows,
counts, history and hash checks remain intact. A fresh installed comparison
preserves exact three-project search results, database main/WAL bytes, 106 sources,
three canonical notes and 3117 recovery files. **2674 tests and eight standalone
suites pass**, with fresh-install and installed-flow validation. Production remains
unchanged.

## Source ownership and extraction eligibility — 10 December 2026

[Source review](docs/source-eligibility-review.md) accounts for all seven uncached
files: four FREYA audit artifacts, two ProfileOS exports and an FMDS planning
draft. Ambiguous ownership blocks extraction; project mentions do not establish
ownership. The review also identifies the Finder filename-rule gap and unsupported
PDF/JSON parsing. Database main/WAL bytes, 106 sources and three canonical notes
matched during inspection. This documentation-only review makes no production
changes. The subsequent [diagnostics change](docs/source-eligibility-diagnostics.md)
implements metadata exclusion and separate format diagnostics. The subsequent
[association review](docs/source-association-review.md) records independently
inspected drafts; production acceptance remains pending.

## Read-only existing-project evaluation — 10 December 2026

[Shadow evaluation](docs/shadow-evaluation.md) passed 33 observations over five
real minutes across UsageOS, ResearchOS and StudioOS. Before/after checks of that
measured trial window matched database main/WAL bytes, 106 source files and three
canonical notes; later database activity is recorded separately. It exposed seven files with missing
extraction snapshots; verified retrieval now reports `SNAPSHOT_UNAVAILABLE`
without claiming a disk change. Evidence stays excluded; the observer and
correction probe perform no project-data writes. The later
[source review](docs/source-eligibility-review.md) records ownership recommendations
and extraction gaps; production source associations remain unaccepted.

## Reviewed source-document maintenance — 10 December 2026

[Document maintenance](docs/document-maintenance.md) previews one exact Markdown
replacement in a registered repository, then applies only its inspected hash
under explicitly asserted exclusive access. Stale previews reject; independent
verification checks the result. Interrupted writes remain visible and are never
replayed or adopted. This separate operator workflow grants no source-edit tool
to models or queues. **2637 tests and eight standalone suites pass**, along with
seven installed flows and a three-project document trial. Production remains
unchanged.

## Shared planning reservations — 9 December 2026

[Planning budgets](docs/planning-budgets.md) add an optional shared USD/request
ceiling across model-backed asks, projects and restarts. Both providers durably
reserve configured token ceilings and retries before token counting. Failed or
interrupted calls retain their reservations. A private, vault-bound journal and
checkpoint fail closed on uncertain or invalid state. Existing per-request
limits remain in force; this is local reservation accounting, not provider
invoice enforcement. **2557 tests and eight standalone suites pass**, alongside
a three-project installed trial and six-process admission test. Production remains
unchanged. [Reviewed source-document maintenance](docs/document-maintenance.md)
is now available as a separate operator workflow; a longer production trial remains open.

## Repeated three-project controller evaluation — 8 December 2026

[Controller evaluation](docs/controller-evaluation.md) runs bounded temporary
cycles across three registered projects, exercising priorities, cancellation,
admission budgets, lost receipts, explicit untouched-work queues and visible
failures. The installed 20-cycle trial passed with 56 independently verified
successes, four expected failures and unchanged prior history. Existing per-request
model cost/token gates passed against a closed synthetic transport; live spending
was zero. **2483 tests and eight standalone suites pass.** Production remains
unchanged. Optional [shared planning reservations](docs/planning-budgets.md) are
now available; a longer production trial remains open.

## Cross-project queue status and reporting — 7 December 2026

[Queue reports](docs/queue-reporting.md) group historical progress from up to ten
explicitly selected execution queues by project. They show receipts, stops,
priorities, recorded budgets and overlapping targets without accessing or running
targets. Busy or invalid queues remain visible as partial coverage; freshness is
NOT_CHECKED. **2446 tests and eight standalone suites pass**, including 101 new
cases and a fresh-process mixed-state/overlap/partial-report trial. Production
remains unchanged. A [repeated synthetic controller evaluation](docs/controller-evaluation.md)
is now available; shared planning budgets and a longer production trial remain open.

## Queue priorities and elapsed admission budgets — 6 December 2026

[Queue scheduling](docs/queue-scheduling.md) adds explicit priorities and a
1–3600 second admission budget to inspected execution queues. Higher priorities
run first; ties preserve input order. Admitted targets finish and are verified,
while budget exhaustion leaves later targets untouched for a new explicit queue.
Interrupted queues still require inspection. **2345 tests and eight standalone
suites pass**, including 103 new regressions and an installed budget-stop,
fresh-process replay and explicit requeue trial. Production remains unchanged.
[Cross-project queue status and reporting](docs/queue-reporting.md) are now available.

## Bounded execution of inspected successors — 5 December 2026

[Execution queues](docs/execution-queue.md) bind up to three explicitly inspected
continuation plans and prepared journals. Running the inspected queue hash executes
them in order, independently verifies results and stops on failure or cancellation.
Interrupted queues require inspection, including completed targets without a queue
receipt; they never silently resume actions. **2242 tests and eight standalone
suites pass**, including 130 new cases and an installed interruption → inspection
→ explicit untouched-work queue trial. Production remains unchanged. Explicit
[priorities and elapsed admission budgets](docs/queue-scheduling.md) are now available.

## Claimed continuation for original and legacy chains — 5 December 2026

[Claimed continuation](docs/claimed-continuation.md) adds
`prepare-continuation --claimed` and restart coordination for original v1–v4,
legacy v5/v6 and new v12 sequences. It preserves old history, binds each new
successor with an immutable claim and counts every ancestor toward the same
four-source limit. Interrupted publication resumes the same successor; child
execution still requires its own inspected hash. **2112 tests and eight standalone
suites pass**, including 138 new cases and a fresh-process original/legacy
recovery trial. Production remains PLAN_ONLY without activation. Bounded execution
of explicitly inspected published successors is now available through execution queues.

## Bounded restart coordination — 5 December 2026

[Restart coordination](docs/restart-coordination.md) saves exact continuation
previews for up to three explicitly selected stopped v7–v11 chains. Running its
inspected hash publishes previews with durable ordered receipts and safe recovery
from interrupted publication. Child work still uses each successor's inspected
hash. Source/preview changes fail-stop, cancellation stops later admissions, and
completed replay stays local. **1974 tests and eight standalone suites pass**,
including 106 new cases and an installed interrupted-publication trial. Production
remains PLAN_ONLY without activation.

## Safe continuation after continued replacement — 5 December 2026

[Post-replacement continuation](docs/post-replacement-continuation.md) adds explicit
`prepare-continuation --continued-replacement` for safely stopped v10/v11 chains.
The v11 plan preserves both failed attempts and runs only the verified untouched
suffix. Earlier and later safe stops share the original four-source limit;
neither replacement allowance nor completed work resets. **1868 tests and eight
standalone suites pass**, including 116 new cases and an installed repeated-v11
trial. Production stays PLAN_ONLY without activation. Automatic restart execution remains open.

## Remaining replacement after continuation failure — 4 December 2026

[Continued replacement](docs/continued-replacement.md) adds explicit
`prepare-replacement --continued` for one admitted failed local child after v9.
The new v10 plan retains the entire failure/continuation history and uses only
the remaining allowance within the original two-replacement limit. Completed
work is freshly verified; only the new candidate and untouched suffix execute.
**1752 tests and eight standalone suites pass**, including 96 new cases and an
installed v9-failure → v10-completion trial with preserved history and claims.
A v10 cannot be replaced again. The later
[post-replacement continuation](docs/post-replacement-continuation.md) policy
handles eligible safe stops; automatic restart execution remains open. Production stays PLAN_ONLY without activation.

## Continuation for replacement chains — 4 December 2026

[Replacement-aware continuation](docs/replacement-continuation.md) now prepares
only the untouched suffix after a safely cancelled/interrupted replacement chain.
New v9 plans bind completed work, failed-attempt history and one durable successor
per stopped source, capped at four continuation sources. **1656 tests and eight
standalone suites pass**, including 88 new cases and a fresh-process v8→v9→v9
trial with preserved diagnostics, claims and source/database fingerprints.
Production stays PLAN_ONLY without activation. The later
[continued replacement](docs/continued-replacement.md) policy covers eligible v9
failures; automatic restart execution remains open.

## Bounded repeated local replacement — 3 December 2026

[Repeated replacement](docs/repeated-replacement.md) adds opt-in v8 plans capped
at two local replacement hops total, including prior v7 work. Each exact admitted
failure, successor claim and historical report remains bound; the verified prefix
can grow as later steps complete. **1568 tests and eight standalone suites pass**,
including 89 new cases and an installed fresh-process two-hop trial. Production
stays PLAN_ONLY without activation. Replacement-aware continuation and automatic
restart execution remain open.

## Inspected local sequence child replacement — 3 December 2026

[Child replacement](docs/child-replacement.md) prepares one fresh brief or JSON
check after an original sequence stops at an admitted failed or recovered child.
It preserves the goal, verified completed prefix, untouched suffix and historical
failure evidence. One durable successor claim prevents competing replacements;
the new inspected plan retains cancellation and fail-stop. **1479 tests and
eight standalone suites pass**, including 77 new cases and a fresh-process
failure → fixture fix → replacement trial. Production remains PLAN_ONLY without
activation. Multi-hop replacement and automatic restart execution remain open.

## Explicit bounded service retries — 3 December 2026

[GitHub retries](docs/service-retries.md) now prepare new inspected tasks from
eligible transient failures or confirmed recovery. Exact scope and source history
are pinned; one durable successor per source bounds the chain to two retries.
No automatic loop runs. **1402 tests and eight standalone suites pass**, including
63 new cases and an installed two-hop synthetic service trial. Production stays
PLAN_ONLY without activation. General child replacement and automatic restart
execution remain open.

## Durable presentation preferences — 3 December 2026

[Preferences](docs/durable-preferences.md) now persist response detail and suggestion
visibility, with global defaults and project overrides. Changes require an
inspected revision hash and retain an audit history. Explicit read-only reasoning
uses a captured presentation snapshot outside citable project evidence.
**1339 tests and eight standalone suites pass**, including 65 new cases and an
installed cross-process/synthetic OpenAI trial. Production stays PLAN_ONLY without
activation. Explicit child retry policies and automatic restart execution remain
open milestone-3 work.

## Bounded continuation and restart inspection — 3 December 2026

[Repeated continuation](docs/repeated-continuation.md) now binds up to four
stopped ancestor sequences and runs only the untouched suffix under a newly
inspected hash. Read-only `reconcile` reports restart state without executing or
rewriting history. **1274 tests and eight standalone suites pass**, including 48
new cases and an installed trial that cancelled twice before completing the last
task. Production stays PLAN_ONLY without activation. Automatic restart execution,
child retries/replacements and durable preferences remain ahead.

## Inspected sequence continuation — 3 December 2026

[Continuation](docs/sequence-continuation.md) verifies completed work from a stopped
sequence and prepares only its untouched suffix under a new inspected hash.
Source plan/journal/cancellation snapshots and prefix verification are checked
again before execution. One remaining task is supported; uncertain children are
never retried. **1226 tests and eight standalone suites pass**, including 41 new
cases and an installed cross-process cancellation → continuation trial. Production
remains PLAN_ONLY without deployment. Repeated continuation/restart and durable
preferences remain ahead.

## Cooperative sequence cancellation — 3 December 2026

[Cancellation](docs/sequence-cancellation.md) is now available for explicitly
cancellable sequences. A separate control lease lets a request stop later step
admissions while the current admitted child finishes and verifies. New v3/v4
schemas preserve legacy sequence contracts. **1185 tests and eight standalone
suites pass**, including 30 new cases and an installed cross-process cancellation
trial with unchanged source/database fingerprints. Production remains PLAN_ONLY
without deployment. Explicit inspected continuation/resume remains next.

## Model-suggested fixed task order — 2 December 2026

[Sequence ordering](docs/sequence-ordering.md) can now ask OpenAI to permute exactly
two or three inspected child plans, or request clarification. The prompt contains
only temporary aliases and fixed descriptions plus project/goal. A new parent
schema binds the proposal and usage receipt; execution still needs its inspected
hash and calls no model. **1155 tests and eight standalone suites pass**, including
36 new ordering cases and an installed synthetic-HTTP CLI flow. Live model ordering
remains unvalidated without local credentials. Production stays PLAN_ONLY without
deployment; cancellation/resume remains ahead.

## Bounded project task sequences — 2 December 2026

[Task sequences](docs/task-sequences.md) compose two or three prepared fixed tasks
at their exact inspected hashes. The runner holds every child lease, executes in
operator order and stops on failure or uncertainty. Interrupted sequences require
inspection; completed replay performs no new action or service request.
**1119 tests and eight standalone suites pass**, including 77 new sequence cases
and installed success/failure flows. The live trial stopped correctly on GitHub
HTTP 403 after its JSON check passed; full live success remains unvalidated.
Production remains PLAN_ONLY without deployment. Model-suggested sequences and
cancellation/resume remain ahead.

## Scoped service goal selection — 2 December 2026

The [goal selector now includes public GitHub checks](docs/service-selection.md)
with an explicit repository, run, attempt and commit. Preparation stays offline;
an inspected plan authorizes one fixed task. Existing plan and receipt versions
retain their contracts. **1042 tests and eight standalone suites pass**, including
50 new cases, fresh installed CLI flows and an isolated live public-service trial.
Production remains PLAN_ONLY without deployment. Live OpenAI selection was not
exercised in this batch; bounded multi-action planning remains ahead.

## Bounded public service checks — 2 December 2026

The [public GitHub Actions task](docs/service-checks.md) checks one explicit run
attempt and commit, creates a local report and verifies it against a second
credential-free service read. It complements the fixed brief/JSON tasks and
[bounded goal selector](docs/task-selection.md). **992 tests and eight standalone
suites pass**; an isolated live public-run trial passed with unchanged local
source state. Production remains PLAN_ONLY without deployment. Broader service
writes, multi-action planning and cancellation/resume remain ahead.

## First verified project task — 1 December 2026

The [task runner](docs/verified-tasks.md) now prepares a source-cited brief,
creates it in a private workspace outside the vault, independently verifies its
bytes and current evidence, and records the result. Interrupted writes require
inspection/recovery; completed replay performs no additional write or model call.
A live OpenAI-backed trial passed for about **$0.00021**. **784 tests and eight
standalone suites pass**. This is the first milestone-2 slice; general terminal
and service actions remain ahead. Production remains PLAN_ONLY without deployment.

## Measured processing budgets — 1 December 2026

[Processing benchmarks](docs/processing-budgets.md) now cover three synthetic
projects and explicit read-only production retrieval. Unchanged extraction
awaiting review is reused without changing decisions or plans. The watcher uses
one debounce worker with a bounded pending-path map and visible overflow recovery.
Local extraction reuse was **150/150**; verified real-project search p95 was
**19.425 ms** with zero operation failures and an unchanged database fingerprint.
**744 tests and eight standalone suites pass**. CI enforces the pilot latency
budgets. This batch is not deployed; the live daemon remains PLAN_ONLY.

See the [repair plan and agent roadmap](docs/repair-and-agent-roadmap.md) for the
remaining audit findings, repair order, acceptance checks, and JARVIS milestones.

See [runtime setup and CI](docs/runtime-setup.md) for supported Python 3.10–3.14,
clean package installation, shared local configuration, portable enforcer tests
and dependency diagnostics. Use an explicit supported interpreter; the default
`python3` on this machine is newer than the supported range.

Use [OpenAI-backed project reasoning](docs/project-reasoning.md) to preview a
verified evidence packet, then explicitly ask OpenAI with local credentials and
model/token/cost limits. Findings resolve to locally checked source citations;
all model reasoning remains unverified and read-only. **715 tests and eight
standalone suites pass**. A live GPT-6 Luna test passed with valid citations,
unchanged synthetic state and an estimated cost of $0.00019. Anthropic remains
an explicitly selected alternative; there is no automatic provider fallback.

## Source-linked project context — 1 December 2026

Use [project context](docs/project-context.md) to inspect a project's source
inventory and search cached document claims, chat blocks, unresolved candidates
and recorded operator statements. Results carry source hashes and native chat
JSON pointers. Optional bounded source verification checks current bytes;
canonical/review freshness still requires live review. The CLI uses read-only
SQLite, with no model, MCP or canonical writes.

```sh
python -m freya.context_cli overview UsageOS
python -m freya.context_cli search UsageOS PostgreSQL --kind operator_statement
```

Validation: **623 pytest tests and eight standalone suites pass**, including an isolated project/document/chat/confirmation/independent
approval/retrieval flow, revocation, and a 300-message search. Read-only production
queries preserved all source, plan, graph, review and execution records. FREYA
remains PLAN_ONLY; provider export conversion and the task controller are still
future work.

## Structured conversation evidence — 1 December 2026

Use [structured conversations](docs/structured-conversations.md) to retain roles,
timestamps, reply/quote links and exact source locations. Operators can confirm
direct user decisions and derive a separately reviewed Decisions plan; assistant
output and terse replies stay review-only. This explicit format does not convert
unlabeled provider exports or grant new write authority. FREYA remains PLAN_ONLY.

Validation: **609 pytest tests and eight standalone suites pass**. A copied-state
trial exercised 270 messages and 20 user confirmations; 171 unchanged prose
sources needed no new plans or canonical reads. A large-line secret-scanner
performance defect was also fixed.

## Project onboarding — 1 December 2026

Use [reviewed project onboarding](docs/project-onboarding.md) to associate a new
project with explicit repository, document and chat paths inside the vault.
Collision checks, immutable requests and catalog-bound plan freshness prevent
silent reassignment. Registered chats remain review-only. New project write
scopes still need enforcer integration; the daemon remains PLAN_ONLY.

Validation: **551 pytest tests and eight standalone suites pass**. A copied-state
trial reprocessed 174 sources while preserving production state. Its unchanged
repeat produced zero new plans and zero canonical reads.

## Candidate clarification — 30 November 2026

Use [candidate decisions](docs/candidate-clarification.md) to clarify, dismiss or
revoke individual unresolved items and derive a new immutable plan. Explicit
operator statements propose Decisions; they do not relabel chat claims as
implemented facts. Changing a candidate decision invalidates old derived
approvals. Every derived plan needs separate inspection/acceptance. Source text,
original plans and graph history remain intact, and FREYA remains PLAN_ONLY.

Validation: **507 pytest tests and eight standalone suites pass**. A database-copy
trial exercised 810 candidates across 72 groups, including revocation and
idempotent replanning, while preserving production state and canonical notes.

## Operator review — 30 November 2026

Use the [review workflow](docs/review-workflow.md) to list latest plans, inspect
redacted evidence and intended diffs, accept/reject an inspected plan and view
decision history. Source, plan, graph or canonical changes invalidate approval;
unavailable reads cannot authorize it. CLI APPLY requires a current accepted
review. Decisions never write canonical notes or promote unresolved claims.
The daemon remains PLAN_ONLY. Candidate-level clarification, project onboarding,
speaker-aware chat ingestion and the task controller remain ahead.

Validation: **474 pytest tests and all eight standalone suites pass**. Review
commands exercised all 179 latest plans in a copied database; production plans,
graph/transaction history, canonical notes and recovery artifacts were preserved.

## Evidence correctness — 30 November 2026

The confirmed R1–R8 audit repairs are complete. Extractor version 3 requires
MEDIUM/HIGH confidence before graph changes, counts distinct recorded source
identities instead of repeated reads, and retains source-version observations.
Multiple supported dependencies coexist. ChatGPT/Claude exports, AI-marked or
unknown-authority documents, quotes and code examples require review; project
prose uses PROJECT_DOCUMENTATION provenance. Bare provider credentials are
redacted before extraction and review packets.

Validation: **437 pytest tests and all eight standalone suites pass**. A copied
database trial reprocessed 171 sources, produced 74 grouped reviews and one
NO_CHANGE, rejected 194 historical production plans as STALE, and blocked 12
nonproduction/unknown-origin plans before execution access. Production state,
canonical notes and recovery artifacts were unchanged during validation.
Evidence: `~/freya_backups/evidence_correctness_20261130/trial.json`.

FREYA remains **PLAN_ONLY**. Review decisions, project onboarding, structured
speaker-aware chat ingestion and the agent controller remain in the roadmap.
The default model provider is OpenAI through the Responses API, with credentials
loaded from local secret configuration rather than source or review packets.

## Canonical correctness — 30 November 2026

Section edits now verify the target body while preserving the heading and all
content outside it. Missing or ambiguous heading targets are rejected before
writing. Fenced code and YAML frontmatter do not create patch targets. The test
adapter performs realistic section edits rather than appending to the whole note.

Same-note batches advance through verified intermediate snapshots, with a
separate recovery point per write. External edits stop the batch; failed target
changes skip later writes. Inconsistent snapshots, mixed CREATE/edit batches
and overlapping replacements require replanning.

Unconfirmed writes and failed rollbacks retain quarantine. Restart recovery
requires approved matching recovery evidence, intact pre-state, verified
enforcer history and fresh canonical reads before confirming a commit. It can
finish that enforcer lifecycle without reapplying content. Explicit reviewed
recovery can reuse its own retained lock. Health summaries now include executor
outcomes, unresolved counts and verified commit timestamps.

Validation: **403 pytest tests and all eight standalone suites pass**. A copied
live-plan trial made no external calls; production canonical notes, plans,
transaction history, locks and recovery files were unchanged across validation.
Evidence: `~/freya_backups/canonical_correctness_20261130/validation.json`.
R6–R7 are completed in the evidence batch above. The MCP API lacks atomic
compare-and-swap, so canonical APPLY still needs coordinated writer ownership.
FREYA remains **PLAN_ONLY**.

## Executor boundaries — 30 November 2026

PLAN_ONLY stops before external access; only explicit APPLY can reach canonical
mutations. The executor resolves origin and the complete proposal from a saved,
immutable plan. Caller changes to snapshots, sections, provenance, dependencies
or membership cannot widen execution authority. Replanning requires a new plan
ID, and dependent proposals must run through `execute_plan`.

The full dependency graph is validated before execution. Missing references,
cycles and duplicate IDs/fingerprints are rejected; ESCALATE and BLOCKED
prerequisites skip their descendants. Ordering uses an iterative linear-time
traversal. CLI failure reporting now includes dependency, rollback and recovery
outcomes. The later batches above complete section batching and evidence-authority repairs.

Validation: **340 pytest tests and all eight standalone legacy suites pass**.
PLAN_ONLY execution against a live database copy made no external calls.
Production canonical notes, saved plans, transaction history, path locks and
recovery files were unchanged across validation. Local evidence:
`~/freya_backups/executor_boundaries_20261130/validation.json`.

## Extraction quality — 27 November 2026

Extractor version 2 requires an explicit matching project subject for prose
purpose, implementation, runtime, hosting, and dependency claims. Noun uses of
"tracks", incomplete purpose objects, unrecognized implementation descriptions,
and arrows with unspecified semantics become review candidates. Clear claims
such as "UsageOS tracks Claude usage" and "UsageOS is a FastAPI + React
application using PostgreSQL" remain supported. Implicit subjects and unfamiliar
technologies are deliberately reviewable rather than asserted as current facts.

Archived `Claude Data/` conversations also require authorship review: an export
does not establish that its text was a user statement. Candidate excerpts remain
available in extraction results and grouped `ESCALATE` proposals, one per source
and project. Grouping preserves distinct evidence while avoiding hundreds of
separate review tasks. Quoted and unquoted API credentials are redacted before
they can reach these packets.

The extraction cache now checks the rule version as well as the content hash.
An upgrade rebuilds the full plan once, even when the bytes are unchanged and
their fingerprints already exist. Unchanged results awaiting review are cached
without losing the review packet. Plans record their extractor version; the
executor refuses historical proposals whose source has since been upgraded.
Changing caller-supplied metadata cannot bypass the persisted version check.

Graph claims unsupported by the new extraction are marked `NEEDS_REVIEW` only
after all recorded supporting sources have been re-extracted. Original evidence
and source lists remain intact. A still-corroborated claim remains active, and
unread/review-pending sources are not treated as disproving it. Reviewed graph
rows cannot become write proposals. Superseded rows are rendered as SUPERSEDED,
even if their original temporal field still says IMPLEMENTED.

Validation: **265 pytest tests and all eight legacy suites pass**. A full trial
reprocessed 171 sources in a database copy, preserved production notes, recovery
artifacts and transaction history, and rejected the original seven bad proposals
as STALE. The regenerated plans contained 74 grouped reviews covering 808
candidates and one NO_CHANGE; all 75 dry-run results were NOT_APPLICABLE, with
zero canonical writes proposed. Twenty-one old graph claims required review.
Local evidence: `~/freya_backups/extraction_quality_20261127T130544Z/trial.json`.
FREYA remains **PLAN_ONLY**; review candidates still need clarification or
discarding before any new canonical change can be approved.

## Reviewed recovery — 27 November 2026

Phase 9A recovery reconciliation is now **HEALTHY**, with zero active warnings.
Four historical disposable crash/rollback transactions were restored to their
recorded absent pre-state and independently verified through fresh MCP reads:
`tx-9890a2b96e4f47a3`, `tx-f6906718ee2b489d`, `tx-f721879e06994d71`, and
`tx-fca88f3a568b45ef`. The unexpected rollback target contained the crash test's
literal corrupted payload; the after-write target exactly matched its stored
disposable CREATE proposal. Only those two disposable files required deletion.

`freya.recovery.restore_reviewed_transaction` is an explicit operator API,
never invoked by the daemon. It requires a reviewed current SHA-256 (or `None`
for confirmed absence), consistent approved recovery evidence, and an unoccupied
path lock. It backs up observed content and metadata before restoration, uses
current enforcer scope for every MCP mutation, and requires independent read-back
and enforcer attestation before recording `ROLLED_BACK`. An already restored
target can be attested even if its entity has since left the scope registry;
this grants no write access. Failed verification retains a recovery-required
state and the recovery lock. Earlier events and manifest history are preserved.

Restart recovery also distinguishes unavailable/malformed MCP reads from absent
files. Such reads produce `READ_UNAVAILABLE` and retain the lock for review.
They can no longer be misclassified as `NOT_APPLIED` when `pre_hash` is null.

Validation: 228 pytest tests pass. Live verification preserved all previous
events, unrelated transactions/recovery artifacts, other canonical notes, and
the intentionally retained `tx-d9d44f355acd4b87` test lock. The database and
original artifacts were backed up before repair. Detailed local evidence is in
`~/freya_backups/reviewed_recovery_20261127T093628Z/report.json`.

The latest 17 real production plans were separately dry-run against live MCP
notes using a database copy and temporary recovery storage: seven proposals
reached `DRY_RUN_VALIDATED`, four were `NOT_APPLICABLE`, and the other plans
contained no proposals. Production canonical notes, transaction ledger, and
recovery artifacts were unchanged by this validation. Results are in
`~/freya_backups/pending_plans_20261127T093457Z/report.json`.

**PLAN_ONLY remains required.** Executor validation does not establish semantic
quality: the pending edits include purpose fragments such as "for final mixes"
and an implementation relationship to "implementation roadmap;". Extraction
must distinguish project-level claims from incidental prose before these plans
can be approved. Recovery health is not an assertion that canonical updates are
ready for automatic execution. Earlier dated findings below are historical.

Deployment now retries transient launchd bootstrap exit code 5 for a bounded
period after stopping an agent. Rollback uses the same retry and startup
verification, and installs the old plist on a fresh inode to avoid stale attributes.

## Runtime deployment — 27 November 2026

`deploy/install.py` prepares versioned releases with a private virtual
environment and a tested watchdog constraint. It smoke-tests extraction and
planning against a temporary vault/database before activation. `--activate`
backs up the prior launch agent and SQLite database, switches the `current`
symlink, and starts the service with the release's Python. Startup failure
restores the old launcher and release link; database backups are never
automatically restored over newer state. The old flat installation and logs
are preserved. Each release includes source hashes in `release.json`.

The generated launch agent explicitly uses `--canonical-reader obsidian`.
This connects planning to live MCP reads while the daemon remains **PLAN_ONLY**;
it does not invoke the canonical executor. Each plan reads a given canonical
note once. MCP failures produce `CANONICAL_STATE_UNVERIFIABLE` escalations and
back off for 30 seconds, rather than recording an empty snapshot or repeatedly
waiting on an unavailable server. Credentials come from the configured vault's
existing plugin configuration and are not copied into the launch agent.

Watchdog callbacks and periodic reconciliation share a serialized processing
lock, matching the SQLite store's single-writer contract when several files
change together.

Validation: 202 pytest tests pass, including missing-root rejection, launcher
configuration, fresh snapshots across plans, MCP outage backoff, credential-root
selection and fail-closed handling of missing notes. Installation also runs an
end-to-end smoke test using the release's actual Python and dependencies.
A live MCP/enforcer validation also reached `DRY_RUN_VALIDATED` using a
temporary database and recovery directory; the canonical note and production
database/recovery inventory remained unchanged.

Live read-only investigation confirmed the rollback-test and crash-before-write
targets are absent; the crash-after-write target exactly matches its persisted
CREATE proposal; the crash-during-rollback target exists but differs from its
proposal. Historical transaction/enforcer lifecycle disagreements remain
reported. No transaction repair, residue suppression or canonical cleanup is
performed as part of deployment.

The activated launch agent completed its first reconciliation (230 on-disk
files, 244 rechecks) with zero failed files. Verification found all 52 canonical
files unchanged, unchanged transaction/event/lock tables, and an unchanged
recovery inventory. The running pipeline produced 17 new plans, and the ledger
contains 28 proposals with canonical snapshots. Local verification reports are
saved in `~/freya_backups/runtime_20261127_{readonly,activation}.json`.

## Audit follow-up — 23 November 2026

Reviewed the Phase 9A install, regression and smoke reports saved in
`~/freya_backups/`, together with the installed reconciliation implementation.
This batch fixes these confirmed gaps:

- Cross-file fact deduplication no longer hides confirmations from Layer 6.
  Both source files reach the relationship ledger while the fact ledger
  remains deduplicated; unchanged files still skip extraction.
- Recovery reconciliation reports pre-existing targets without backup files,
  missing target paths and malformed manifest fields. Backup reads stay within
  the transaction artifact, including when following symlinks; relocated
  backups remain supported. Read-only SQLite URIs preserve literal percent
  signs and other special characters in database filenames.
- Lock conflict checks index active transactions by path rather than scanning
  every transaction for every lock. A synthetic check with 10,000 transactions
  and 2,000 locks produced identical findings in about 0.011 seconds versus
  0.324 seconds before this change (one local run, not a production benchmark).
- Pytest collects only the maintained `tests/` suite, initializes each legacy
  script test independently, and fails on legacy `check()` failures. Executor
  and adapter tests use temporary recovery directories with the real enforcer,
  so both pytest and standalone execution leave live recovery records alone.
  The Layer 6 suite now exercises the actual state-store interface instead of
  the obsolete method names that previously prevented its integration checks.

Validation: `python3 -m pytest -q` passes all 194 tests. All eight standalone
`tests/test_*.py` scripts pass, including 195 executor checks and 43 Phase 9A
checks. Executor tests require the real enforcer at
`~/.local/share/knowledge-system/enforcer/enforcer.py`; install `pytest` and
the dependencies in `requirements.txt` before running the suite.

Read-only production reconciliation remains **DEGRADED**: two ambiguous crash
outcomes, one recovery-required transaction and one recovery/enforcer state
divergence still need canonical verification. These records and their locks
are preserved; no broader historical-residue suppression was added. Production
database hashes and recovery entry inventories were unchanged across the final
pytest and standalone runs. The initial baseline test run exposed the old
test isolation bug and added unreferenced test recovery artifacts; they are
preserved as audit evidence. This repository update does not deploy the separate
launchd installation. Live canonical-reader hooks and approximate duplicate
detection remain open items described below.

Earlier phase implementation notes follow.

## Update (Phase 7 — Layer 7: Canonical Change Planner)

Added `freya/canonical_planner.py`, wired into `pipeline.py` right after
Layer 6 (`_run_canonical_planner`, called from `_run_extraction`). Schema
extended additively: two new tables (`plans`, `proposals`) — no changes
to any Layer 1-6 column or table. Verified the full Layer 1-6 suite
(57/57) before writing a line of Layer 7 logic, and again after.

**PLAN ONLY, structurally enforced:** grepped the entire codebase for
every canonical-write-capable call and every `anthropic.`-style call —
zero hits, same discipline as Layers 5/6, now also covering "never call
Claude." `canonical_planner.py` reads existing canonical text only
through an injected `canonical_reader` hook — same optional pattern as
Layer 5's `CANONICAL_LOOKUP` and Layer 6's `CANONICAL_RELATIONSHIP_LOOKUP`.
`pipeline.py`'s `CANONICAL_READER` defaults to `None`, same honestly-
stated production gap as before (the real pipeline is a background daemon
on the Mac, outside any Claude session, with no live reader wired this
phase). **The difference this phase:** with no reader, Layer 7 doesn't
just sit idle — it explicitly `ESCALATE`s with reason
`CANONICAL_STATE_UNVERIFIABLE` rather than silently proposing a possible
duplicate, which is the actual spec requirement ("if provenance cannot be
established: ESCALATE").

**Canonical target selection** goes through a new `canonical_path_for_entity()`
helper added to `entity_resolver.py`, reading the same registry Layer 4
already uses — no filename-similarity guessing, no invented paths. An
entity with no registered target always becomes `ESCALATE` /
`NO_CANONICAL_TARGET`.

**Change types:** all 11 from the spec. `plan_fact` handles Layer 5's
non-relational fact types (routed to `Purpose`/`Decisions`/`Bugs`/`Plans`/
etc. by fact_type); `plan_relationship` handles Layer 6's already-resolved
relationship records (routed to `Relationships`) — deliberately two
separate functions, since Layer 6 already did conflict/supersession
resolution at FREYA's own belief-graph level, and Layer 7's job is only
comparing that resolved belief against actual canonical text, not
re-deriving relationships.

**Evidence priority / never-silently-upgrade rules, enforced as actual
code branches, not just comments:** `AI_SUGGESTION`/`AI_CLAIM` alone →
`ESCALATE`; `LOW` confidence → `ESCALATE`; any temporal status outside
`{OBSERVED_CURRENT, IMPLEMENTED, DECIDED}` → `APPEND`/`MARK_HISTORICAL`
into History/Plans/Unknowns, never framed as current. To make this
actually enforceable, `relationship_engine.py`'s `facts_to_candidates`
was patched to carry `evidence_type` through into the candidate's
evidence list — it wasn't being propagated before, which would have made
this whole rule vacuous for relationship-shaped facts specifically.

**Duplicate/idempotency detection** is a deliberately coarse, honestly-
described containment check (`_target_already_mentioned` /
`_fact_already_present`): does the proposed object/target appear anywhere
in canonical text, normalized (wikilinks stripped, whitespace collapsed,
lowercased)? Documented as approximate (can false-"already exists" on an
unrelated mention, can false-negative on differently-worded phrasing) —
erring toward `NO_CHANGE` over a duplicate `ADD` is the deliberate,
spec-aligned default; Layer 8 re-verifies before any real write regardless.

**Stable fingerprinting:** `(canonical_path, action, entity, section,
normalized_content)` → sha256[:16], same pattern as Layers 5/6.
`proposals` table upserts by fingerprint (`record_proposals`) — running
planning twice on unchanged inputs increments `seen_count` on the same
row rather than duplicating, satisfying the idempotency requirement at
the storage layer, not just at the fingerprint-computation layer.

**No destructive inference:** verified structurally — there is no code
path anywhere in `canonical_planner.py` that emits `REMOVE_RELATIONSHIP`
or any deletion from mere absence; `build_plan([], [], ...)` on empty
input produces zero proposals, tested directly.

Run all five suites: `python3 tests/test_layers_1_3.py && python3 tests/test_layer4_entity_resolution.py && python3 tests/test_layer5_knowledge_extraction.py && python3 tests/test_layer6_relationship_engine.py && python3 tests/test_layer7_canonical_planner.py` — 78/78 passing.

**Real-ecosystem validation** (read-only, all 10 entities the spec names —
UsageOS, ResearchOS, PersonaOS, ClipOS, CompanionOS, StudioOS, ATLAS, n8n,
PostgreSQL, Caddy — using each note's real, complete, unmodified content
as both the extraction source AND the canonical_reader target, i.e. a
self-consistency/idempotency check: does FREYA reading a note's own
content propose re-adding what's already there?):

- **69/69 facts and relationships checked across all 10 entities resolved
  to `NO_CHANGE`.** This is the *correct* result for a self-consistency
  pass, not evidence the planner is inert — confirmed separately by
  feeding it one genuinely new sentence ("UsageOS depends on Redis for
  caching") against the real UsageOS canonical text, which correctly
  produced `ADD_RELATIONSHIP` at `LOW` risk.
- **ResearchOS**, specifically: the current Python/ATLAS implementation
  and the historical n8n relationship (the flagship example named in all
  three phase specs) both resolved to `NO_CHANGE` — meaning the planner
  correctly recognized both are already canonically documented, current
  and historical, without proposing a duplicate `ADD` for either.
- **PersonaOS**: zero proposals reference ATLAS at all — the negation
  fix from the Phase 6 real-validation pass ("It is not currently hosted
  on ATLAS") continues to hold against the real, complete note text.
- **ClipOS**: zero `ADD_RELATIONSHIP` proposals claim a current ATLAS
  hosting relationship — the historical/planned framing in the real note
  is correctly never promoted to current.
- **StudioOS**: zero new relationship proposals — the Scene Map → n8n →
  StudioOS Media pipeline relationship is already fully documented in the
  note's own Architecture/Infrastructure sections.

No canonical writes were made in this phase or at any point in the
validation — confirmed via grep for every canonical-write-capable call
name (zero hits) and via the fact that every real-vault interaction this
session was `get_vault_files` (read-only). No call to Claude was made
from anywhere in `canonical_planner.py` — confirmed via the same grep and
via a dedicated AST-based import-check test. Layer 8 remains solely
responsible for any actual write.

**Known gaps, stated honestly:**
- **No live canonical-relationship wiring**, same pattern and reasoning
  as Layers 5/6 — `CANONICAL_READER` is `None` by default in the
  production pipeline. Real-ecosystem validation this phase used a
  test-only closure over locally-saved real note content, not a live
  connection from the daemon itself; that live wiring is still an open
  item (see Layer 5/6 READMEs for why a raw HTTP client wasn't attempted
  blind).
- **Duplicate detection is containment-based, not semantic.** A
  differently-worded canonical statement of the same fact could produce
  a redundant `APPEND`/`ADD_RELATIONSHIP` rather than `NO_CHANGE`; a
  target name mentioned in an unrelated context could produce a false
  `NO_CHANGE`. Both are documented in `canonical_planner.py` at the
  functions responsible, not hidden.
- **Section mapping is a fixed fact_type → section lookup, not real
  document-structure awareness.** `split_canonical_sections()` exists and
  is tested, but `plan_fact`/`plan_relationship` don't currently use it to
  check "does this section already exist under a different heading" —
  they rely entirely on the containment check on the whole note instead.
  A future pass could use the section split to produce more precise
  `REPLACE_SECTION`/`UPDATE` proposals instead of always `APPEND`.
- **AI_SUGGESTION/AI_CLAIM branches are unit-tested but not exercised by
  real-ecosystem validation** — same honestly-stated gap carried over
  from Layer 5: FREYA's file-based extraction doesn't currently produce
  those evidence types at all (they're reserved for a hypothetical future
  conversation-transcript extraction source).
- **Multi-entity dependency ordering (`depends_on`) is a field on every
  `ChangeProposal`, present and tested for existence, but nothing in this
  phase actually populates it with real cross-proposal dependencies** —
  e.g. "create the canonical note before adding a relationship into it"
  isn't a case Layer 7 can hit yet, since it never proposes `CREATE` (no
  code path emits it — every entity checked this phase already has a
  registered canonical target). That's a genuine gap to close whenever a
  `CREATE` path is actually needed.

## Update (Phase 6 — Layer 6: Relationship Engine)

Added `freya/relationship_engine.py`, wired into `pipeline.py` right after
Layer 5 extraction succeeds (`_run_relationship_engine`, called from
`_run_extraction`). Schema extended additively: two new tables
(`relationships`, `relationship_conflicts`) — no changes to any Layer 1-5
column or table. Verified the full Layer 1-5 suite (38/38) unmodified
before writing a line of Layer 6 logic, and again after.

**Relationship model:** exactly the spec's field list — source, type,
target, temporal_status, confidence, evidence, source_files, discovered_at,
fingerprint — plus `status` (ACTIVE/SUPERSEDED) and `confirm_count` for
multi-source confirmation. Fingerprint is deliberately `(source, type,
normalized_target)` **without** temporal_status baked in — that's what
makes "second source confirms the same edge" collapse to one row instead
of a duplicate, and what makes supersession a state transition on an
existing row rather than a special merge case.

**Relationship types:** the spec's 14, no more. Only 8 of Layer 5's fact
predicates ever become a graph edge (`RUNS_ON`, `HOSTED_ON`, `USES`,
`DEPENDS_ON`, `IMPLEMENTED_AS`, `FEEDS_INTO`→`FEEDS`,
`PREVIOUSLY_USED`/`SUPERSEDED_BY`→`HISTORICAL`); everything else
(`PURPOSE`, `DECIDED_TO_USE`, `HAD_BUG`, `PLANNED`, `CONSTRAINED_BY`, …)
is filtered out at the door — those objects are prose fragments, not
named things a graph edge should point at.

**Granularity filter:** `USES`/`DEPENDS_ON` targets must match a known
project entity or a recognized piece of shared infra; this is the direct
mechanism behind the "`import requests` doesn't become an ecosystem
relationship" requirement — Layer 5 already curates which frameworks
even get extracted from source code, and Layer 6 double-checks doc-derived
mentions the same way.

**Conflict vs. supersession — the actual decision rule, not just the
label:** a new current-flavored candidate against an existing ACTIVE
current-flavored record for the same `(source, type)` but a *different*
target → `RELATIONSHIP_CONFLICT`, no auto-pick. A new *historical*-flavored
candidate whose target matches an existing ACTIVE current-flavored record
(any type, same source) → that old record gets flipped to `SUPERSEDED`
in place and kept, never deleted, and the new historical record is added
alongside it.

**Deduplication / confirmation:** exact-fingerprint match → `CONFIRM`,
not a new row — evidence and source_files merge onto the existing record,
confidence takes the stronger of the two, `confirm_count` increments.

**A real bug caught by testing, not inspection:** the first pass fed
Layer 6 the *already-fact-deduped* output of Layer 5 (the same list used
for the audit-facing `extracted_knowledge` ledger). Since Layer 5 silently
drops a fact it's already seen from the same entity, a second file
confirming the same relationship never reached Layer 6 at all — `CONFIRM`
could never fire through the real pipeline, only in a hand-built unit
test. Layer 5's dedup answers "should this appear again in the fact
ledger?"; Layer 6 needs to *see* every repeat sighting to know a second
source confirmed something. Fixed by having `_run_extraction` compute a
second, undeduped fact list specifically for Layer 6 (cheap — deterministic
regex, no I/O) without touching Layer 5's own dedup contract or its tests.

Run all four suites: `python3 tests/test_layers_1_3.py && python3 tests/test_layer4_entity_resolution.py && python3 tests/test_layer5_knowledge_extraction.py && python3 tests/test_layer6_relationship_engine.py` — 59/59 passing.

**Real-ecosystem validation** (read-only, same five live canonical notes as
the Phase 5 pass — UsageOS, ResearchOS, PersonaOS, Infrastructure/PostgreSQL,
Infrastructure/n8n — confirmed no write-capable call appears anywhere in
the codebase) surfaced two more real, non-synthetic bugs:
- **The flagship ResearchOS/n8n supersession example didn't fire at all**,
  because the live note's actual phrasing ("ADR-001 originally specified
  n8n-based hosting/orchestration...this is now historical/superseded by
  the current Python-script-on-ATLAS implementation") doesn't match Layer
  5's narrower "previously used X" pattern. This is exactly the case both
  phase specs name as the flagship example, and it was silently missed —
  a false negative, safer than a false positive, but a real gap. Fixed by
  generalizing the historical-mention pattern to also catch ADR-style
  "originally specified/used X[-based]... (historical|superseded)"
  phrasing, and added a regression test using the real sentence.
- **The granularity filter's exact-match check rejected an
  unambiguously-known target** ("PostgreSQL for storage" ≠ "postgresql"
  as an exact string, even though the target is obviously PostgreSQL).
  Fixed to check containment of a known term as its own word, not
  equality of the whole string; added a regression test.

Both fixes verified against the real content again after fixing, not just
asserted — `ResearchOS → HISTORICAL → n8n` and `UsageOS → DEPENDS_ON →
PostgreSQL for storage` both now surface correctly.

No canonical writes were made in this phase — confirmed via grep for
every canonical-write-capable call name (zero hits) plus a dedicated test.

**Known gaps, stated honestly:**
- **No live canonical-relationship wiring.** `CANONICAL_RELATIONSHIP_LOOKUP`
  in `pipeline.py` defaults to `None`, same pattern and same reason as
  Layer 5's `CANONICAL_LOOKUP` — "existing graph awareness" (recognizing
  a relationship that's already a real wikilink in the vault, per spec)
  is architecturally supported (the hook exists, `evaluate_candidate`
  would just need the extra signal) but not fed real vault state yet.
  That's a Layer 7 prerequisite, same reasoning as before.
- **Orphan detection (`state_store.orphan_entities`) is implemented but
  not wired into the per-file pipeline**, by design — it's a whole-graph
  scan, and the spec is explicit that Layer 6 shouldn't recompute the
  entire graph on every filesystem event. It's available to call from a
  future periodic-reconciliation pass (Layer 12), not from here.
  Genuinely untested against the real ecosystem as a result — no orphan
  report has actually been run against the live vault's full graph.
- **Sentence-level heuristics inherited from Layer 5 still apply** —
  semicolon-joined clauses aren't sentence boundaries, there's no
  grammatical-subject detection, and the two fixes above closed two real
  gaps but almost certainly not all of them; the ADR-style pattern in
  particular is still one specific phrasing family, not general NLP.
- **Multi-entity fan-out relationships aren't cross-validated against each
  other** — e.g. a shared docker-compose file producing both `ATLAS →
  HOSTS → UsageOS` and `ATLAS → HOSTS → ResearchOS` are each evaluated
  independently; nothing currently checks whether the *set* of relationships
  discovered from one file is internally consistent beyond each edge's own
  conflict/supersession check.

## Update (Phase 5 — Layer 5: Knowledge Extraction)

Added `freya/knowledge_extractor.py`, wired into `pipeline.py` right after
entity resolution (both the RESOLVED and MULTI_ENTITY branches — multi-entity
files fan out to one extraction pass per entity, then merge). Schema
extended additively: 5 new nullable columns on `files` (`extraction_status`,
`extraction_version`, `extracted_content_hash`, `conflicts`,
`escalation_packet`) plus one new table (`fact_fingerprints`, for
cross-source fact deduplication). Verified the full existing Layer 1-4
suite (20/20) still passes unmodified after the migration, before writing
a line of Layer 5 logic — and again after, since the first pass introduced
a real regression (see below).

**Extraction model:** deterministic only — AST parsing for Python imports
(never executes source; malformed files parse to zero facts, not a
guess), regex for docker-compose service names and JS/TS imports, and
sentence-level heuristics for docs/specs. 14 fact types, 7 temporal
statuses, 7 evidence types, 3 confidence levels, all exactly as specified.
Predicate-specific temporal defaults (e.g. `RUNS_ON` → `OBSERVED_CURRENT`,
`IMPLEMENTED_AS` → `IMPLEMENTED`) are overridden by explicit hedge-word
cues in the sentence (`previously`, `plan to`, `was selected`, `unclear`,
etc.) — temporal states are never collapsed into one bucket.

**Regression caught by testing, not by inspection:** the first pass had
Layer 5 writing extraction confidence into the same `confidence` column
Layer 4 uses for entity-resolution confidence, silently clobbering it.
The Layer 4 suite failed on rerun (`test_obvious_researchos`), which is
exactly why the "rerun the full existing suite before declaring a phase
done" discipline exists. Fixed with a dedicated `extraction_confidence`
column.

**Real-ecosystem validation** (read-only, via `mcp-tools-istefox:get_vault_files`
against the live vault — confirmed no write-capable call appears anywhere
in the codebase): ran extraction against the actual, unmodified content of
five live canonical notes (UsageOS, ResearchOS, PersonaOS,
Infrastructure/PostgreSQL, Infrastructure/n8n). This caught two real bugs
that synthetic test cases hadn't surfaced:
- **Negation blindness**: PersonaOS's note says "It is **not** currently
  hosted on ATLAS." The first-pass extractor ignored the negation and
  emitted `PersonaOS → HOSTED_ON → ATLAS [OBSERVED_CURRENT]` — a
  confidently wrong fact from a sentence that explicitly denies it. Fixed
  with a negation-window guard before RUNS_ON/HOSTED_ON matching, and
  added a regression test using this exact sentence.
- **Bullet lists glommed into one sentence**: the sentence splitter
  flattened newlines to spaces, so a bulleted list under a heading became
  one run-on "sentence" and polluted fact objects with unrelated trailing
  bullet text. Fixed by treating newlines as sentence boundaries; added a
  regression test.

Both fixes are covered by new tests, not just patched and moved on from.

Run all three suites: `python3 tests/test_layers_1_3.py && python3 tests/test_layer4_entity_resolution.py && python3 tests/test_layer5_knowledge_extraction.py` — 38/38 passing.

No canonical writes were made in this phase (confirmed — every MCP call
this session was `get_vault_overview` or `get_vault_files`, both reads;
grepped the full codebase for any canonical-write call and found none).

**Known gaps, stated honestly (not papered over):**
- **No canonical-context wiring by default.** `detect_conflicts()` and the
  escalation-packet builder are fully implemented and tested against a
  synthetic canonical lookup, but `pipeline.py`'s `CANONICAL_LOOKUP` hook
  is `None` by default — there's no live code path from the real vault
  into Layer 5's conflict check yet. That's a deliberate Layer 6/7
  prerequisite, not an oversight: building it against synthetic data
  first, the same way Layer 4 built its registry against the real vault
  listing only once one was reachable, seemed like the more honest order.
- **No subject/grammatical-role detection.** Every extracted fact's
  `subject` is hard-coded to the file's resolved entity, regardless of the
  sentence's actual grammatical subject. Real-ecosystem validation caught
  this concretely: PostgreSQL's own note says "**UsageOS** depends on it
  for storage," but because the file resolves to the `Infrastructure/PostgreSQL`
  entity, the extractor emitted `Infrastructure/PostgreSQL → DEPENDS_ON →
  it for storage` — backwards, and with an unresolved pronoun. A real fix
  needs a lightweight subject parser, not a bigger regex.
- **Semicolon-joined clauses aren't sentence boundaries.** Only `. ! ?`
  and newlines split sentences; a clause like "...present in every ATLAS
  infrastructure inventory reviewed, alongside n8n" trailing after a
  semicolon gets pulled into the preceding fact's object as noise.
- **Sentence splitting is heuristic, not NLP-grade**, and will still
  occasionally over- or under-split on dense prose (nested clauses,
  citation-style brackets like `[OBSERVED, HIGH]`).
- Per spec, Layer 5 makes no canonical decision even when it detects a
  conflict — it always produces an escalation-ready packet and leaves the
  file at `NEEDS_REVIEW`. There is no Layer 6 yet to consume that packet.

## Original Phase 4B update (Layer 4: Entity Resolution)

## Update (Phase 4B — Layer 4: Entity Resolution)

Added `freya/entity_resolver.py`, wired into `pipeline.py` right after
classification. Schema extended additively in `state_store.py` (4 new
nullable columns: `entity_status`, `entity_candidates`, `entity_evidence`,
`multi_entities`) — verified the existing Layer 1-3 test suite still
passes unmodified (7/7) after the migration, before writing a line of
Layer 4 logic.

**Real-ecosystem validation** (read-only, via `mcp-tools-istefox:list_vault_files`
against the live vault — no files modified): all 17 real canonical vault
paths resolve correctly, including two edge cases that a naive implementation
gets wrong and that a first draft of this resolver actually did get wrong
until validation caught it:
- `Notion/ATLAS.md`, `Notion/Infrastructure/n8n.md`, etc. — top-level
  landing notes where the entity name is the filename stem, not a
  directory. First draft's path regexes only matched `name/` or exact
  end-of-string, so `ATLAS.md` resolved UNKNOWN. Fixed and reverified.
- `Notion/ClipOS Logs.md` and `Notion/StudioOS - Chapter 1 Scene Map/*` —
  space-separated filenames outside their entity's own folder.

**Known gap, stated honestly:** I could not inspect the real `enforcer.py`
in this pass — it's on local disk outside every tool available in this
session (no filesystem/MCP access beyond the Obsidian vault scope). The
`ENTITY_REGISTRY` in `entity_resolver.py` uses the same entity name
strings as your established canonical model, built from the live vault
listing, but reconciling it 1:1 against the enforcer's actual
`_ENTITY_SCOPE_REGISTRY` keys is a Layer 8 prerequisite that still needs
doing against the real file.

Run both suites: `python3 tests/test_layers_1_3.py && python3 tests/test_layer4_entity_resolution.py` — 20/20 passing.

No canonical writes were made in this phase (confirmed — every MCP call this session was `list_vault_files`, a read).

---

# Original Phase 4 build, part 1 (Layers 1–3)

## What's actually implemented and tested here

| Layer | Module | Status |
|---|---|---|
| 1. Watcher | `freya/watcher.py` | **Built + tested.** watchdog-based, debounced (1.5s), event-driven with a `reconcile()` safety-net pass. |
| 2. Persistent state/index | `freya/state_store.py` | **Built + tested.** SQLite ledger, idempotent by content hash, full audit log with `why(path)`. |
| 3. Classifier | `freya/classifier.py` | **Built + tested.** Rule-based category detection, secret-pattern scanner (detects, never leaks matched values), `.obsidian`/`Claude Data` zone flags. |
| Orchestration stub | `freya/pipeline.py` | Wires 1-3 together. Everything past classification is intentionally a `NEEDS_REVIEW` placeholder — see below. |

Run `python3 tests/test_layers_1_3.py` — 7/7 pass, verified in this session, not just asserted.

## What is NOT built yet (by design — see spec's "build one layer at a time")

- **Layer 4 — Entity resolver.** Needs to query your live vault (via `mcp-tools-istefox`) for existing canonical entities before it can decide "does this file belong to UsageOS, or is it something new?" This has to be built against your real vault content, not synthetic data.
- **Layer 5 — Knowledge extractor**
- **Layer 6 — Relationship engine**
- **Layer 7 — Canonical updater**
- **Layer 8 — Enforcer integration** (`enforcer.py` transaction lifecycle)
- **Layer 9 — Verification**
- **Layer 10 — Claude escalation mechanism** (the context-packet format from the spec)
- **Layer 11 — Health/diagnostics endpoint** (state_store.health() exists as the data source; no HTTP/CLI surface yet)
- **Layer 12 — Reconciliation loop** — the *mechanism* exists in `watcher.reconcile()` and is wired into `main.py`'s 15-minute loop; what's missing is layers 4-9 for reconcile to actually *do* something useful beyond re-classifying.

Every file that reaches classification right now stops at `NEEDS_REVIEW` with an honest audit entry saying why (`"entity resolution / extraction not yet implemented"`). Nothing is silently dropped, nothing fakes completion.

## Deployment decision (made, not guessed)

**Runs on the Mac, as a `launchd` service.** Not ATLAS, not hybrid. Two hard constraints forced this:
1. `/Users/yoboxo/Developer/Developer` is a Mac-local path.
2. The Obsidian MCP connector is bound to `127.0.0.1:27200` and only exists while Obsidian.app is running on that same machine.

Running the watcher anywhere else would require tunneling both of those back to wherever it ran, for zero benefit.

## Install on your Mac

```bash
# From this checkout, using Python 3.10+ (for example Homebrew python3):
python3 deploy/install.py             # prepare and smoke-test; service unchanged
python3 deploy/install.py --activate  # prepare, back up, install and start

# Check the installed service:
launchctl print gui/$(id -u)/com.yoboxo.freya
tail -f ~/.local/share/knowledge-system/freya/freya.log
```

The checked-in plist is a template rendered by the installer; do not copy it
directly into LaunchAgents. Use `--root` and `--data-dir` to override the vault
and state locations. Runtime packages are installed only inside each release's
virtual environment. To stop it:
`launchctl bootout gui/$(id -u)/com.yoboxo.freya`.

## Next session

Build Layer 4 (entity resolver) against your real vault via `mcp-tools-istefox`, since I already confirmed that connector is live and current (108 notes, `Notion/**` = 44 files including `ATLAS.md`, `n8n.md`, `Caddy.md`, `PostgreSQL.md`, `ResearchOS.md`, `UsageOS.md`, `StudioOS.md`, `CompanionOS.md`, `PersonaOS.md` — all present as of this session, which supersedes the "no canonical entity notes yet" note for n8n/Caddy/PostgreSQL in earlier memory). Then Layer 8 (enforcer integration) needs the actual `enforcer.py` inspected for its current `_ENTITY_SCOPE_REGISTRY` shape before the canonical updater can safely target it.
