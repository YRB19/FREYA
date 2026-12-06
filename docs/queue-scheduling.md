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

## Operator flow

Inspect the exact prepared continuation v9/v11/v12 targets and their plan/journal
hashes as described in [execution queues](execution-queue.md). Add `--max-seconds`
to opt into a v2 queue, with an integer admission budget from 1 to 3600 seconds.
Omitting both scheduling options preserves the existing fixed-order v1 policy.

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-execution \
  --target FIRST_TASK FIRST_PLAN_HASH FIRST_JOURNAL_HASH --priority 2 \
  --target SECOND_TASK SECOND_PLAN_HASH SECOND_JOURNAL_HASH --priority 9 \
  --max-seconds 60
```

Higher numbers run first. Here the second supplied target runs before the first.
Priorities are integers 0–9; equal priorities keep input order. Supply exactly one
`--priority` per target in the same input order, or omit all priorities to use zero
for every target. Priorities require an explicit `--max-seconds`. Up to three
independent targets may belong to different explicitly registered projects.

The preview includes each full target plan, priority and original `input_index`,
plus the budget. Inspect its final sorted order and use the new queue's own hash
with `run`. Changing priorities or the budget requires a new preview/hash. No
priority is inferred from project facts, model output or preferences. Existing
three-target/nine-child limits, exact bindings, claims, private leases and result
verification remain in force.

The budget controls **new target admissions**. It starts after exact queue
validation under the queue lease. Cancellation and elapsed time are checked
before touching each target and again immediately before admission under the
queue control lease. The admission receipt and decision share one monotonic clock
sample. Preparation, waiting before `run` and later verification commands do not
consume this run's budget. Wall-clock timestamps do not control it.

An admitted target may finish its bounded children and independent verification
after the deadline. It is not killed or partially undone. If all targets finish,
the queue succeeds even after an overrun. Otherwise BUDGET_EXHAUSTED records the
stop and leaves subsequent targets unadmitted. CLI `run` returns exit 2 for that
state. Cancellation stops later admissions independently and takes precedence at
the same check; target failure or verification uncertainty retains its own cause.

`show` exposes `recorded_elapsed_ns` from the last durable observation, the bound
budget and the remaining explicit targets. Remaining-target freshness is
NOT_CHECKED: inspect those targets before preparing a new queue. Budget exhaustion
is terminal; repeating `run` replays local receipts without starting another clock
or accessing targets. An explicit new queue can bind only still-prepared targets
and its own budget. No retry or rescheduling authority is granted by the old stop.

Any interrupted queue still requires inspection without action resumption. Its
recovery record retains the last durable elapsed observation; it does not invent
an elapsed duration for downtime or reset the budget. Clock failures or backwards
samples stop before further admission. Local replay, `show` and `reconcile` use no
clock. Explicit queue `verify` still requires full success and fresh independent
target verification; it never treats budget exhaustion as task completion.

The plan and journal stay separate from production scheduling. This adds explicit
operator priorities and cooperative elapsed admission limits; unattended task
discovery and background execution remain future work.

## Validation — 6 December 2026

2345 pytest tests pass, including 103 new scheduling regressions and the 236-case
execution/restart compatibility subset. Coverage includes all eligible successor
routes, stable operator priorities across three registered fixture projects, exact
nanosecond deadline boundaries, precheck/verification/receipt time, admitted-target
overrun, cancellation precedence, clock failures/backwards samples, interruption
windows, closed forged plans/journals, leases, bounded GETs and local replay.

Fresh constrained installation and dependency checks, eight standalone suites,
four installed CLI flows, processing budgets and isolated release preparation
pass. The installed scheduling trial runs the higher-priority target first,
records a deterministic isolated budget stop, replays it in fresh CLI processes
and prepares a new explicit queue for only the untouched target. Source/database
fingerprints remain unchanged. No production activation, canonical operation,
credential access or production recovery-history rewrite occurred.

OpenCode review returned provider.quota (HTTP 429). Local diff review checked
closed plan/journal validation, v1 compatibility, target/control leases, the shared
admission clock sample, fail-stop, independent verification and clock-free replay.
Normal Git publication is checked directly against the remote head and CI.

Evidence: [validation record](/Users/yoboxo/freya_backups/queue_scheduling_20261206/validation.json),
[installed task trial](/Users/yoboxo/freya_backups/queue_scheduling_20261206/installed-task.json)
and [review quota result](/Users/yoboxo/freya_backups/queue_scheduling_20261206/opencode-review.jsonl).

## Historical reports across queues — 7 December 2026

Use [queue reporting](queue-reporting.md) to observe up to ten explicitly selected
v1/v2 execution queues together. It groups recorded receipts by project, includes
priorities/budget observations, flags overlapping target histories and preserves
partial coverage when a queue is unavailable. Reporting does not verify or run
targets, establish current untouched work, or grant rescheduling authority.
