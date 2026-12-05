# Claimed continuation for original and legacy chains

Implementation plan recorded before code, 5 December 2026.

Add explicit prepare-continuation --claimed and sequence v12. Allow original
v1–v4, legacy v5/v6 and new v12 safely stopped sources. Keep a flat four-source
limit including every legacy ancestor. Preserve root project/goal, original child
bindings, exact admitted prefix and untouched suffix. Never replace/retry/recover
failed or uncertain work. Old unclaimed plans stay unchanged; do not manufacture
claims for historical legacy edges or scan the workspace for possible forks.

Use a generic immutable continuation.json successor claim after new plan/PREPARED
journal durability. All new v12 edges require exact claims; historical v5/v6 edges
may be unclaimed, but any present claim must match their pinned successor. Fresh
v12 run/verify require its exact successor claim, making before-claim orphans inert.
Same preparation returns one successor/current state; conflicting policy switches,
changed claims and replacement successors refuse. Existing v5/v6 commands retain
their formats, refusing sources/ancestors with new conflicting claims rather than
silently bypassing the claimed policy. Completed replay stays ancestor-independent.

Reuse the v9 capture/publication mechanics with narrow hooks for prior sources,
legacy link shape, base prefix and successor-edge validation. v12 holds all unique
ancestor/control/original child leases once through fresh verification/publication/
actions; each successful service prefix is verified once per operation. Keep v9,
v10 failure inspection and v11 semantics unchanged. Enforce bytes before creation.

Extend prepare-restart to original/v5/v6/v12 sources using exact v12 previews and
its existing publication-only journal, races, cancellation and crash resumption.
Batch size remains three, no child execution, source scans or model calls. New
claim-aware inspection/reconciliation remains read-only and distinguishes local
eligibility/depth/already-published successors from unchecked freshness/lineage.

Test all original schemas, legacy v5/v6 migration and repeated v12 stops, total
bounds, exact admissions/prefix growth, selection/scope, changed historical evidence
and claims, optional old edges vs required new edges, legacy/replacement bypasses,
all leases, sibling/idempotent claims, both publication crash windows, byte limits,
cancellation/fail-stop, fresh GET bounds/local replay and restart publication races.
Extend installed CLI trials through an original/legacy chain, interrupted claimed
publication, fresh-process resumption and separately inspected successor execution.
Run full tests, eight standalone suites, constrained install/dependency checks,
four installed CLI flows, budgets, isolated release and ten CI jobs. Attempt scoped
OpenCode review; record quota plus local review/verified Git fallback if needed.
No production activation, canonical operation, credential access or historical
plan/journal/recovery rewrites.

## Operator flow

Inspect an original v1–v4, legacy v5/v6 or claimed v12 source with `show` and
`reconcile`. The source must be safely cancelled with its matching request, or
recorded RECOVERY_REQUIRED / INTERRUPTED_NO_AUTOMATIC_RESUME. A fresh preview
requires an exactly admitted, freshly verified successful prefix and an untouched
suffix. Failed, uncertain, recovered and unadmitted work cannot be skipped or
retried by this policy.

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-continuation SOURCE_TASK_ID \
  --expected-plan SOURCE_PLAN_HASH --expected-journal SOURCE_JOURNAL_HASH --claimed
```

Inspect the returned v12 plan and run it with its own `--expected-plan` hash.
The flat `continuation.sources` receipt binds every original, legacy and claimed
ancestor: at most four sources total. A legacy v5/v6 chain consumes its existing
history allowance; moving into v12 never starts a new allowance. The root goal,
project and exact child bindings remain fixed. Cancelling a continuation uses its
own task ID/hash; later preparation includes that stopped parent in the same cap.

Only newly published edges receive `freya.continuation-claim.v1` claims in the
source's `continuation.json`. Historical v5/v6 edges may lack claims. They are
still fully checked, and any present claim must match their exact historical
successor. Old plans, journals and cancellation records are unchanged; no ancestor
claim is backfilled. Existing unclaimed legacy siblings are not discovered or
deleted. Once a source or ancestor has a claim, legacy v5/v6 commands refuse to
create or execute a competing branch. A chain cannot switch back from v12 to an
unclaimed policy. Sources with replacement successors require their separate
replacement-aware policy.

Plan and PREPARED journal durability precede claim publication. An interruption
before the claim can leave an inert orphan; run/verify refuse that orphan.
Repeating preparation after claim durability returns the same successor and its
current status, including terminal failure; it never creates a retry. CLI
preparation returns exit 2 when the existing successor is no longer PREPARED,
even if that successor has already succeeded. Inspect its returned status.

All unique source/control and original child leases remain held through capture,
fresh prefix verification, publication and child admissions. Each successful
service prefix member needs one bounded fresh GET per operation. Completed
`run` replay reads local receipts without ancestors or network. Explicit `verify`
rechecks the complete source lineage, claims, prefix and child results; changed
history may therefore block verification while leaving recorded success intact.

`show` exposes the immutable `continuation_successor`. Read-only `reconcile`
adds `claimed_continuation` eligibility, depth exhaustion or already-published
status, with source/artifact freshness and lineage still NOT_CHECKED. It grants
no action authority. Originals, v5/v6 and v12 can also enter
[`prepare-restart`](restart-coordination.md), which publishes exact v12 previews
for up to three explicitly supplied sources. The coordinator runs no children;
each successor still needs separate inspection and its own execution hash.

Alternatively, supply explicitly inspected successor plan/journal hashes to an
[execution queue](execution-queue.md). Its own inspected hash authorizes only that
fixed set of successor runs and independent verification, with no action resume
after an interrupted queue.

## Validation — 5 December 2026

2112 pytest tests pass, including 138 new claimed-continuation cases. The 389-case
legacy/replacement compatibility subset also passes. Coverage includes all four
original schemas, direct and mixed v5/v6 migration, repeated v12 safe stops,
unchanged selected intent, shared source caps, admitted unflushed success,
historical evidence/claim tampering, missing/new/exact historical claims, forged
policy reversal, pre-existing legacy siblings, all source/control/member leases,
both publication crash windows, byte limits, cancellation, fail-stop and same
terminal successor, bounded fresh service GETs and ancestor-independent replay.
Coordinator cases cover original/legacy routing, exact preview races including
external claims, interruption resumption and zero child actions.

Constrained fresh installation/dependency checks, eight standalone suites, all
four installed CLI flows, processing budgets and isolated release preparation
pass. The installed task trial coordinates an original and a v5→v6 chain,
interrupts after claim durability, then resumes through a fresh CLI process. It
adopts the same successor, preserves old histories without backfilled claims,
proves children remain PREPARED and executes them only under separate successor
hashes. Source/database fingerprints remain unchanged, with zero canonical,
model or production operations.

OpenCode returned provider.quota HTTP 429; local diff review and directly verified
Git publication are the fallback. Evidence: [validation record](/Users/yoboxo/freya_backups/claimed_continuation_20261205/validation.json)
and [installed task trial](/Users/yoboxo/freya_backups/claimed_continuation_20261205/installed-task.json).
No production activation or production recovery-history rewrite occurred.
