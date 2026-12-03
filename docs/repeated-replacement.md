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

## Operator flow

Use the existing [local replacement flow](child-replacement.md) and add
`--repeatable` to request a v8 preview. Supply the stopped source's inspected
plan/journal hashes and one exact prepared local candidate:

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-replacement SOURCE_TASK_ID \
  --expected-plan SOURCE_PLAN_HASH --expected-journal SOURCE_JOURNAL_HASH \
  --replacement CANDIDATE_TASK_ID CANDIDATE_PLAN_HASH --repeatable
```

Inspect the new plan and run it with its own hash. It contains a flat ordered
`sources` receipt with historical failed evidence and the complete verified
prefix. A second explicit request may replace the first candidate if it fails,
or a later local step that fails after that candidate succeeds. The cap is two
replacements for the entire chain, including a prior v7 hop. No automatic retry,
input fix or recovery occurs. Manually prepared unrelated tasks are separate
explicit operations outside this chain.

Without `--repeatable`, preparation continues to produce one-hop v7 plans from
original v1–v4 sources only. A v7 source can move to v8 when it stops at another
eligible local failure. v5/v6 sources, cancellation-only stops, service failures
and historical successes remain ineligible. Uncertain children require confirmed
explicit recovery first. JSON diagnostic reports retain their owned bytes after
operator input fixes; they are historical evidence, not fresh validation results.

One immutable `replacement.json` claim on each source identifies its successor.
Repeated preparation returns only that successor's current state, exiting with
code 2 when it is not PREPARED. A different candidate is refused. Switching a
claimed source between v7/v8 preparation policies does not rewrite its claim;
inspect the existing successor instead. Neither policy offers automatic claim
repair, orphan cleanup or a limit reset.

Fresh execution checks every ancestor plan/journal/cancellation, failed-child
journal/report, previous claim and replacement edge under exclusive leases. It
verifies the full successful prefix once, matches all prior prefix hashes and
holds every unique historical/current child lease through actions and receipts.
Only the new candidate and untouched suffix execute. Prefix growth can leave a
single remaining step. Existing output ownership, cancellation, fail-stop and
explicit child recovery contracts remain in force.

Completed replay uses only local successful prefix/new artifacts and makes no
network request; ancestor parents and failed tasks need not be available.
Explicit `verify` requires the full pinned lineage and fresh prefix/new results.
A changed ancestor can invalidate verification without rewriting success history.
Read-only `reconcile` reports stopped v8 tasks as REPLACEMENT_REVIEW_REQUIRED.
Continuation after cancellation or a safe between-step interruption of a
replacement chain remains future work; neither continuation schema accepts v8.

## Validation — 3 December 2026

1568 pytest tests pass, including 89 new repeated-replacement cases. Coverage
includes every original parent schema and failure position, both v7→v8 and
v8→v8, same-slot/later-slot failures, growing and mixed-capability prefixes,
selected intent, brief/JSON confirmed recovery, prior-success refusal, all
ancestor/control/member leases, forged flat receipts, changed evidence/claims,
policy mismatches, two-hop limits, both publication crash windows, cancellation,
byte budgets and ancestor-independent replay. A service-prefix test confirms one
fresh GET per verification, with zero GETs during completed replay.

Eight standalone suites, fresh constrained installation/dependency checks, all
four installed CLI flows, performance budgets and isolated release preparation
pass. The installed task trial fails an original JSON check and its first v8
replacement, fixes only a separate fixture input explicitly, then prepares/runs/
verifies a second v8 through fresh CLI processes. Idempotent preparation and a
cross-process ancestor lease refusal pass. Original parent/prefix/failed-child
plans, journals and diagnostics, source database and repaired input fingerprints
stay unchanged during replacement. See the
[installed trial](/Users/yoboxo/freya_backups/repeated_replacement_20261203/installed-task.json)
and [validation record](/Users/yoboxo/freya_backups/repeated_replacement_20261203/validation.json).

Scoped OpenCode review returned provider.quota HTTP 429. Local diff review and
verified Git fallback apply. No production activation, canonical operation or
production recovery-history rewrite occurred. Replacement-aware continuation
and automatic restart execution remain open.


[Replacement-chain continuation](replacement-continuation.md) now supports
explicitly continuing safely cancelled/interrupted v7/v8 work through a bounded
v9 lineage. It retains all failed replacement evidence and claims; legacy
continuation and replacement limits remain unchanged.
