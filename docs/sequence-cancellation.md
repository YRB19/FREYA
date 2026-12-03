# Cooperative sequence cancellation

[Inspected continuation](sequence-continuation.md) can now prepare an untouched
suffix from a stopped v1–v4 sequence under a new plan hash.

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

## Use

Prepare and inspect the individual children through [task sequences](task-sequences.md).
Add `--cancellable` to `prepare-sequence PROJECT GOAL --step TASK_ID PLAN_HASH ...`.
This saves sequence v3; combining it with the existing `--ask --config` ordering
option saves v4. The plan hash binds the fixed cancellation policy. Default v1/v2
sequences retain their exact schemas/journals and reject cancellation requests.

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  cancel task-REPLACE_SEQUENCE --expected-plan REPLACE_WITH_INSPECTED_PLAN_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-REPLACE_SEQUENCE
```

Global `--db-path` and `--vault-root` select isolated state when needed. `cancel`
returns CANCEL_REQUESTED (exit 0) after its immutable request is durably recorded.
Repeated requests return `replayed: true`. This acknowledges the request, not the
end of an already admitted action. `show` exposes `cancellation_requested` and the
actual journal state; `run` returns CANCELLED (exit 2) at an observed safe boundary.
A cancelled sequence cannot run again or undo earlier child output. Verify and
recovery retain their existing requirements; inspect/recover uncertain children
individually. Direct explicit runs of a child remain separate operator actions.

Requests and admissions serialize under `.control.lock`, separate from `.lock`.
Each admission checks the request and flushes STEP_STARTED under that control
lease. Cancellation can therefore be acknowledged while execution is busy, but
it cannot interrupt a step already admitted before that acknowledgement. After
a successful child, the next admission observes the request and records CANCELLED
without starting another child. If all children were already admitted, the final
result may be SUCCEEDED even with a late request; historical success is preserved.
An interrupted child or uncertain result remains RECOVERY_REQUIRED; cancellation
cannot declare it safely stopped or trigger automatic rollback/replay.

The bounded private `cancel.json` contains only its schema, parent ID and exact
plan hash. Descriptor confinement, ownership/mode/link checks and the control
lease protect request reads/writes. Partial, mismatched, oversized or malformed
requests prevent admission. TASK_BUSY means the operation did not acknowledge a
request; retry explicitly after inspecting the current state. A malformed or busy
control record between steps can leave the last durable step receipt in place;
a later run records recovery rather than automatically continuing. Keep exclusive
control of private state against unrelated same-user writers, as with task journals.

## Validation — 3 December 2026

1185 pytest cases pass, including 30 new cancellation cases covering v3/v4,
legacy rejection, before-run and every-step cancellation, admission/control lease
races, cross-thread cancellation while execution is leased, malformed/unsafe
requests, expected hashes, interruption/owned recovery and late-request replay.
Eight standalone suites, fresh constrained installation and dependency checks,
installed CLI cancellation, budgets and isolated release preparation pass.

An installed-package trial sent a real CLI cancellation from another process while
the parent and child execution leases were held. The admitted JSON task finished
successfully; the other two stayed PREPARED and the parent became CANCELLED.
Source/database fingerprints were unchanged, with no model, network, canonical
or production operations. See the [active trial](/Users/yoboxo/freya_backups/sequence_cancellation_20261203/active_validation.json)
and [validation record](/Users/yoboxo/freya_backups/sequence_cancellation_20261203/validation.json).
OpenCode review was blocked by provider quota (HTTP 429); local diff review and
verified Git fallback are recorded. No deployment or daemon activation occurred.
Explicit inspected continuation/resume remains the next persistence slice.
