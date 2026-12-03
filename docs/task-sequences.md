# Bounded project task sequences

[Inspected continuation](sequence-continuation.md) can now prepare an untouched
suffix from a stopped v1–v4 sequence under a new plan hash.

[Opt-in cooperative cancellation](sequence-cancellation.md) now adds new sequence
versions; earlier plans retain their original contracts.

[Optional model ordering](sequence-ordering.md) now proposes a permutation of the
explicit prepared children using a new parent schema; default ordering remains offline.

Implementation plan recorded before code, 2 December 2026.

Compose two or three existing, individually prepared brief, JSON-check or public
GitHub-check tasks into an operator-ordered sequence. Require explicit child IDs
and exact inspected plan hashes, unique members and one project/workspace/vault.
Reject nested sequences, unknown schemas, malformed scope, completed children and
hash mismatches before persisting the parent. Keep all existing plan and receipt
contracts unchanged. The parent has a new strict schema and hash, bounded goal,
fixed limits and a linear list of child bindings; it cannot invent arguments,
pass outputs between tasks, call a model or select arbitrary tools.

Preparation and inspection perform no action, subprocess or remote request. An
explicit run requires the inspected parent hash. Take the parent lease and all
child leases nonblockingly before starting; load every child with its pinned hash
and require PREPARED. Hold these leases through the ordered run. Each child keeps
its existing source/profile freshness checks, action budgets, independent result
verification and ownership journal. Stop on the first failed or uncertain child;
retain earlier verified outputs and leave later tasks untouched. This is not an
atomic transaction, and successful earlier outputs are not automatically undone.

Durably record parent start, each step start/success and terminal result. Validate
journal details against ordered child bindings, not only generic state changes.
Interrupted parents never resume automatically, including a crash after child
success but before the parent step receipt. Inspect and recover affected children
through their existing explicit recovery contracts; prepare new work to continue.
Parent recovery cannot remove child outputs. Cancellation/resume remains a later
milestone. Completed successful replay checks child artifact integrity without
another action, model, subprocess or service request. Explicit verification checks
all child results and current sources/service state without rewriting history.

Acceptance covers mixed ordered tasks, success/failure/uncertainty at each step,
all selected and legacy child schemas, duplicate/nested/cross-project members,
rehashed plan and journal tampering, expected-hash gating, all-child preflight,
concurrent direct and sequence runs, interrupted step receipts, changed outputs,
replay without networking, verification and owned child recovery. Extend installed
CLI validation, run full regressions, eight standalone suites, fresh constrained
installation, processing budgets, isolated release preparation and ten CI jobs.
Use OpenCode review/commit/push when available; record quota blockers and verify
normal Git fallback directly. Preserve the production PLAN_ONLY daemon, canonical
notes and recovery history. No deployment or activation belongs to this batch.

## Operator workflow

Prepare each child through the existing [brief](verified-tasks.md),
[JSON check](terminal-checks.md), [service check](service-checks.md) or
[scoped goal selector](service-selection.md). Inspect each complete child preview,
then compose its returned ID and full hash in the intended order:

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-sequence UsageOS 'Check the selected configuration, then quote the database decision.' \
  --step task-REPLACE_JSON REPLACE_WITH_JSON_PLAN_HASH \
  --step task-REPLACE_BRIEF REPLACE_WITH_BRIEF_PLAN_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-REPLACE_SEQUENCE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  run task-REPLACE_SEQUENCE --expected-plan REPLACE_WITH_SEQUENCE_PLAN_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks verify task-REPLACE_SEQUENCE
```

Global `--db-path` and `--vault-root` select isolated state when needed. All children
must be distinct PREPARED tasks in this workspace, with exactly one canonical
project and vault. A child may be referenced in multiple prepared sequences;
after one runs, the others cannot start with those completed children. A busy,
missing, malformed or hash-mismatched child prevents the sequence from starting.
Children are loaded and leased before the parent STARTED event or any action.

The parent schema is `freya.sequence-task.v1`. Its hash binds the operator's goal,
vault/project, ordered child IDs, schemas and exact hashes, plus the fixed profile.
It references child previews rather than duplicating their source content. All
existing child schemas and selection receipts remain supported without widening
their contracts. The composite goal records operator intent; the controller does
not establish that these tasks satisfy that goal or that project facts are true.

This slice uses an explicit operator order and calls no model. Argument generation, branches, output passing, loops, automatic retries,
service writes and cancellation/resume are not implemented. Nesting is rejected.
Each step's predecessor must record success before that step starts; this is an
implicit linear dependency, with at most three child runs. Fixed ceilings allow
at most three new artifacts (192,000 bytes total), three parser subprocesses or
six anonymous service reads in a new sequence run. Actual use depends on the
chosen children. Their existing resource/time limits still apply individually;
there is no additional hard deadline for filesystem operations or the whole
sequence. Preparation and inspection perform no action or network access.

## Results, interruption and verification

Parent states are PREPARED, STARTED, STEP_STARTED, STEP_SUCCEEDED, SUCCEEDED,
FAILED and RECOVERY_REQUIRED. Durable step receipts bind the exact index, child ID
and child plan hash. The CLI reports completed steps and the last receipt. Each
child also retains its complete journal, artifact and verification receipt.

A failed child stops the sequence and records FAILED; an uncertain child or
exception records RECOVERY_REQUIRED. Earlier verified outputs remain, and later
children stay PREPARED. Freshness is checked by each child immediately around its
own action, not as an atomic snapshot of all sources. A later freshness failure
can therefore leave earlier successful output. There is no automatic rollback
of that output. The parent/child leases coordinate FREYA processes; retain
exclusive control of the private workspace against unrelated same-user writers.

An interrupted parent never starts another child on a later `run`, even if a
child completed before its parent receipt could be flushed. It records
RECOVERY_REQUIRED. Inspect parent and child journals, and use the existing child
`recover --expected-plan` workflow only where that child permits recovery. Parent
`recover` returns an explicit instruction to inspect/recover children individually
and changes nothing. Successful child output cannot be undone by parent recovery.
Prepare a new task or sequence to continue; this slice does not resume work.

Successful parent replay requires every pinned child to remain SUCCEEDED and
passes through its existing artifact integrity check. It performs no source
refresh, subprocess, model request or service request, and reports
NOT_RECHECKED freshness. Changed/missing children or artifacts require inspection.
A busy child returns TASK_BUSY without reclassifying historical success. Failed
parent replay only returns historical failure, without rechecking child artifacts.

Explicit parent `verify` requires successful parent and children. It checks all
pinned child results with their existing independent verifier under held leases;
service children make one fresh anonymous read each. Source/service state can
change between individual verifications. A failed read-only verification leaves
parent history unchanged. No parent or child artifact grants canonical approval,
implementation authority or proof of deployment health.

## Validation — 2 December 2026

1119 pytest cases pass, including 77 new sequence cases. Coverage includes all
mixed task orders, all eight legacy/selected child schemas, failure/uncertainty
at every step, parent and child interruptions, exact step receipts, rehashed scope
and profile tampering, concurrent direct/conflicting sequence runs, pinned result
verification and network-free replay. Fresh constrained installation, `pip check`,
installed CLI success/failure flows, eight standalone suites, processing budgets
and isolated release preparation without activation pass.

The installed service smoke flow uses synthetic HTTP for both successful sequence
verification/replay and stopping after the first failed service check. The live
anonymous trial validated its local JSON task, then received GitHub HTTP 403.
It recorded FAILED without retrying the service step and retained the first
verified report. A full successful live sequence was not demonstrated. Initial
run fingerprints were not saved before that trial's success assertion failed;
subsequent historical replay preserved measured source/database fingerprints.
See the [external validation record](/Users/yoboxo/freya_backups/task_sequences_20261202/validation.json)
and [live result](/Users/yoboxo/freya_backups/task_sequences_20261202/live_validation.json).

OpenCode review attempts returned `provider.quota` (HTTP 429). Local diff review
and directly verified Git push are the fallback. Production remains PLAN_ONLY;
no deployment, daemon activation, canonical write or recovery-history change
belongs to this batch. Milestone-3 cancellation/resume remains ahead.


For original stopped sequences with an admitted failed or confirmed recovered
local brief/JSON child, [inspected child replacement](child-replacement.md) can
prepare one fresh child while retaining the verified prefix, untouched suffix
and historical failure evidence. This uses a new v7 plan and one durable successor
claim; legacy plans are not rewritten. Service replacement and continuation of
v7 parents remain outside this initial policy.

Opt-in [repeated local replacement](repeated-replacement.md) extends this with a
flat v8 lineage capped at two replacements total, including prior v7 work.
Completed prefixes accumulate across exact admitted failure boundaries; every
ancestor claim and failed report remains pinned. Cancellation-only replacement
chains still require manual review rather than automatic continuation.

For safely stopped replacement chains, explicit
[replacement-aware continuation](replacement-continuation.md) verifies completed
work and prepares only the exact untouched suffix under a new v9 hash. One durable
continuation successor per source and a four-source cap preserve failed-attempt
history without retrying uncertain work or resetting replacement limits.
