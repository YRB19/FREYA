# Queue priorities and elapsed-time budgets

Implementation plan recorded before code, 6 December 2026.

Add opt-in execution-queue v2 through prepare-execution --max-seconds, with
optional --priority values corresponding to explicitly supplied targets. Accept
integer priorities 0–9, larger first; ties retain input order. Accept an integer
elapsed-time admission budget of 1–3600 seconds. Bind priorities, original input
positions, complete target plans and budget in the immutable inspected queue.
Require a new preview/hash to change them. Preserve v1 formats and behavior.

Reuse the existing three-target/nine-child limits, exact prepared plan/journal
bindings, disjoint work, full history/claims, held target leases, cancellation,
independent verification and no automatic action resume. Add narrow base hooks
for plan/entry shape, journal metadata, runtime and admission. No model, discovery,
priority inference, background scheduler, canonical operation or remote write.

Start a monotonic nanosecond clock after exact queue validation under its lease.
Check cancellation and elapsed time before accessing each target, then again
under the queue control lease immediately before durable target admission. Use
one clock sample for the admission decision and its receipt. An expired budget
records terminal BUDGET_EXHAUSTED and leaves later targets untouched. An admitted
target may finish its bounded children and independent verification after the
deadline. Fully completed work remains SUCCEEDED, even after an overrun. This
limits new admissions; it is not a hard process-kill deadline.

Record nondecreasing bounded integer elapsed_ns metadata on all post-PREPARED v2
events, retaining existing closed step receipts. Reject invalid timing, reordered
priorities, expired admissions, early/final/active budget stops and unknown shapes.
Never use wall-clock journal timestamps for budget decisions. Interrupted runs
record recovery with their last durable elapsed observation, without starting a
new clock or accessing targets. Terminal replay/reconcile/inspection stay local;
fresh verification still requires success and exact terminal target receipts.
Expose recorded elapsed time and remaining explicit targets without freshness
claims. Budget exhaustion grants no retry or rescheduling authority: inspect and
prepare a new explicit queue for untouched work. Cancellation stays independent.

Test all supported successor routes, stable priorities including mixed projects,
exact bounds/types, unchanged v1 behavior, expiration before/between admissions,
time consumed by prechecks and verification, admitted-target overrun, cancellation
precedence, clock failure/backwards samples, all interruption windows, forged
timing/schedules, leases, local replay and bounded service reads. Extend installed
CLI trials with priority order, deterministic isolated budget exhaustion and fresh
process replay/requeue. Run full tests, eight standalone suites, four installed
flows, constrained fresh installation/dependency checks, budgets, isolated release
and ten CI jobs. Use OpenCode review and publication when available; record any
blocker and local review/direct Git fallback. Preserve production and old history.
