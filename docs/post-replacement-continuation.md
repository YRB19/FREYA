# Safe continuation after a continued replacement

Implementation plan recorded before code, 5 December 2026.

Add explicit prepare-continuation --continued-replacement and sequence v11 for a
safely cancelled/interrupted v10 or later v11. Preserve the original project,
goal, full freshly verified prefix and exact untouched suffix. Never retry a
failed/recovered/uncertain child or add replacement authority. Both replacements
remain consumed; all existing policies refuse v11 as a replacement/legacy root.

The existing four-safe-source continuation limit spans the replacement boundary:
v10's prior continuation_sources plus the new v10/v11 sources must total at most
four. The failed v9 remains pinned additional failure evidence, not a safe stop.
The v11 receipt has closed sources, prior_sources and prefix fields; prior_sources
must exactly match the v10 anchor. Refuse exhausted allowance, no remaining work,
missing cancellation, unattested success, changed scope/history/claims or cycles.

Reuse the v9 capture mechanics with explicit schema/anchor/profile/receipt hooks.
Keep default v9 behavior and private v10 failure inspection unchanged. The v11
anchor uses existing v10 guarded capture to verify both failure records and every
old continuation/replacement edge while holding each unique source/control and
historical/current child lease once. Reuse prefix checks; verify only additional
successful children. An unflushed child success requires its exact admission.

Publish one immutable continuation.json successor after new plan/PREPARED journal
durability. Same source returns the same successor/current state; refuse sibling
or conflicting replacement claims. Preserve inert-orphan/same-successor crash
behavior and check plan bytes before workspace creation. Hold every lease through
publication and fresh child actions. New plan cancellation/fail-stop stays fixed.
Completed replay remains local and ancestor-independent; explicit verification
rechecks complete pinned history and fresh evidence. Reconcile remains read-only
and reports local eligibility separately from unchecked lineage/freshness.

Test v7/v8 original anchors, old safe depths, repeated v11 stops, total cap,
original schemas and selection, prefix growth and exact unflushed admissions,
source/report/claim changes, all leases, forged plans, publication crashes,
byte limits, cancellation/fail-stop, idempotency, no-network replay and legacy
compatibility. Extend installed CLI trials from failed v9 through cancelled v10,
repeated v11 stops and successful suffix completion with preserved history/claims
and source/database fingerprints. Run constrained fresh install, full tests,
eight standalone suites, four installed CLI flows, budgets, isolated release
preparation and all ten CI jobs. Attempt scoped OpenCode review, documenting quota
and local review/verified Git fallback if needed. No production activation,
canonical operations, credential access or recovery-history rewrites.

## Operator flow

Inspect the safely stopped v10 or v11 task with `show`. CANCELLED requires its
matching durable cancel request. An interruption must first be recorded as
RECOVERY_REQUIRED / INTERRUPTED_NO_AUTOMATIC_RESUME. FAILED, uncertain child
outcomes and completed-result changes need separate review. Supply the inspected
source hashes and select the new explicit policy:

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-continuation STOPPED_TASK_ID \
  --expected-plan SOURCE_PLAN_HASH --expected-journal SOURCE_JOURNAL_HASH \
  --continued-replacement
```

Inspect the new v11 plan and use its hash with `run`. Preparation verifies the
complete successful prefix and reconstructs both failed attempts, all earlier
continuation/replacement snapshots, original intent and exact suffix bindings.
Historical reports are checked for integrity; fixing source inputs never turns
old diagnostics into current validation. An unflushed child success is skipped
only at its exact admitted boundary and after fresh verification. Each remaining
child retains its own freshness checks before actions. An empty suffix is refused.

The closed receipt has `prior_sources` (v10's earlier safe continuation snapshots),
`sources` (the stopped v10 and later stopped v11s), and the full verified `prefix`.
Together the two source lists must contain at most four unique safe stops. For
example, one prior safe source leaves room for the v10 and two stopped v11s;
three prior sources leave room only for the v10. Four prior sources leave no
continuation allowance. The failed v9 remains additional pinned failure evidence.
Neither this continuation nor any older policy adds another replacement: both
replacements have already been consumed. `--continued-replacement`, `--repeatable`
and `--replacement-aware` are mutually exclusive, with separate source policies.

A single create-only `continuation.json` on the stopped source publishes the new
plan after plan/PREPARED journal durability. `show` exposes `continuation_successor`.
The same preparation returns its current state, with code 2 unless PREPARED;
it never creates a competing sibling. Conflicting or changed claims are refused.
A before-publication crash can leave an inert orphan. An after-publication crash
returns the same successor. No automatic cleanup, recovery or restart action runs.

All unique historical/current child and ancestor/control leases remain held
through publication and fresh execution, including the complete v10 history.
Prefix checks are reused so each service-prefix verification makes one fresh
bounded GET. Cancellation stops later admissions; failure stops the suffix.
Completed replay verifies local prefix/results without ancestors or network.
Explicit `verify` rechecks the complete pinned history and fresh evidence.

Read-only `reconcile` exposes `post_replacement_continuation` as
PREVIEW_AVAILABLE_NOT_VERIFIED, DEPTH_LIMIT_REACHED, NO_UNTOUCHED_WORK or
REVIEW_REQUIRED. It checks durable local admission, cancellation and source count;
lineage, source freshness and artifact integrity remain NOT_CHECKED. A preview
still requires preparation and inspection of the new hash. Cooperative exclusive
ownership of the private workspace remains required. No automatic resume runs.

## Validation — 5 December 2026

1868 pytest tests pass, including 116 new regressions. A 383-case earlier focused
legacy/new compatibility subset also passes. Coverage spans v7/v8 original
anchors, old safe depths, repeated v11 stops and the shared limit, original
schemas/selected intent, brief and JSON failures/confirmed recovery, freshly
verified prefix growth, exact interrupted admissions, no remaining work, unsafe
states, changed reports/journals/sources/claims, all unique leases, forged
receipts, both publication crash windows, byte bounds, cancellation, fail-stop
and local ancestor-independent replay. A mixed-service prefix is verified once
per operation with zero GETs during completed replay.

Constrained fresh installation/dependency checks, eight standalone suites, four
installed CLI flows, performance budgets and isolated release preparation pass.
The fresh-process installed trial cancels v10 after failed v9, stops a first v11
and completes its successor while retaining all old plans/journals/diagnostics,
replacement/continuation claims and source/database fingerprints. Held historical
and control leases are refused across processes, and repeated preparation returns
the same successor's current state.

OpenCode returned provider.quota HTTP 429; local diff review and directly verified
Git push are the fallback. Evidence: [validation record](/Users/yoboxo/freya_backups/post_replacement_continuation_20261205/validation.json)
and [installed task trial](/Users/yoboxo/freya_backups/post_replacement_continuation_20261205/installed-task.json).
No production activation, canonical operation or production recovery-history
rewrite occurred. Automatic restart orchestration remains open.
