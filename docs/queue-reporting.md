# Cross-project queue status and reporting

Implementation plan recorded before code, 7 December 2026.

Add a read-only `report-queues --queue TASK_ID` command with one to ten explicit,
unique execution-queue IDs. Support v1 fixed-order and v2 scheduled queues. Validate
all IDs and bounds before any queue access; do not scan or discover task folders.
Reuse the existing queue plan/journal/cancellation validation under the queue's
ordinary and control leases. Never open target, child or ancestor records, read
live project evidence, start a clock/model/network call, append a journal, create
an execution preview or resume work. Reporting may take existing private leases;
it does not create a missing workspace or change plans, journals or claims.

Return compact per-queue snapshots with exact plan and observed journal hashes,
recorded state, cancellation request, next inspection step, fixed ordering or v2
priorities/budget/last recorded elapsed time. Derive each target's project, goal
and prepared binding from the validated embedded plan. Distinguish a durable
completion receipt, admission without completion receipt and no admission receipt.
Retain completion journal/verification hashes and typed stop details. These are
historical queue observations, never assertions of current target state. A target
without an admission receipt may have been acted on elsewhere.

Group available target occurrences by project. Count receipt categories, not
unique work or live completions. Flag targets repeated across the selected queues
with their queue and plan bindings; do not merge, choose a winning history or
infer rescheduling authority. Reports are coherent per queue under its leases,
not atomic across all queues. All target/result/lineage/source freshness stays
NOT_CHECKED. Queue record validation alone never establishes current source,
claim, output or registry validity.

Busy, missing, unsupported, unsafe or malformed queues produce bounded per-queue
unavailable rows with fixed error codes and no unvalidated plan content. Preserve
other available observations and return PARTIAL/CLI exit 2. A fully observed report
returns REPORTED/exit 0 even when queues are stopped; that describes observation
coverage, not task success. Keep global input errors distinct. Bind the compact
report with a deterministic hash and cap encoded output size. Preserve existing
show/reconcile/run/verify behavior and all task schema contracts.

Test both queue versions and supported target schemas, projects/priorities,
success/failure/cancellation/budget stops and interruption windows; exact receipt
hashes, partial coverage, input limits/duplicates/types, overlap accounting,
forged plans/journals/cancel records, unsafe paths/leases, no target/clock/network
access and unchanged source/database/history. Extend installed fresh-process CLI
trials with success/stopped/partial reports and explicit overlap reporting. Run
full tests, eight standalone suites, four installed flows, constrained fresh
installation/dependency checks, processing budgets, isolated release preparation
and the ten-job CI matrix. Attempt OpenCode review/publication; record quota or
connection blockers and use local diff review/directly verified Git as allowed by
the roadmap. No production activation, canonical write, secret access or recovery
history rewrite. Longer three-project trials, cost budgets and unattended task
execution remain later work.

## Operator flow

Pass the exact queue IDs you want to observe. There is no workspace scan, discovery
or implicit inclusion of other queues:

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" report-queues \
  --queue FIRST_QUEUE_TASK_ID --queue SECOND_QUEUE_TASK_ID
```

Select one to ten unique v1/v2 execution queues. Report order follows the input;
target order follows each inspected queue's saved order. The report includes
project and original goal labels from embedded plans, prepared target bindings,
queue plan/journal hashes, recorded state, cancellation, next inspection step,
and v2 priorities, budget and last recorded elapsed time. No full target plan or
source excerpts are copied into the report. A deterministic `report_hash` binds
the redacted report; remove that field and hash its canonical encoded JSON to
recompute it. This hash is an observation identifier, not execution authorization.

Each target has one historical `receipt_state`:

| Value | Meaning in this queue's journal |
| --- | --- |
| COMPLETED_RECEIPT | A durable queue completion receipt records independent verification at that time. Its terminal target journal and verification hashes are included. |
| ADMITTED_NO_COMPLETION_RECEIPT | Admission was recorded, but no queue completion receipt exists. The target may have failed, been interrupted, or finished without a durable queue receipt. Inspect it separately. |
| NO_ADMISSION_RECEIPT | This queue has not recorded admission of this target. Another queue or direct run may have acted on it; this does not establish untouched work. |

`projects` groups available target occurrences by their historical project label
and counts those receipt categories. `target_occurrences` counts queue entries;
`unique_target_plan_bindings` counts distinct task ID/plan hash pairs, with no
freshness guarantee. `overlapping_targets` lists task IDs observed in more than
one selected queue, including each queue/plan binding and receipt category.
Histories remain separate even when one queue records completion and another
still has no admission. Do not add these counts as if they were unique live tasks.

All target, result, lineage and source freshness is NOT_CHECKED. No target,
ancestor, child, claim, output, source, live registry or network is consulted.
Success is historical; report collection never replaces explicit `verify`.
Likewise, a stop or missing admission never grants continuation/retry/requeue
authority. Inspect current target state before preparing any new work.

Each snapshot is validated while holding that queue's ordinary and control leases.
The report is **not atomic across queues**. Busy queues return QUEUE_BUSY without
waiting; missing queues return QUEUE_NOT_FOUND; unsupported tasks return
NOT_AN_EXECUTION_QUEUE; unsafe or invalid records return QUEUE_RECORD_UNAVAILABLE.
Those rows contain no unvalidated plan content and do not contribute project or
target totals. Other available queues remain visible.

`status: REPORTED` and CLI exit 0 mean all requested queues were observed, even
when their recorded task outcomes are failed, cancelled or uncertain. `PARTIAL`
and exit 2 mean at least one queue was unavailable. Invalid global inputs also
exit 2 before queue access. A missing private workspace is never created. Reporting
may acquire private lease files but does not change plans, journals, cancellations,
claims, results, source data or recovery history. Encoded output is capped at
256000 bytes. No clock runs; elapsed observations never include idle or downtime.

## Validation — 7 December 2026

2446 pytest tests pass, including 101 new queue-report regressions. They cover all
eligible successor schemas, both queue formats, three registered fixture projects,
priority order, all recorded state boundaries, actual interrupted runs, missing
completion receipts, pending cancellation, exact observed hashes, overlap totals,
partial/all-unavailable coverage, input/output limits, forged timing/bindings and
receipts, unsafe files, queue/control leases, clock/target-free reads, redaction
before hashing, non-atomic snapshots and missing-workspace refusal.

Fresh constrained installation and dependency checks, eight standalone suites,
four installed CLI flows, processing budgets and isolated release preparation
pass. Fresh CLI processes report mixed success/recovery/budget states and an
explicit requeue without merging overlapping target histories. They check report
hashes, partial-coverage exit codes and unchanged histories/source/database bytes.
No production activation, canonical write, credential access or recovery-history
rewrite occurred. The three-project case is a synthetic fixture evaluation, not
a longer unattended production trial.

OpenCode review returned provider.quota (HTTP 429); local diff review checks the
queue-only read boundary, historical receipt semantics, overlap accounting,
closed validation, leases, partial errors, redaction/hash/byte bounds and CLI
compatibility. Normal Git publication is verified directly against the remote
head and the ten-job CI matrix.

Evidence: [validation record](/Users/yoboxo/freya_backups/queue_reporting_20261207/validation.json),
[installed task trial](/Users/yoboxo/freya_backups/queue_reporting_20261207/installed-task.json)
and [review quota result](/Users/yoboxo/freya_backups/queue_reporting_20261207/opencode-review.jsonl).

## Repeated controller trial — 8 December 2026

[Controller evaluation](controller-evaluation.md) uses these reports across repeated
three-project temporary cycles. It verifies overlap accounting, partial coverage,
historical freshness and completed targets without queue receipts while preserving
stopped history. The trial report captures hashes before deleting its temporary
artifacts; it is an evaluation record, not new execution or fresh-result authority.
