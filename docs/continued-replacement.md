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

## Operator flow

Inspect the failed v9 task with `show`. The parent must record exactly one
admitted failed local child; safe cancellation without failure belongs to the
[continuation flow](replacement-continuation.md). Resolve uncertain child state
through separate explicit recovery first. A confirmed FAILED diagnostic or
ROLLED_BACK child is eligible; a historically successful child is never replaced.
The original v7/v8 anchor must have used exactly one replacement.

Prepare a new brief or JSON-check candidate for that same original request and
scope. An explicit input fix may refresh JSON bytes while preserving the ordered
paths and repository identities. Supply the inspected failed parent hashes and
new candidate binding:

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-replacement FAILED_V9_TASK_ID \
  --expected-plan SOURCE_PLAN_HASH --expected-journal SOURCE_JOURNAL_HASH \
  --replacement NEW_CHILD_ID NEW_CHILD_PLAN_HASH --continued
```

Inspect the resulting v10 plan and supply its hash to `run`. The complete verified
prefix is preserved; only the new candidate and exact untouched suffix can run.
`--continued` and `--repeatable` are mutually exclusive. Neither the default v7
policy nor v8 can accept a v9 root. The total allowance remains two replacements,
including the original one. A chain that used both before continuation is refused.
No v10 root can create another replacement. Safe stops may use the separate
[post-replacement continuation](post-replacement-continuation.md) policy within
the original shared four-source allowance.

The receipt retains `replacement_sources` (one original failure record),
`continuation_sources` (the anchor and up to three safely stopped v9 sources),
`source`/`failed` (the latest failed v9 and its admitted child), and the full
verified `prefix`. The latest failure is additional evidence, not a new allowance
or a fifth safe continuation. Every source plan/journal/cancellation hash, owned
old report, admission edge and historical claim is rechecked before fresh work.
All unique historical/current children and ancestor/control leases stay held
through publication and child actions. The candidate must be new, PREPARED,
output-free and locally fresh; successful or changed suffix work is refused.

One immutable `replacement.json` on the failed v9 publishes the successor after
its plan and PREPARED journal are durable. `show` exposes `replacement_successor`.
Repeating the same preparation returns its current state; a non-PREPARED state
exits with code 2. A different candidate is refused. Before-claim crashes may
leave an inert orphan; after-claim crashes return the same durable successor.
No automatic cleanup, recovery, repair or retry runs.

Cancellation and failure stop later admissions. Read-only `reconcile` reports
REPLACEMENT_REVIEW_REQUIRED for failed/unsafe v10 work. Safe stops now expose
the separate explicit post-replacement policy through its own local eligibility
field. Legacy policies grant no continuation authority. Completed replay checks
local prefix/result integrity without ancestors or network. Explicit `verify` requires the complete pinned history and
fresh evidence, including bounded service-prefix GETs when present. Preparation
performs no child action, model call or canonical write. Cooperative exclusive
ownership of the private task workspace remains required.

## Validation — 4 December 2026

1752 pytest tests pass, including 96 new continued-replacement regressions. The
343-test v5–v9 compatibility subset also passes. Coverage includes one/two-hop
bounds, v7/v8 anchors, four safe continuation snapshots, same/later-slot failure,
all original schemas, selected intent, prefix growth, FAILED and confirmed local
recovery, uncertain delivery with exact failed evidence, historical-success
refusal, changed snapshots/claims/scope, every lease, both publication crash
windows, byte bounds, cancellation, fail-stop and idempotent current-state claims.
A service-prefix fixture confirms one fresh GET per verification and none during
completed ancestor-independent replay. Legacy policy switches cannot reset v10.

Eight standalone suites, constrained fresh installation/dependency checks, four
installed CLI flows, measured budgets and isolated release preparation all pass.
The installed task trial explicitly cancels a one-hop v8, fails its v9 successor,
fixes a fixture input and completes an inspected v10 through fresh processes.
It proves cross-process ancestor lease refusal, same successor/current-state
preparation, explicit verification, replay and unchanged historical
plans/journals/reports/claims plus source/database fingerprints.

OpenCode review returned provider.quota HTTP 429. Local diff review and directly
verified Git push are the fallback. Evidence: [validation record](/Users/yoboxo/freya_backups/continued_replacement_20261204/validation.json)
and [installed task trial](/Users/yoboxo/freya_backups/continued_replacement_20261204/installed-task.json).
No production activation, canonical write or production recovery-history change
occurred. Safe continuation after v10 and automatic restart execution remain open.


## Follow-up — 5 December 2026

[Safe continuation after v10](post-replacement-continuation.md) now has its own
explicit v11 policy, sharing the earlier four-safe-source allowance. Both
replacements remain consumed. Reconcile exposes post_replacement_continuation
separately; no automatic resume or replacement is authorized.
