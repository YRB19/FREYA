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
