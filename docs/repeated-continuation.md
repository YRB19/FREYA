# Repeated continuation and restart inspection

For immutable successor claims and coordinated publication of original/v5/v6
sources, use the explicit [claimed continuation policy](claimed-continuation.md).
The legacy unclaimed v5/v6 commands below retain their existing formats and
refuse sources or ancestors that have acquired a conflicting claimed successor.

Implementation plan recorded before code, 3 December 2026.

Add opt-in --repeatable continuation v6 with a flat, bounded lineage of at most
four stopped ancestor sequences. Accept v1–v6 sources without changing v5's
one-hop contract. Bind every ancestor plan, journal and cancellation snapshot;
check exact source links, original project/goal/order and suffixes under all
ancestor/control/original-child leases. Validate each prefix boundary against
its parent's durable step admissions. Verify each completed child once; reject
uncertain/recovered/failed children and untouched members with outputs. Persist
a new inspected cancellable plan only when work remains. No action/model call
occurs in preparation. No ancestor history or cancellation record is rewritten.

Before suffix actions, recheck all lineage snapshots, prefix freshness and exact
remaining bindings under held leases. Completed replay verifies local integrity
without network; explicit verification refreshes prefix and suffix. Bound depth
and reject cycles, duplicate ancestors/members, forged/skipped links and changed
snapshots. Existing sequence versions and default v5 behavior remain exact.

Add read-only reconcile TASK_ID: acquire leases and report parent/journal hashes,
child states and conservative next-step classification. Do not call a model,
service, subprocess, action, recovery or event writer. State/source freshness
and lineage approval remain unverified until explicit continuation preparation.
Interrupted parent recording, recovery and new inspected run remain explicit.

Test repeated cancellations/interruption, v5-to-v6 migration, all lineage pins,
attested boundaries, limits, leases, replay, restart inspection and cross-process
installed flows. Run full regressions, eight standalone suites, fresh install,
budgets, isolated release preparation and ten CI jobs. Attempt OpenCode review;
record quota before verified Git fallback. Preserve production PLAN_ONLY,
canonical notes and recovery history. No daemon activation or automatic restart.

## Use

Default `prepare-continuation` retains the one-hop v5 contract. Opt in to v6 with
`--repeatable`; each new preview requires the stopped source's inspected plan and
journal hashes. A v6 plan accepts stopped v1–v6 sources and binds at most four
ancestor sequences. Reaching that limit requires operator review and newly
prepared work; it never silently resets lineage or retries a completed child.

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks reconcile task-SOURCE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-SOURCE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-continuation task-SOURCE --expected-plan SOURCE_PLAN_HASH \
  --expected-journal SOURCE_JOURNAL_HASH --repeatable
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-NEW
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  run task-NEW --expected-plan NEW_INSPECTED_PLAN_HASH
```

Global `--db-path` and `--vault-root` select isolated state. The flat receipt holds
every ancestor's plan/journal/cancellation hashes, original child bindings and
verified prefix hashes. Each link must preserve the root goal, project, order and
exact remaining suffix. Its boundary must match durable successful steps, with
only one additional independently verified success allowed for an admitted child
whose parent success receipt was interrupted. Every ancestor/control/child lease
stays held through prefix checks and suffix execution. A service prefix makes
one fresh read per completed member during preview, pre-action checks and explicit
verification, regardless of lineage depth. No model call occurs.

`reconcile` is an inspection of one sequence's stored state and bound child
journals. It reports hashes, cancellation, child states and a conservative next
step. `CONTINUATION_PREVIEW_AVAILABLE` permits attempting a preview; freshness,
lineage approval and artifact integrity remain `NOT_CHECKED`. Missing or invalid
records fail inspection. Active leases return busy. It never launches an action,
reads a remote service, performs recovery, records an interruption or edits a
journal. Lease files follow the existing task inspection behavior. A parent
interrupted mid-run still needs its explicit inspected `run` handling to record
RECOVERY_REQUIRED before a continuation can be prepared. Uncertain, failed or
recovered children need individual review; no child is automatically retried.

Completed replay checks every original child's local artifact integrity without
loading ancestor records or contacting services. Explicit `verify` refreshes the
entire lineage and all children; a changed ancestor can block verification while
leaving historical success intact. Cancelling a new continuation uses its own
ID and plan hash. No old cancellation or event record is removed or rewritten.
Automatic restart execution, child retries/replacements and durable preferences
remain open milestone-3 work.

## Validation — 3 December 2026

1274 pytest tests pass, including 48 repeated-continuation/restart cases. Coverage
includes all original sequence schemas, v5 migration, repeated stops and unflushed
success receipts, four-source limits, changed ancestor snapshots, forged links and
prefixes, uncertain children, held leases, no-network replay and read-only restart
inspection. Eight standalone suites, fresh constrained installation/dependency
checks, installed CLI flows, performance budgets and isolated release preparation
pass. The installed CLI validation exercises a v3→v5→v6→v6 chain.

A separate installed cross-process trial cancelled during two successive active
JSON checks, then prepared and executed only the last untouched check. Fresh CLI
processes inspected restart state, verified all three outputs and replayed the
result. Ancestor/prefix records, source files and database fingerprints were
unchanged. See the [active trial](/Users/yoboxo/freya_backups/repeated_continuation_20261203/active_validation.json)
and [validation record](/Users/yoboxo/freya_backups/repeated_continuation_20261203/validation.json).
OpenCode review returned quota HTTP 429; local diff review and verified Git
fallback apply. Release preparation did not activate the daemon. Production stays
PLAN_ONLY; canonical notes and recovery history were not touched.
