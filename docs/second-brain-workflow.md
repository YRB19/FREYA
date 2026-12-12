# New-project second brain workflow

Implementation plan recorded before code, 11 December 2026.

This is the next product milestone: start a project, code alongside FREYA, ask
source-linked design questions, retain explicit project notes and keep useful
documentation current. Demonstrate this on a real project before claiming an
independent second brain or unattended documentation maintenance.

## First slice

Provide a separate CLI session for one explicitly selected project folder,
including repositories outside the current vault. Store private session metadata,
bounded immutable source snapshots, operator notes, advice and documentation
drafts in an explicitly selected private workspace outside the project, production
vault and production data. Do not open production SQLite, register projects,
change canonical write scopes, activate services or execute project code.

Implement initialization, fresh context refresh/status, bounded foreground watch,
explicit operator notes, question preview/optional OpenAI advice, offline or
model-assisted documentation drafts, and independent draft freshness verification.
Questions select bounded source excerpts automatically; retain exact relative
paths, source hashes and line ranges. No literal retrieval query is required.
Use the existing structured reasoning client, citation validation and explicit
model/token/cost/timeout configuration. Only explicit `--ask` may construct a
provider client; source changes during a call withhold the answer as stale.
Model opinions and operator notes never establish implementation facts.

Read only supported bounded UTF-8 text. Skip hidden/generated/dependency paths,
metadata, secret filenames/content, binary/unsupported/oversized files, symlinks
and hardlinks. Use confined descriptor reads and pin project/workspace identities.
Report exclusions, coverage and byte/file/history limits. Refuse scan overflow or
unsafe/invalid private records without publishing a misleading fresh snapshot.
Snapshots describe bounded observations, not an atomic whole-codebase model.
Keep unchanged refreshes write-free; retain history and source changes/deletions.
Workspace leases coordinate FREYA writers. No claim of protection against a
same-user adversary or uncooperative source editors is made.

Watch is an explicitly started, finite foreground process, with bounded polling
and no model calls. Advice stays opt-in with no tools or action authority.
Documentation drafts stay in private storage, carry source bindings and distinguish
observed text, supplied notes, model suggestions and unknowns. Verify against a
fresh scan; no draft is applied to project files. Any future application workflow
needs an exact diff, fresh source checks and separately integrated write scope.

## Validation and publication

Exercise a disposable new project from an empty folder through code additions,
notes, refresh/watch, advice with a closed synthetic transport, documentation
draft and stale-draft refusal after a code edit. Check deletion, restart, unchanged
cache reuse, no-evidence behavior, model citation failures, source change during
reasoning, scan/path/secret limits, record corruption and interrupted/concurrent
private publication. Add an installed outside-checkout trial to CI. Run the full
suite, eight standalone suites, installed flows, fresh constrained installation,
processing/controller checks and isolated release preparation. Preserve production
source/canonical/recovery/database evidence over a clearly measured validation
window; record unrelated later activity separately without restoring data.

Attempt OpenCode review/commit/push; record quota/unavailability and use the
roadmap's local-review and directly verified Git fallback when needed. Keep the
change granular and monitor all ten hosted jobs. Do not onboard an actual user
project or enable a production service during implementation.

## Bounded scope and excerpt repair plan — 12 December 2026

Record this plan before runtime changes. Add repeated `init --include` options
for at most 32 explicit relative file/directory paths under the original pinned
project root. Persist a new scoped session contract; keep existing unscoped
sessions readable without rewriting their records. Reject noncanonical, escaping,
hidden/secret/generated, glob, duplicate and overlapping selections. Walk only
selected paths and their ancestors with confined descriptors. Keep all current
scan/text/history/model budgets. Report selected paths, omitted boundary entries
(not descendant-file totals), missing selections and scoped coverage in status,
packets and drafts. Missing/deleted sources must invalidate prior scoped evidence;
outside-scope text must never enter the snapshot or imply whole-project freshness.

Replace first-match excerpts with deterministic ranked, non-overlapping windows,
at most three per file, retaining exact UTF-8 byte limits, relative paths, complete
source hashes and line ranges. Prefer informative matches and relevant definition
lines over generic headers. Expose source-file/window omissions within the same
12-item and 48,000-byte packet ceilings. Keep source text untrusted and suggestions
without action authority; lexical selection does not prove entailment.

Validate legacy compatibility, invalid/confined selections, scope changes,
deletion, unsafe entries, unchanged refresh, late/multiple matches, exact/truncated
citations and packet limits. Extend the installed disposable CLI trial, run the
existing suite and release checks, then rerun NetOS with representative explicit
source/documentation/test selections and a separate private session. Enforce
read-only NetOS and production boundaries; retain concurrent changes without
restoring data. Attempt OpenCode review/publication and record the roadmap
fallback if unavailable.

## Later stages of this milestone

1. Run this workflow alongside the operator on a selected real project; evaluate
   context usefulness, advice quality, missed changes and documentation usefulness.
2. Add inspected documentation application with explicit source/write ownership,
   then demonstrate a complete useful edit and verification while preserving code.
3. Add a convenient conversational interface and reviewed proactive suggestions;
   evaluate longer sessions and restart behavior before unattended operation.
4. Expand supported code/repository tools, semantic context and larger projects
   using measured budgets. Broader laptop/web/app automation remains subsequent
   work toward the original personal-agent target.

## Use the first slice

Use a supported installed Python (3.10–3.14), as described in
[runtime setup](runtime-setup.md). The selected project folder must already exist;
it may be empty and may be outside the vault. Its parent paths may use OS aliases,
but the project root itself must be a real, user-owned directory. The private
workspace's parent must exist. Choose a new workspace for each project.

```sh
python -m freya.brain_cli --workspace /absolute/private/my-project-brain \
  init --project-root /absolute/Developer/MyProject --name MyProject \
  --purpose 'A local application for tracking reading notes.'
python -m freya.brain_cli --workspace /absolute/private/my-project-brain \
  note 'Intended decision: use SQLite initially; reconsider when collaboration is needed.'
python -m freya.brain_cli --workspace /absolute/private/my-project-brain \
  watch --polls 60 --interval 10 --draft-doc
```

For a larger repository, select a bounded scope while keeping the original root:

```sh
python -m freya.brain_cli --workspace /absolute/private/my-project-scoped-brain \
  init --project-root /absolute/Developer/MyProject --name MyProject \
  --include README.md --include src/auth --include tests/test_auth.py
```

Repeat `--include` for at most 32 explicit relative files/directories. A new scoped
session persists a v2 contract; existing unscoped v1 sessions remain readable
without rewriting their configuration or snapshots. Selections must be canonical,
nonoverlapping paths: no root `.`, escapes, absolute paths, globs, hidden/generated
or secret paths. Scope configuration is bounded to 8,000 bytes. Traversal retains
descriptor confinement and all existing entry/depth/file/text limits. Missing
selections are visible in `scope.missing_paths`; unsafe/unsupported selected
entries remain excluded. No source is silently adopted through a symlink.

Status, snapshots, evidence packets and drafts report `SCOPED_SUPPORTED_TEXT`,
the persisted `scope.includes`, and `scope.omitted_boundary_entries`. The latter
counts skipped boundary entries, **not** all files inside omitted directories.
Other project paths are unobserved. Editing an omitted file does not attest or
invalidate its contents; changing the observed boundary inventory can change the
snapshot. Source/deletion/note changes within the observed context stale older
drafts. Changing scope requires a new private session; do not edit an existing
configuration or delete its retained history to widen coverage. A scoped result
never claims complete project understanding or whole-project freshness.

Code normally in another terminal/editor. Watch runs in the foreground for the
requested finite number of polls (roughly ten minutes in this example), observes
supported source changes and creates private documentation drafts. It never
calls a model or edits the project. Ctrl-C stops observation. A busy session or
racing edit defers that observation to the next poll; a final deferred observation
returns `OBSERVATION_INCOMPLETE` and exits 2. Other unsafe/invalid states stop
clearly. The command is not installed or activated as a background service.

`refresh` performs one fresh observation. `status` compares the current bounded
context with the saved snapshot and reports added/changed/removed files, exclusions
and private history counts. It does not publish a new snapshot. Successful
unchanged refreshes retain existing record bytes and modification times. Notes are
explicit supplied context, including intended decisions, not authenticated
approvals or verified implementation facts.

Ask a question without choosing a literal search query:

```sh
python -m freya.brain_cli --workspace /absolute/private/my-project-brain \
  ask 'What do you think of the persistence design?'
python -m freya.brain_cli --workspace /absolute/private/my-project-brain \
  ask 'What do you think of the persistence design?' \
  --ask --config /absolute/local/openai.json
```

The first command previews the exact evidence packet without credentials or
network access. The second explicitly sends selected source excerpts, supplied
purpose/notes and the question to OpenAI, using the existing
[reasoning configuration](project-reasoning.md). Model, token rates, cost ceiling,
token ceilings, timeout and retries remain explicit local configuration. Keep
credentials outside project/source/config records. No evidence means no client
construction or credential loading, even with `--ask`.

A completed call whose answer fails local validation returns exit 2 with
`MODEL_RESPONSE_VALIDATION_FAILED`, `model_called: true` and a fixed
`failure_kind`: `INVALID_JSON`, `INVALID_SCHEMA`, `INVALID_CITATION` or
`INVALID_SUPPORT` (documentation quotes). The answer
is withheld, with no new advice/draft publication or automatic retry; the call
may already have incurred cost. Provider/configuration failures retain
`MODEL_REQUEST_FAILED_DETAILS_WITHHELD`; that error does not attest that no
request occurred. Neither diagnostic includes model text or raw provider bodies.
See the [advice trial and remaining quality gaps](second-brain-advice-trial.md).

Question terms rank matching source lines using bounded lexical normalization,
term rarity across observed files and a preference for matching definition lines.
Select up to three nonoverlapping windows per file, each at most 40 lines / 2400
UTF-8 bytes. Relevant late handlers can coexist with earlier routing text. Windows
are ranked with diminishing priority for extra windows from one file; README
files break ties. This is lexical selection, not semantic/code execution analysis.
New packets use `ranked-multi-window-v2`, which removes bounded answer-format
terms and the instruction “without claiming tests were run” from ranking while
preserving explicit filenames and genuine test questions. Historical v1 packets
are reconstructed with their original strategy, without rewriting retained data.
At most 12 evidence items enter the packet, with at most four notes prioritized
ahead of source excerpts. Omitted candidate counts and exclusions are visible.
`source_selection` reports observed file coverage and selected/omitted candidate
windows. Candidate-window totals include at most three per file, not every possible
matching region. Files and text beyond scope/budgets are not included in those
totals. This is not complete codebase understanding. Citations use locally assigned IDs, exact relative paths,
SHA-256 values and line ranges; a partial long-line excerpt is marked truncated.
Source text, comments, strings and chat roles remain untrusted evidence. No project
code or test command is executed to establish implementation claims.

The selected project root is pinned by directory identity. Every observation
compares two bounded scans. Before an explicit ask, the packet is revalidated;
after the call, the current context is checked again. A change withholds the
answer with `STALE_DURING_ADVICE` and makes no replacement request. Successful
advice is retained privately as `UNVERIFIED_MODEL_REASONING`. A source can change
after these checks: no global atomic snapshot or ongoing freshness guarantee is
claimed. Model citation membership is checked; factual entailment is not.

For a durable aggregate model/request ceiling, initialize the existing
[planning budget](planning-budgets.md) with this project root as `--vault-root`,
then pass that private ledger as `--budget-dir` with explicit `--ask`. It must be
outside this project and the configured production roots. There is no implicit
shared budget. Reservation exhaustion refuses before token counting/generation;
failed or interrupted requests retain their reservation.

## Documentation and retained memory

```sh
python -m freya.brain_cli --workspace /absolute/private/my-project-brain draft-doc
python -m freya.brain_cli --workspace /absolute/private/my-project-brain \
  draft-doc --ask --config /absolute/local/openai.json
python -m freya.brain_cli --workspace /absolute/private/my-project-brain show DRAFT_ID
python -m freya.brain_cli --workspace /absolute/private/my-project-brain verify DRAFT_ID
```

Offline drafts record supplied purpose/notes, observed source inventory/hashes,
coverage and unresolved questions. An explicit model-assisted draft uses the
separate `freya.brain.documentation.v1` contract: short cited prose sections,
unknowns and at most three prioritized proposals with tradeoffs, followed by a
source-manifest appendix. Each paragraph/proposal must supply an exact 8–400
character quotation for every attached evidence ID. Local checks enforce shape,
membership and quote equality; they do not establish entailment, truth or runtime
behavior. A failed check withholds the entire answer. References and quote
locations are constructed locally. Supplied session purpose is labelled as such;
it need not describe the project's purpose. Legacy generic advice/draft records
remain readable. Watch's `--draft-doc` option
uses only offline drafting. Returned `draft_path` points to a real private
Markdown file; its immutable JSON record retains the original content and source
snapshot. `show` can also inspect a retained advice ID, with freshness NOT_CHECKED.

`verify` independently checks the private Markdown bytes and fresh source-context
binding. Later code edits, source deletions or note additions make old drafts
STALE (exit 2). Verification records no approval and changes no files. Drafts
remain review material; there is no command to apply them to the project. The
existing [reviewed source edit](document-maintenance.md) remains a separate,
vault-registered operator workflow. This external-project pilot does not widen
that workflow's scope. A real project's documentation application is a later
stage of this milestone.

Project memory stays in the private session independently of production SQLite
and canonical notes. Restart commands by reusing `--workspace`; configuration,
notes, snapshots, advice and drafts retain their bindings. Renaming/replacing the
root or changing an open session's configuration fails rather than silently
retargeting it. Records are mode 0600 in a mode-0700 workspace. Concurrent FREYA
writers use a nonblocking lease. There is no automatic cleanup, source edit,
rollback, external-action replay or migration into the production catalog.

## Pilot limits and failures

| Limit | Bound |
| --- | ---: |
| Observed supported files | 200 |
| Explicit scoped selections / configuration bytes | 32 / 8,000 |
| Directory entries visited / nesting depth | 4000 / 12 |
| One source / total source bytes | 64,000 / 512,000 |
| Evidence items / one excerpt / packet bytes | 12 / 2400 bytes / 48,000 bytes |
| Operator notes / one note | 50 / 2000 characters |
| Snapshots / advice records / draft records | 64 / 64 / 64 |
| Watch polls / interval | 1–60 / 1–60 seconds |

Supported UTF-8 source/document/configuration suffixes are explicit in
[the implementation](../freya/second_brain.py), plus `Dockerfile` and `Makefile`.
Hidden paths, dependencies/generated directories, lock files, secret filenames,
known secret-shaped contents, binary/non-UTF-8, unsupported/oversized files,
symlinks and hardlinks are excluded and counted. Structured content exceeding
inspection limits has a separate `CONTENT_INSPECTION_LIMIT` reason. Secret
screening is heuristic, not proof that all sensitive material was identified;
inspect the preview before sending it. Excluded files are outside the freshness
claim. Large entry/file/byte/depth budgets refuse the scan rather than silently
publish partial freshness.

Private history is bounded and retained. A full history stops new publication;
start a new private session if necessary and preserve the earlier one. A damaged
record, hash mismatch, unsafe permissions or interrupted `.latest.pending`
publication fails closed. Preserve that workspace for inspection; a new session
can resume observation independently without adopting or deleting uncertain
history. Scans are observations of changing files, not writer exclusion. Advisory
leases coordinate participating FREYA writers, not arbitrary same-user edits.

## Validation — 11 December 2026

All **2735 pytest tests** pass, including **61 second brain regressions**.
Eight standalone suites, clean constrained installation/dependency checks, the
default installed doctor, task/brain CLI help, seven installed workflow trials,
processing budgets, the 20-cycle controller evaluation and isolated release
preparation pass. The new installed second brain trial is included in every
Linux/macOS × Python 3.10–3.14 CI job.

The installed trial starts from an empty disposable project, observes newly
written code, retains an intended decision, runs finite watch with offline draft
updates, previews a question without a query and asks the real OpenAI client
through a closed synthetic transport. It creates a model-assisted private
Markdown draft, independently verifies it, rejects freshness after a source edit,
observes deletion and restarts with unchanged-refresh reuse. Four synthetic HTTP
requests are observed (two token counts and two generations); live requests and
environment credential loading are zero. Fourteen CLI operations preserve
project bytes/identities and protected disposable database/canonical/recovery
fixtures. Their 28 guard checks pass, with zero unexpected violations. Each CLI
child confines writes to its private workspace and refuses SQLite, network,
process, canonical-adapter and credential access outside the closed test setup.

Tests also cover actual shared-ledger reservation before synthetic HTTP and
exhaustion before further token counting, invented citations, source changes
during a call, quoted/escaped credential keys, source/packet/history limits,
links/FIFOs, private permissions, replaced roots/configuration, concurrent writers,
corrupted snapshots, lost note history and interrupted pointer publication.
Private draft bytes are independently checked; stale observations and model
suggestions are never execution or documentation-application authority.

Over the measured installed-trial comparison window, production database main/WAL
bytes, **106 protected source files**, **three canonical notes** and **3117
recovery files** matched. SQLite SHM coordination metadata is excluded. The
longer implementation interval separately records changed database bytes and
unchanged protected source/canonical/recovery hashes. A read-only audit observed
32 reconciliation passes and related discovery/classification events in that
longer recorded interval; it does not attest process identity or establish a
preservation claim beyond the short trial window. No database restore occurred.
The new workflow makes no production connection or mutation. The operator's
separate activity audit uses one read-only production connection.

Private machine-local evidence, outside the checkout:

- [Installed trial and preservation](/Users/yoboxo/freya_backups/second_brain_20261211/preservation-validation.json),
  [trial observations](/Users/yoboxo/freya_backups/second_brain_20261211/installed-measured.json)
  and [retained driver](/Users/yoboxo/freya_backups/second_brain_20261211/measured_trial.py).
- [Existing database activity](/Users/yoboxo/freya_backups/second_brain_20261211/background-activity.json),
  [local checks](/Users/yoboxo/freya_backups/second_brain_20261211/checks.json)
  and [final validation/publication/CI](/Users/yoboxo/freya_backups/second_brain_20261211/final-validation.json).

A real user project has not been enrolled by this implementation. The next stage
is a selected read-only coding-session pilot that evaluates advice/context and
draft usefulness, followed by separately integrated reviewed documentation
application. The production daemon, catalog, canonical write scopes and recovery
history remain outside this rollout.

## Review and publication — 12 December 2026

OpenCode's plan review returned `provider.quota` (HTTP 429). The initial
implementation review was interrupted without a result. A bounded resumed review
also returned `provider.quota` (HTTP 429), before producing findings. The roadmap
fallback uses recorded local diff review and directly verified normal Git
publication. Local review checks exact scope, source/workspace confinement,
private publication/history limits, credential exclusions, fresh source-bound
advice, shared-budget wiring, watch deferrals and independent draft verification
against the retained tests and installed trial. No OpenCode approval is claimed.
Publication and hosted CI outcomes are retained in the final validation record.

## NetOS read-only pilot — 12 December 2026

The operator selected `/Users/yoboxo/Developer/NetOS` and explicitly prohibited
modifying anything inside it. The installed first slice was exercised offline,
with all memory, drafts and evidence outside NetOS and the production roots.
No project code or tests were executed, no model was called, and no production
connection, registration, canonical operation or service activation occurred.

Whole-project initialization refused with `PROJECT_TEXT_BUDGET_EXCEEDED`. An
independent coverage diagnostic found **568 eligible files / 4,625,641 bytes**
after exclusions, beyond the fixed 200-file / 512,000-byte limits. It is not a
saved brain snapshot. The failed private session is retained for inspection;
no partial snapshot was published and no limit or exclusion was bypassed.

A separate session explicitly scoped to `NetOS/console_api` observed **seven
files / 67,679 bytes**. Thirteen CLI operations and 26 audit self-checks passed
with zero unexpected violations. Seven selected source excerpts independently
matched complete file hashes and exact line ranges. Six observations at
five-second intervals completed with zero updates/deferred polls and no model
calls. The offline draft verified current; restart and unchanged-refresh byte/
modification-time reuse passed. A private checkpoint note made the earlier draft
stale, and a fresh draft verified current. NetOS source was never changed to
manufacture a freshness test. A real operator coding change remains untested.

Each FREYA child ran under a macOS sandbox denying writes outside its private
session and denying network/production-root access, with additional Python audit
tripwires for writes, SQLite, network, subprocess, provider and canonical access.
The external driver performed read-only NetOS manifests and external evidence
writes. The first nested-sandbox harness probe was refused by macOS before a
component session existed; the corrected driver retained child confinement.

Initial before/after manifests matched **63,140 entries / 1,089,552,506 hashed
bytes**, with no unreadable or racing files. The longer component interval found
714 new entries under `build` and changed metadata on its parent directory.
Every entry outside `build` matched; none was removed. This is separately retained
concurrent activity, without process attribution. No artifact was restored,
deleted or adopted. Full-tree equality over the longer interval is not claimed.

The pilot exposes product limits rather than completing this milestone. The
natural-language question selected `server.py` lines 1–40, while relevant method
rejection/GET/server-construction code lies later. Correct citation bytes do not
establish adequate context. The offline draft is a file inventory with supplied
notes, not an architectural explanation. Separate static inspection found
conflicting developer setup/version/status documentation; its proposals are
private, source-bound and unapplied. No advice quality, trading performance or
paper-session readiness was evaluated.

Next add explicit persisted bounded scopes within the original project root,
coverage/omission diagnostics and useful multi-match source excerpts. Preserve
confinement and scan/packet/history/model budgets. Repeat the pilot with selected
source, documentation and tests before claiming whole-project usefulness.
Documentation application and proactive conversation remain later stages; this
pilot grants no permission to modify NetOS.

This documentation-only result was checked against the retained trial, source
bindings and manifest differences. `git diff --check` passes. OpenCode review
returned `provider.quota` (HTTP 429), so the roadmap's recorded local review and
directly verified normal Git fallback apply; no OpenCode approval is claimed.
No runtime change or new full-suite test result is claimed by this pilot record.

Private machine-local evidence:

- [Pilot report](/Users/yoboxo/freya_backups/netos_second_brain_20261211T221211Z/pilot-report.json)
  and [coverage diagnostic](/Users/yoboxo/freya_backups/netos_second_brain_20261211T221211Z/coverage-diagnostic.json).
- [Review-only documentation observations](/Users/yoboxo/freya_backups/netos_second_brain_20261211T221211Z/netos-documentation-review.md)
  and [source bindings](/Users/yoboxo/freya_backups/netos_second_brain_20261211T221211Z/review-source-bindings.json).
- [Concurrent build activity](/Users/yoboxo/freya_backups/netos_second_brain_20261211T221211Z/concurrent-build-activity.json).

## Bounded scope repair and NetOS rerun — 12 December 2026

The repair plan above is implemented with persisted scoped session/snapshot v2
contracts, unchanged legacy v1 records and unchanged scan/text/history/model
limits. Explicit relative selections remain under the original pinned root;
selected file/directory deletion is reflected in missing paths and stale drafts.
Scope changes require a new session. Unsafe links, invalid/overlapping paths,
scope metadata corruption and out-of-scope snapshots fail closed. Omitted
subtrees are not read to produce misleading whole-project coverage totals.

Ranked lexical windows now use query/filename matches, term rarity and matching
definition lines. Up to three nonoverlapping 40-line / 2400-byte windows per file
fit within the existing 12-item / 48,000-byte packet. File/candidate-window
omissions are explicit. Sorted scoring inputs retain ranking across process hash
seeds. Hashes and exact UTF-8 line/truncation boundaries remain independently
checkable; this does not establish factual entailment or semantic understanding.

The installed NetOS rerun pins `/Users/yoboxo/Developer/NetOS` and selects eight
explicit paths: `README.md`, `README-DEV.md`, `pyproject.toml`,
`requirements/README.md`, `console_api`, `frontend/public`,
`docs/operator-console.md` and `tests/unit/test_slice11_console.py`. The scope
observes **21 supported files / 239,853 bytes**, reports no missing selection
and 162 omitted boundary entries, with exclusions retained separately.

The original natural-language question now returns `console_api/server.py`
lines **28–67** (routing) and **185–224** (the later GET handler). A second
question returns method rejection, Host validation and server-binding context.
Across both previews, **20 source excerpts** match complete file hashes and
exact line ranges. These are selection/citation checks, not model answers.

Thirteen CLI operations and 26 audit self-checks pass with zero unexpected
violations. Six observations at three-second intervals complete without updates,
deferred scans or model calls. Restart and unchanged-refresh record bytes/times
remain stable. A private checkpoint note stales the old draft and its replacement
verifies current. The offline draft remains a review inventory. No NetOS source
was edited to simulate coding, no project code/tests were run and no service was
activated. A copied historical v1 session is also read without modifying its
original workspace or copied record bytes/times.

The same macOS sandbox and Python audit confinement protect NetOS and production
roots. All 21 observed source manifests and production main/WAL, 106 protected
source, three canonical and 3117 recovery file hashes match during the measured
trial. Full NetOS manifests cover 66,069 entries before / 66,071 after; two
concurrent entries appear under `build`, with no removals or changed existing
entries. Preserve them without process attribution or restoration. Full-tree
equality and ongoing atomic preservation are not claimed. Earlier intermediate
trials, including separate concurrent documentation/build activity, remain in
private evidence rather than being overwritten or treated as this final trial.
The separate, longer implementation-window comparison has changed database
bytes and matching protected source/canonical/recovery hashes. It does not
attribute activity to a process or extend the short trial's database-preservation
claim. No production database restoration or write occurred in this rollout.

All **2775 pytest tests** pass, including **101 second brain cases** (40 added).
Eight standalone suites, seven installed flows, constrained installation,
dependency/processing/controller checks and isolated release without activation
pass. The expanded installed trial exercises an oversized disposable root with
explicit source/document/test selections and late handlers through 20 CLI
operations / 40 audit self-checks; its four HTTP requests remain synthetic.
The real NetOS pilot makes zero model/live requests or production connections.
Model advice usefulness, observed operator coding changes, reviewed documentation
application and conversational/proactive operation remain open.

The later [cited prose/context repair](second-brain-documentation-support.md)
adds the separate documentation contract and versioned retrieval described above.
Its fresh live trial stops on a citation-validation failure before documentation
is attempted; the new prose format is validated with a synthetic installed
transport, and live usefulness remains unproven.

OpenCode review of this repair returned `provider.quota` (HTTP 429). Recorded
local review and directly verified normal Git publication follow the roadmap
fallback; no OpenCode approval is claimed. Final validation binds exact source
hashes to the installed runtime and published commit, with hosted CI recorded
separately.

Private evidence and an offline resume command:

- [Final NetOS pilot](/Users/yoboxo/freya_backups/bounded_brain_20261211T222256Z/netos-pilot-report.json),
  [routing selection](/Users/yoboxo/freya_backups/bounded_brain_20261211T222256Z/routing-quality.json)
  and [boundary selection](/Users/yoboxo/freya_backups/bounded_brain_20261211T222256Z/boundary-quality.json).
- [Private review draft](/Users/yoboxo/freya_backups/bounded_brain_20261211T222256Z/netos-session/review-94af776f017de051cb8d0f212901bd7dd34abec1d0c89bc79adc4455e04e3dd8.md).
- [Offline launcher](/Users/yoboxo/freya_backups/bounded_brain_20261211T222256Z/netos-brain)
  preserves the same external workspace and sandbox/audit protections. Run it
  with `status`, `ask 'your question'`, `draft-doc` or
  `watch --polls 60 --interval 10 --draft-doc`. `ask` previews source context;
  credentials, live advice, SQLite and network are refused by this pilot launcher.
  Watch is finite and foreground; no watcher is left running after the trial.
- [Validation and publication](/Users/yoboxo/freya_backups/bounded_brain_20261211T222256Z/final-validation.json)
  binds the installed runtime, checks, preservation evidence, review and Git/CI
  outcome. Local evidence is not part of the repository commit.
