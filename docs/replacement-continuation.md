# Inspected continuation for replacement chains

Implementation plan recorded before code, 4 December 2026.

Add explicit `prepare-continuation --replacement-aware` and a sequence v9 schema.
Allow a safely stopped v7/v8 replacement anchor and up to three stopped v9
successors (four continuation source snapshots total). Refuse FAILED, uncertain
child actions, unsupported source schemas and work with no untouched suffix.
Cancellation requires a matching durable request. Safe interruption requires the
recorded INTERRUPTED_NO_AUTOMATIC_RESUME state; an admitted child may be skipped
only when freshly verified SUCCEEDED. Never retry failed/recovered/uncertain work.

Keep original v5/v6 continuation and v7/v8 replacement contracts. Refuse v9 as a
legacy continuation or replacement root. The new policy does not reset or extend
the two-hop replacement limit or permit replacement after v9 continuation.
Reject conflicting CLI policies before preparation. Preserve the root project,
goal, selected child intent and every exact suffix binding.

Bind a flat list of stopped continuation source plan/journal/cancellation
snapshots and the complete verified prefix. Revalidate the anchor's entire
existing replacement lineage through its existing guarded capture: all failed
source snapshots, old diagnostics, replacement edges and immutable claims stay
pinned. Hold anchor/continuation sources, ancestor/control leases and every
historical/current child lease through publication and execution. Acquire shared
children once. Reuse the anchor prefix checks, verifying each additional completed
child once. Compare every earlier prefix receipt and exact admission boundary.

Add a create-only continuation.json successor claim, visible in inspection, after
the new plan/PREPARED journal are durable. The same preparation returns the same
successor and current state; no competing sibling is created. Refuse conflicting
replacement successor claims. Orphans before publication cannot run; interruption
after publication returns the same durable successor. All byte limits are checked
before creating the new task. No automatic repair/cleanup/recovery occurs.

Fresh execution checks the complete source/claim/failed-evidence lineage, verified
prefix and PREPARED output-free suffix before admitting work. New v9 cancellation
and fail-stop use existing sequence rules. Completed replay verifies local prefix
and result integrity without ancestors/network; explicit verify needs full
lineage and fresh evidence. Reconcile stays read-only and reports replacement
continuation eligibility separately from unchecked freshness.

Cover v7/v8 anchors and v9 repeated stops, prefix growth and unflushed admitted
success, exact goals/receipts/admission/suffix, uncertain work refusal, source and
failed history changes, all leases, successor idempotency/crash windows, limits,
cancellation, no-network replay and legacy compatibility. Extend fresh installed
CLI trials through cancelled replacement, explicit continuation, second stop and
successful suffix completion, retaining ancestor diagnostics and database/source
fingerprints. Run full tests, eight standalone suites, fresh constrained install,
four installed flows, budgets, isolated release preparation and ten CI jobs.
Attempt scoped OpenCode review; record provider quota before local review and
verified Git fallback. No production activation/canonical/recovery-history writes.
