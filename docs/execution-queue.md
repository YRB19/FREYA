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
