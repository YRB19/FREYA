# Repeated continuation and restart inspection

Implementation plan recorded before code, 3 December 2026.

Add opt-in --repeatable continuation v6 with a flat, bounded lineage of at most
four stopped ancestor sequences. Accept v1–v6 sources without changing v5's
one-hop contract. Bind every ancestor plan, journal and cancellation snapshot;
check exact source links, original project/goal/order and suffixes under all
ancestor/control/original-child leases. Validate each prefix boundary against
its parent's durable step admissions. Verify each completed child once; reject
uncertain/recovered/failed children and untouched members with outputs. Persist
a new inspected cancellable plan only when work remains. No action/model call
occurs in preparation. No ancestor history or cancellation record is rewritten.

Before suffix actions, recheck all lineage snapshots, prefix freshness and exact
remaining bindings under held leases. Completed replay verifies local integrity
without network; explicit verification refreshes prefix and suffix. Bound depth
and reject cycles, duplicate ancestors/members, forged/skipped links and changed
snapshots. Existing sequence versions and default v5 behavior remain exact.

Add read-only reconcile TASK_ID: acquire leases and report parent/journal hashes,
child states and conservative next-step classification. Do not call a model,
service, subprocess, action, recovery or event writer. State/source freshness
and lineage approval remain unverified until explicit continuation preparation.
Interrupted parent recording, recovery and new inspected run remain explicit.

Test repeated cancellations/interruption, v5-to-v6 migration, all lineage pins,
attested boundaries, limits, leases, replay, restart inspection and cross-process
installed flows. Run full regressions, eight standalone suites, fresh install,
budgets, isolated release preparation and ten CI jobs. Attempt OpenCode review;
record quota before verified Git fallback. Preserve production PLAN_ONLY,
canonical notes and recovery history. No daemon activation or automatic restart.
