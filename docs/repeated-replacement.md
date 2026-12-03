# Bounded repeated local child replacement

Implementation plan recorded before code, 3 December 2026.

Add opt-in `prepare-replacement --repeatable` with a new sequence v8 schema.
Allow at most two replacement hops total, starting at an original v1–v4 source,
or continuing an already stopped v7/v8 replacement. Count the v7 hop against the
same limit. Continue to refuse v5/v6 sources, cancellation-only stops, service
replacement and any failed child that ever succeeded. Existing v7 preparation
and execution retain their one-hop contract. Never replace an existing claim to
switch policies; report a policy mismatch when its target schema differs.

Use a flat receipt containing one or two ordered source snapshots and their
failed-child journal/state/output hashes, plus the complete verified prefix.
Reconstruct each exact replacement edge from the prior admitted failure boundary:
new first child plus identical untouched suffix; carry all prior completed work
forward. Preserve root project/goal and each replaced child's original local
request, selection intent and repository/catalog bindings while allowing fresh
JSON input bytes. Verify every prior successor claim and exact source receipt.
No source parent or historical failed report is rewritten.

Acquire all ancestor/control leases and every unique historical/current child
lease once, plus the new candidate. Reject inconsistent duplicate bindings,
parent/child cycles and recycled historical candidates. Verify the final complete
prefix once; compare its stable verification hashes to all prior prefix receipts.
Hold every lease through durable new plan/journal publication, latest-source
claim creation and fresh execution. The new candidate and suffix must be
PREPARED and output-free; require candidate local freshness. Repeated preparation
returns only the same claimed successor, including after its execution.

Use the existing immutable replacement.json claim format, one successor per
source. Both publication crash windows retain their existing inert-orphan or
same-successor behavior. Fresh execution/verification requires all source
snapshots, failed evidence and claims unchanged. Completed replay remains local
and independent of ancestor availability. Cancellation and fail-stop apply only
to new admissions; read-only reconciliation identifies stopped v8 work as needing
replacement review. Neither continuation implementation accepts v8 as a root.

Test both v7→v8 and v8→v8 chains, same-slot and later-slot failures, prefix growth,
selected intent, brief/JSON confirmed recovery, depth/refused sources, forged flat
links/scope, failed evidence/claim/source changes, all leases, crash publication,
no-action replay, cancellation, budgets and legacy compatibility. Extend the
installed fresh-process task trial through two explicit failures/replacements,
retaining historical reports and database/source fingerprints. Run full tests,
eight standalone suites, fresh install/dependency checks, four installed flows,
performance budgets, isolated release preparation and ten CI jobs. Attempt scoped
OpenCode review and record quota blockers before local review/verified Git fallback.
No production activation, canonical write or production recovery-history change.
