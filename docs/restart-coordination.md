# Bounded restart coordination

Implementation plan recorded before code, 5 December 2026.

Add prepare-restart with one to three explicit source task/plan/journal bindings.
This first coordinator supports safely stopped v7–v11 sources: v7/v8/v9 route to
replacement-aware v9; v10/v11 route to v11. Original/v5/v6 work retains its manual
continuation policy because it lacks the immutable successor claims required for
crash-safe coordinated publication. Never scan a workspace or infer new work.

Prepare a new freya.restart-task.v1 with fixed ordered source snapshots and exact
continuation previews (schema, project, goal, children, profile and full receipt).
Capture through existing guarded continuation services, rejecting existing claims
on newly queued sources, changed expected hashes, unsafe work, exhausted bounds,
duplicates and oversized plans before new workspace creation. Plan preparation
publishes no successor and performs no child action. Fresh successful service
prefixes may require bounded GETs. Keep existing continuation/replacement caps.

Running the inspected restart hash publishes at most three continuation previews,
never runs children. Recheck each exact preview inside its existing source/ancestor/
control/member leases before publication, using an optional expected-preview
binding in the existing v9/v11 preparation path. Same-source races adopt only the
exact matching immutable successor. Source/claim changes fail-stop; preserve all
already published previews and remaining work. No rollback, recovery or cleanup.

Use a closed bounded durable journal with exact ordered admission and publication
receipts. Interruption at STARTED/admitted/publication boundaries may resume only
this idempotent preview publication. Before-claim orphans remain inert; after-claim
interruption adopts the same successor. Record publication before moving on.
Completed replay returns local durable publication receipts without ancestors,
network or new actions. A successful coordinator means previews published, never
child success or execution authorization. Operators inspect/run successor hashes.

Support cooperative cancellation between publication admissions; an admitted
publication may finish. A cancelled/failed batch is terminal and never silently
restarts. Read-only reconciliation distinguishes pending publication, interrupted
idempotent publication, terminal outcomes and historical completion, with unchecked
freshness. Explicit verification checks published bindings and complete pinned
source history/fresh prefix, while reporting successor current states separately
from child verification. Recovery cannot delete artifacts or grant execution.

Test schema routes/caps, fixed binding and ordering, no child/model/canonical
operations, source/receipt/claim changes, all relevant leases, successor races,
publication/journal crash boundaries, cancellation, fail-stop, closed journals,
byte limits, idempotent completed replay and read-only reconciliation. Extend the
fresh-process installed task trial with coordinated publication and separate
successor execution. Run full tests, constrained install, four installed flows,
eight standalone suites, budgets, isolated release and ten CI jobs. Attempt scoped
OpenCode review, recording quota plus local diff review/verified Git fallback if
needed. No production activation or canonical/recovery-history writes.

## Operator flow

Inspect each stopped v1–v12 sequence source with `show`. Choose one to three sources in the
order their previews should be published, and supply their exact plan/journal
hashes. Every source must be safely cancelled with a matching request, or recorded
RECOVERY_REQUIRED / INTERRUPTED_NO_AUTOMATIC_RESUME with eligible untouched work.

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-restart \
  --source SOURCE_TASK_ID SOURCE_PLAN_HASH SOURCE_JOURNAL_HASH
```

Repeat `--source` for additional explicit sources, up to three. Preparation saves
a `freya.restart-task.v1` plan with the source cancellation snapshots and complete
ordered continuation previews. It creates no continuation successor or child
artifact. Inspect the coordinator with `show`, then supply its inspected hash to
`run`. That operation publishes previews only. Each returned `publications` entry
contains a continuation task ID and plan hash; inspect and run those successors
separately when ready. Coordinator SUCCEEDED means publication completed, never
that the underlying child work succeeded or acquired execution authorization.

Explicitly inspected successor plan/journal hashes can also enter a bounded
[execution queue](execution-queue.md). Its separate inspected hash authorizes only
those fixed runs and independent result verification; interrupted queue actions
require inspection.

Original v1–v4, legacy v5/v6 and claimed v12 sources use the
[claimed v12 policy](claimed-continuation.md); v7/v8/v9 sources use the existing
replacement-aware v9 policy; v10/v11 use v11. Each retains full historical evidence, exact original intent and current
replacement/continuation caps, including the shared four-safe-source allowance.
Legacy v5/v6 history counts toward the v12 four-source cap, without backfilling
historical claims. Standalone tasks retain their separate workflows. An already
claimed source is refused when preparing a new batch; inspect its successor.

Each fresh publication rechecks the entire exact preview while the source,
ancestor/control and unique historical/current child leases remain held. If a
newly completed admitted child would change the verified prefix or suffix after
batch inspection, publication refuses that changed preview. A concurrent batch
may publish the same preview first; the coordinator can adopt only the exact
matching immutable successor, including its current state. It never runs it.

The journal uses exact ordered STEP_STARTED / STEP_PUBLISHED receipts. If the
process stops before a claim, an inert continuation orphan may remain; after the
claim, rerunning the same inspected coordinator hash adopts the same successor.
STARTED and interrupted admitted/published states may resume this publication-only
operation. No loop resumes child actions. A guard failure records FAILED and stops
later admissions, retaining earlier publications. Failed/cancelled batches are
terminal; repeating run returns their existing receipts without retry or cleanup.

`cancel` uses the control lease and can be called while publication holds the
batch journal lease. Cancellation stops subsequent admissions; an admitted
publication, including one interrupted before the request, may finish. Cancellation
does not retract a published preview. `recover` refuses because the coordinator
owns no child artifact to remove. The private workspace still requires cooperative
exclusive ownership.

Completed replay returns local durable publication receipts without ancestors,
network or fresh child checks. Read-only `reconcile` reports whether the batch is
prepared, interrupted and eligible for idempotent publication, terminal, or
historically completed, retaining NOT_CHECKED source/lineage freshness. Explicit
`verify` checks each exact published binding, full source history and fresh
successful prefix; it reports `successor_state` separately and marks child results
NOT_VERIFIED. Use the successor's own verification to check its child results.
A busy/changed source stops publication. I/O interruption may leave an admitted
publication that can be inspected and resumed under the same coordinator hash.

## Validation — 5 December 2026

1974 pytest tests pass, including 106 new coordinator regressions. The 234-case
legacy continuation/cancellation subset also passes. Coverage includes all five
source schema routes and completed-prefix lengths, one-to-three source order,
closed inputs/plans/journals, unsafe/legacy/depth refusal, exact preview changes,
all historical/control/member and batch leases, same-claim races, every admission/
publication journal interruption, both claim crash windows, partial fail-stop,
control-lease cancellation, byte limits, bounded fresh GETs, and ancestor-independent
completed replay. A newly completed admitted child, including one already used by
an external successor, cannot silently alter the inspected batch preview.

Constrained fresh install/dependency checks, eight standalone suites, all four
installed CLI flows, performance budgets and isolated release preparation pass.
The installed task trial interrupts before the batch publication journal receipt
but after successor-claim durability, then resumes through a fresh CLI process.
It adopts that same successor, verifies its publication, proves children remain
PREPARED and only executes the successor under a separate explicit hash. Source
and database fingerprints plus historical plans/journals/reports remain unchanged.

OpenCode returned provider.quota HTTP 429; local diff review and directly verified
Git push are the fallback. Evidence: [validation record](/Users/yoboxo/freya_backups/restart_coordination_20261205/validation.json)
and [installed task trial](/Users/yoboxo/freya_backups/restart_coordination_20261205/installed-task.json).
No production activation, canonical operation or production recovery-history
rewrite occurred. Claim-safe coordination for original/v5/v6 chains was added
subsequently through the [claimed continuation policy](claimed-continuation.md).
Automatic child restart execution remains open.
