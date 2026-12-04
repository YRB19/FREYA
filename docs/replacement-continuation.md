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

## Operator flow

Inspect the safely stopped v7/v8 replacement or v9 continuation. Supply its exact
plan and journal hashes and opt in explicitly:

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-continuation STOPPED_TASK_ID \
  --expected-plan SOURCE_PLAN_HASH --expected-journal SOURCE_JOURNAL_HASH \
  --replacement-aware
```

Inspect the new v9 plan and use its hash with `run`. Preparation retains the
original goal/project, freshly verified complete prefix and exact original
untouched suffix. It rechecks every failed replacement ancestor and its owned
historical diagnostics; source input fixes do not turn old reports into current
validation. A previously admitted child that completed before its parent receipt
was flushed is skipped only after fresh verification. Failed, recovered or
uncertain children need a different reviewed operation, never automatic retry.
When no untouched suffix remains, preparation refuses to manufacture more work.

The flat `continuation.sources` list contains the replacement anchor and up to
three stopped v9 successors. Replacement failures remain in the anchor's pinned
lineage and count toward their existing replacement limits. No v9 plan can be
used to reset those limits through legacy continuation or replacement commands.
`--repeatable` and `--replacement-aware` are mutually exclusive; v5/v6 retain
their existing explicit policy.

Each stopped source has one create-only `continuation.json` claim, visible in
`show` as `continuation_successor`. Repeating preparation returns that successor's
current state without making a sibling. A non-PREPARED state exits with code 2;
inspect it rather than treating it as a new executable preview. Unknown or changed
claims and conflicting replacement successors are refused. A preparation crash
before publication may leave an inert orphan; after publication, repeating the
command returns the same durable successor. No automatic cleanup or repair runs.
The private workspace still requires cooperative exclusive ownership.

All continuation sources, failed ancestors, controls and unique historical/current
children remain leased through publication and fresh execution. Preparation may
perform the bounded fresh GETs required for successful service-prefix verification;
it performs no child action, subprocess, model call or canonical write. New task
cancellation stops subsequent admissions, and failure stops the suffix normally.
Explicit child recovery remains a separate inspected operation.

`reconcile` stays read-only. Its `replacement_continuation` field reports
PREVIEW_AVAILABLE_NOT_VERIFIED, REVIEW_REQUIRED, NO_UNTOUCHED_WORK or
DEPTH_LIMIT_REACHED from durable local state, including cancellation presence and
exact admitted boundary. It does not refresh source hashes, artifacts or lineage.
Stopped v9 plans use REPLACEMENT_CONTINUATION_PREVIEW_AVAILABLE or
CONTINUATION_DEPTH_LIMIT_REACHED as appropriate. Preparation/inspection of the new
hash is still required; this is not restart execution authorization.

Completed replay checks local successful prefix/new artifacts without requiring
source/failed-task availability or network. Explicit `verify` rechecks the full
pinned history and fresh prefix/results, making bounded service reads if needed.
A changed ancestor may invalidate verification without rewriting historical
success. A separate explicit [continued replacement](continued-replacement.md)
policy can use one remaining replacement after an eligible admitted v9 failure.
Automatic restart execution remains unsupported.

## Validation — 4 December 2026

1656 pytest tests pass, including 88 new replacement-continuation cases. Coverage
includes v7 and one/two-hop v8 anchors, repeated v9 stops, all original root
schemas and selected intent, prefix growth to one remaining child, interrupted
success receipts, exact admission, unsafe/failed/recovered work refusal, changed
history/claims, all ancestor/control/member leases, both publication crash windows,
four-source bounds, idempotent current-state preparation, byte limits and local
ancestor-independent replay. A mixed-service test confirms one fresh prefix GET
per verification and zero GETs during completed replay.

Local review tightened read-only eligibility: a missing cancellation request,
unadmitted child success or exhausted continuation depth cannot advertise a
usable preview. Focused regressions pass. OpenCode review returned provider.quota
HTTP 429; local review and directly verified Git push are the fallback.

Eight standalone suites, fresh constrained installation/dependency checks, all
four installed CLI flows, performance budgets and isolated release preparation
pass. The installed task trial cancels the second v8 replacement, prepares a v9,
cancels it and completes a second v9 through fresh CLI processes. A held failed
ancestor is refused across processes, repeated preparation returns the same
successor/current state, and completed replay makes no new action. Old plans,
journals, diagnostic reports, replacement/continuation claims, source database and
repaired input fingerprints stay unchanged. See the
[installed trial](/Users/yoboxo/freya_backups/replacement_continuation_20261204/installed-task.json)
and [validation record](/Users/yoboxo/freya_backups/replacement_continuation_20261204/validation.json).
No production activation, canonical write or production recovery-history change
occurred. Further replacement after v9 failure and automatic restart execution
remain open.
