# Bounded replacement after continuation failure

Implementation plan recorded before code, 4 December 2026.

Add explicit `prepare-replacement --continued` and a new sequence v10 schema for
an admitted failed local child in a v9 replacement-aware continuation. Preserve
the original two-replacement total: the v7/v8 anchor must have used exactly one
replacement, and this operation consumes the remaining one. Refuse exhausted
anchors, v10 roots, unrelated schemas and conflicting policy flags. This first
v10 does not add continuation after v10 or reset any continuation/replacement cap.

Reuse the v9 guarded lineage with a private failure-inspection mode. Only the
latest v9 source may be FAILED or eligible RECOVERY_REQUIRED with one exact
admitted failed child. Prior continuation sources retain their safely stopped
contract. Reconstruct every exact suffix/prefix/admission link, existing failed
replacement snapshot and successor claim. Hold all unique historical/current
child and source/control leases once, reusing prior prefix checks. No child action,
recovery or journal rewrite occurs in capture. Default v9 behavior is unchanged.

The replacement child must be FAILED with owned/absent output or confirmed
ROLLED_BACK, never historically SUCCEEDED. Preserve root goal/project, local
capability, selection intent and request/repository/catalog scope. Permit fresh
JSON input bytes while retaining paths and repository bindings. The explicit
candidate must be new across every historical parent/child, PREPARED, output-free
and locally fresh. Preserve the complete freshly verified prefix and exact
untouched suffix. Never skip an admitted success as failed work or retry an
uncertain child automatically.

Use a closed v10 receipt with the latest failed v9 source/child snapshots, complete
prefix, original failed replacement records and flat safe continuation snapshots.
A terminal failed v9 snapshot is additional evidence, not a fifth continuation
or another budget. Publish one immutable replacement.json successor on that v9
source after new plan/PREPARED journal durability. Refuse continuation claims on
that failed source. Same-candidate preparation returns only the same successor;
different candidates/policy switches fail. Both publication crash windows retain
inert-orphan or same-successor behavior. Enforce plan limits before task creation.

Fresh run and explicit verify recheck all stopped/failed sources, old diagnostics,
claims, intent and prefix while all leases remain held. Run only the new candidate
and unchanged suffix with existing cancellation/fail-stop. Completed replay stays
local and ancestor-independent. Reject v10 from old continuation/replacement roots
so provenance and caps cannot be lost. Read-only reconciliation reports manual
replacement review for stopped v10 work and never promises unsupported continuation.

Test one/two-hop budgets, v7/v8 anchors, v9 repeated stops, same/later-slot failure,
selected intent, confirmed brief/JSON recovery, exact admission and prefix growth,
changed evidence/claims/scope, all leases, sibling/idempotent claims, both crash
windows, byte limits, cancellation, fresh GET verification/no-network replay and
legacy compatibility. Extend installed fresh CLI trials through a failed v9,
explicit fixture fix and successful v10 with preserved historical reports, claims,
source/database fingerprints. Run full tests, eight standalone suites, fresh
constrained install/four installed flows, budgets, isolated release preparation
and ten CI jobs. Attempt scoped OpenCode review; record quota before local review
and verified Git fallback. No production activation/canonical/recovery-history writes.
