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
