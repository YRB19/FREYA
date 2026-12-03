# Inspected sequence continuation

Implementation plan recorded before code, 3 December 2026.

Prepare a new cancellable sequence v5 from a cancelled or safely interrupted
v1–v4 sequence, requiring its inspected plan and journal hashes. Preserve the
original records and cancellation request. Under source/control/all-child leases,
verify the successful prefix independently and require every remaining child to
be PREPARED. Allow a successful child whose parent success receipt was interrupted
only when the source journal attests that exact step admission. Reject uncertain,
failed, recovered or unexpectedly completed children, changed snapshots and no
remaining work. No child action or model call occurs during preparation.

The new immutable plan binds source plan/journal/cancellation snapshots, verified
prefix bindings/results, original goal/project and the exact untouched suffix
(one to three tasks). Execution needs the new inspected hash. Recheck the source
snapshots and prefix freshness while holding source and all-child leases before
any suffix action; keep leases through execution. Existing fail-stop, cancellation
and child verification apply. Completed replay checks prefix/suffix integrity
without network or new actions; explicit verify refreshes both. Reject nested
continuations in this slice. Earlier schemas retain their exact contracts.

Acceptance covers cancelled and interrupted prefixes, unflushed parent receipts,
single remaining task, changed sources/artifacts/records, journal/hash tampering,
concurrency, uncertain ownership, prefix freshness, legacy/model variants,
cancellation of the new plan and no-action/network replay. Expand installed CLI
validation; run full regressions, eight standalone suites, fresh installation,
budgets, isolated release preparation and ten CI jobs. Attempt OpenCode review
and record any quota blocker before verified Git fallback. No daemon activation,
canonical writes, source mutation or recovery-history rewrite.

## Use

Inspect a stopped source sequence with `show`; retain both its `plan_hash` and
`journal_hash`. Sources may be v1–v4 with CANCELLED state, or RECOVERY_REQUIRED
specifically recorded after interruption. A source still showing STARTED,
STEP_STARTED or STEP_SUCCEEDED must first go through its existing `run` handling
to record RECOVERY_REQUIRED without automatically executing another child.

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-SOURCE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-continuation task-SOURCE --expected-plan SOURCE_PLAN_HASH \
  --expected-journal SOURCE_JOURNAL_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-CONTINUATION
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  run task-CONTINUATION --expected-plan NEW_INSPECTED_PLAN_HASH
```

Global `--db-path` and `--vault-root` select isolated state. Preparation makes no
child action or model request. It independently refreshes successful prefix
verification; a service prefix therefore makes one anonymous GET per member.
All source, control and child leases stay held during those checks and persistence.
The original goal and order are preserved. Successful prefix members are skipped,
and every suffix member must remain PREPARED without any output file. Uncertain,
failed, rolled-back or unexpectedly completed members prevent preparation. No
remaining work means no continuation plan is created.

A child that finished before its parent's success receipt was flushed may join
the prefix only if the source journal attests its exact step admission and its
current independent verification succeeds. An unowned or interrupted child is
never retried. Inspect/recover that child using existing controls, then prepare
new work; this slice does not replace or rewrite child plans after recovery.

The new `freya.sequence-task.v5` plan binds the source ID/plan/journal/cancellation
snapshots, completed child bindings and verification hashes, and exact suffix.
Its fixed profile permits one to three suffix tasks, at most two prefix checks,
and cooperative cancellation. Cancel requests on the original sequence remain
intact. The new inspected plan explicitly authorizes new work despite the old
cancellation; cancelling the new plan uses its own ID/hash and control record.
Default sequence v1–v4 schemas, journals and execution behavior remain supported.

Before a new run, source snapshots and prefix freshness are checked again under
held source/control/all-child leases. Any change fails before suffix actions.
Other continuations sharing the source cannot execute concurrently; after one
completes, another preview cannot run those now-completed suffix tasks. Busy
leases fail nonblockingly. Child freshness checks around each suffix action and
existing failure, ownership/recovery and cancellation policies remain in force.
The source records are not rewritten to claim that the original run resumed.

Completed replay checks prefix and suffix artifact integrity without source
refresh, networking or actions. It can expose changed child artifacts as recovery
using existing child contracts. Explicit `verify` rechecks source snapshots and
all prefix/suffix results with fresh sources/service reads; it does not rewrite
parent history. A late source-record change may invalidate fresh verification
without changing historical success. Completed replay does not require source
records to be available, but still requires every bound child artifact and journal.

This default v5 contract permits one inspected continuation hop. Continuing from
v5 requires the opt-in [bounded v6 workflow](repeated-continuation.md). Automatic
restart, child retries/replacements and durable preferences remain separate work.
No model ordering, arguments, branches or loops are generated during continuation.

## Validation — 3 December 2026

1226 pytest tests pass, including 41 new continuation cases. They cover cancelled
and interrupted sources, all legacy/operator/model variants, unflushed receipts,
zero/two-member prefixes, one remaining task, exact source hashes and receipts,
stale output/source snapshots, missing cancellation, busy leases, uncertain or
recovered children, new-plan cancellation, prefix service freshness and completed
replay without networking. Eight standalone suites, fresh constrained installation
and dependency checks, installed CLI flows, budgets and isolated release preparation
pass.

An installed cross-process trial cancelled after its first JSON check, then used
fresh CLI processes to prepare and run the two-task suffix, verify all three
results and replay. Source sequence/prefix journals, source files and database
fingerprints remained unchanged, with zero model, external network, canonical or
production operations. See the [active trial](/Users/yoboxo/freya_backups/sequence_continuation_20261203/active_validation.json)
and [validation record](/Users/yoboxo/freya_backups/sequence_continuation_20261203/validation.json).
OpenCode review was blocked by quota HTTP 429; local diff review and verified Git
fallback apply. Production remains PLAN_ONLY without deployment or activation.
