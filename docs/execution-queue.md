# Bounded execution of inspected successors

Implementation plan recorded before code, 5 December 2026.

Add prepare-execution with one to three explicit successor task/plan/journal
bindings. Accept only PREPARED claimed continuation v9/v11/v12 plans, with no
pending cancellation, exact immutable successor claims, full bound history,
fresh verified prefix and untouched suffix. Store their complete immutable plans
in a new freya.execution-queue.v1 preview. Reject duplicate/overlapping target,
source and current child IDs, malformed contracts and oversized plans before
creation. No scans, model calls, successor publication or preparation-time action.

Run only the inspected queue hash, in fixed order, at most three target runs and
nine child actions. Hold each target's ordinary lease across exact prepared
journal checking, queue admission, its existing sequence execution and independent
verification. Factor the sequence's existing run/verify bodies into locked entry
points without changing public semantics; existing continuation guards keep all
ancestor/control/member leases and caps. Verify each successful target's results
independently before recording queue success, binding its terminal journal and
verification receipt. Stop subsequent targets on failure, uncertainty or a
verification error. Never change earlier history to force success.

Use a strict bounded journal with exact ordered admissions/completion receipts.
Any interrupted queue run records RECOVERY_REQUIRED without accessing or resuming
targets, even if a target finished before its queue receipt. No automatic action
retry or adoption of independently completed work. Inspect each target and prepare
a new explicit queue for only untouched work. Terminal replay is local and never
checks targets or performs network actions; explicit verify checks the exact saved
terminal journals and fresh independent results. Reconciliation is read-only.
Cancellation uses a control lease and stops later target admissions; an admitted
target may finish its bounded children. Its own cancellation remains separate.
Recovery cannot remove artifacts or authorize replay.

Test all claimed successor routes, mixed fixed order, disjointness, exact hashes,
changed history/claims/prefix/suffix, leases through execution/verification,
cancellation, failures, unverified results, every journal interruption boundary,
concurrent queues, strict forged plans/journals, byte/action bounds, bounded GETs
and ancestor-independent local replay. Extend installed CLI trials with fresh
process queue execution, interruption with preserved target outputs and separate
inspection/requeue of untouched work. Run full tests, eight standalone suites,
four installed CLI flows, constrained fresh install/dependency checks, budgets,
isolated release and ten hosted CI jobs. Attempt scoped OpenCode review; record
quota and local diff review/direct Git verification fallback if unavailable.
No production activation, canonical operation, credentials or old recovery writes.

## Operator flow

Use `show` to inspect each published continuation's plan, journal hash and current
state. Only prepared claimed continuations v9, v11 and v12 are eligible; preparing
an execution queue never publishes a successor or runs children. Each target must
have a fresh verified prefix, untouched suffix, intact full lineage and its exact
immutable successor claim. Pending target cancellation refuses admission.

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-execution \
  --target SUCCESSOR_TASK_ID SUCCESSOR_PLAN_HASH SUCCESSOR_JOURNAL_HASH
```

Repeat `--target` for up to three independent successors, in execution order. The
queue stores their full immutable plans for inspection, including project, goal,
child bindings and historical receipts. Shared target/source/current child IDs
refuse. Inspect the returned queue with `show`, then supply the queue's own hash
to `run`. This explicitly authorizes only those exact successor hashes, with at
most three sequence runs, nine child actions and three full independent target
verifications. No model, arbitrary command, canonical operation or remote write
is added. Existing child contracts, timeouts and continuation/replacement caps
still apply; this queue neither selects new work nor grants retry authority.

Each target journal lease stays held from its exact prepared-hash check through
queue admission, the normal sequence runner, independent result verification and
the durable queue completion receipt. Sequence guards retain their existing
source/control/member leases. A competing queue or separate runner can never
silently reuse a now-completed target under its old prepared journal hash.

Successful target results are independently verified before a STEP_SUCCEEDED
receipt records their terminal journal and verification hashes. A target failure
or cancellation stops later admissions. An uncertain outcome or failed independent
verification records RECOVERY_REQUIRED. Earlier target results remain preserved;
no rollback, deletion or historical rewrite is attempted.

Any interrupted STARTED, STEP_STARTED or STEP_SUCCEEDED queue is recorded as
RECOVERY_REQUIRED on its next `run`, without accessing targets or executing more
work. Even a completed target whose queue receipt was interrupted is never
silently adopted. Inspect and verify each target separately. If work remains,
prepare a new queue with only separately inspected, untouched PREPARED successors
and their current hashes. Partly executed targets need their existing explicit
continuation/replacement workflow; the queue never resumes their child actions.

`cancel` is cooperative between target admissions. It uses the queue control lease
while execution holds the journal lease. An admitted sequence may finish its
bounded children and verification; cancellation prevents the next target from
being admitted. To stop later child admissions within the current target, cancel
that target under its own inspected hash. Neither request retracts existing work.

Terminal replay returns the local queue receipts without opening targets,
ancestors or the network. It reports historical completion, with result freshness
NOT_CHECKED. Explicit `verify` requires a successful queue, exact saved terminal
target journals and fresh independent results, including full lineage and claims.
It refuses changed evidence or outputs without rewriting the historical success.
Service prefix members are checked once at preparation, once during target run
and once during independent verification; explicit queue verification checks them
again. Successful service children retain their existing bounded GET contracts.

Read-only `reconcile` distinguishes prepared, cancelled/failed, interrupted and
historically completed queues. It reports NOT_CHECKED lineage/result freshness and
does not probe or resume targets. `recover` refuses automatic execution or artifact
removal. Production deployment and unattended queue scheduling remain separate.

## Validation — 5 December 2026

2242 pytest tests pass, including 130 new execution-queue regressions. The 321-case
sequence/claimed-continuation/restart compatibility subset also passes. Coverage
includes all supported successor routes and prefix lengths, mixed fixed order,
closed explicit inputs/plans/journals, exact prepared hashes, action and byte
limits, overlapping work, changed source/claim/prefix/suffix evidence, all relevant
leases, held target leases through action/verification/receipt, competing queues,
each queue/target journal interruption boundary, cancellation at both levels,
partial fail-stop, unverified results, bounded GETs and local terminal replay.

Fresh constrained installation/dependency checks, eight standalone suites, all
four installed CLI flows, processing budgets and isolated release preparation
pass. The installed task trial executes two explicitly bound successors and
verifies their results independently. A second trial interrupts after target
success and verification but before the queue receipt: fresh CLI processes require
inspection without adopting or rerunning that target, preserve its outputs, and
execute only the separately inspected untouched target in a new queue. Source
and database fingerprints remain unchanged. Evidence:
[validation record](/Users/yoboxo/freya_backups/execution_queue_20261205/validation.json)
and [installed task trial](/Users/yoboxo/freya_backups/execution_queue_20261205/installed-task.json).
No production activation, canonical operation, model call or production recovery
rewrite occurred in these trials.

OpenCode reviewed the diff. Five P3 findings were fixed: unreachable cancellation
receipts, malformed journal value handling, exact eligibility tests, explicit
verification/sequence-entry lease coverage and execution-specific errors. Local
evidence links retain the repository's existing artifact-reference convention.
See the [review resolutions](/Users/yoboxo/freya_backups/execution_queue_20261205/opencode-review-resolutions.json).

## Opt-in priorities and admission budgets — 6 December 2026

The [queue scheduling policy](queue-scheduling.md) adds `--max-seconds` and optional
per-target `--priority` values to this preparation command. These create a new v2
plan whose inspected hash binds sorted priorities and the cooperative elapsed
admission budget. Omitting both options preserves this v1 format and behavior.
Admitted targets may finish after the deadline; later admissions stop without
rescheduling authority. All exact target bindings, historical limits, leases,
verification, cancellation and interruption rules above remain in force.

## Historical reports across queues — 7 December 2026

Use [queue reporting](queue-reporting.md) to observe up to ten explicitly selected
v1/v2 execution queues together. It groups recorded receipts by project, includes
priorities/budget observations, flags overlapping target histories and preserves
partial coverage when a queue is unavailable. Reporting does not verify or run
targets, establish current untouched work, or grant rescheduling authority.
