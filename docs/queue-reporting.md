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
