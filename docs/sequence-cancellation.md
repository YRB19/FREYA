# Cooperative sequence cancellation

Implementation plan recorded before code, 3 December 2026.

Add opt-in cancellable sequence schemas v3 (operator order) and v4 (model order),
with a fixed between-step admission policy. Keep v1/v2 plan and journal contracts
exact. Preparation uses --cancellable; cancelling requires the inspected parent
hash. Cancellation writes one bounded immutable request in the private parent
workspace under a separate nonblocking control lease. It does not need the main
execution lease, so an active child may finish and verify normally.

Each step admission takes that same control lease, checks the hash-bound request,
and records STEP_STARTED before releasing it. A request acknowledged before an
admission prevents that and all later sequence steps. An already admitted child
may complete; do not kill it or undo earlier outputs. Record CANCELLED at a safe
boundary. Interrupted/uncertain children still require recovery, never a false
clean cancellation. Requests after completion cannot rewrite historical success.
Repeated cancellation is idempotent; malformed, oversized, linked or mismatched
requests fail closed before another action. Inspection exposes request status.
Run/verify/replay/cancel call no model. No resume is added in this slice.

Test cancellation before run, during every step, admission/request races,
concurrency, wrong hashes, tampered requests, legacy compatibility, uncertainty,
completed replay, model-ordered cancellation and installed CLI flows. Run full
regressions, eight standalone suites, fresh installation, budgets, isolated
release preparation and ten CI jobs. Attempt OpenCode review/commit/push or
record quota and use verified Git fallback. Preserve production PLAN_ONLY and
canonical/recovery records. Explicit inspected continuation remains next.
