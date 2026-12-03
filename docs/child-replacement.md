# Inspected local child replacement

Implementation plan recorded before code, 3 December 2026.

Add an opt-in sequence v7 preview from a stopped original v1–v4 sequence, with
one explicitly prepared local brief or JSON replacement at its exact inspected
hash. Require source plan/journal hashes and an exact admitted failure boundary.
Support parent FAILED or RECOVERY_REQUIRED after interruption/uncertain child;
the replaced child must be FAILED with no unknown output or ROLLED_BACK after
confirmed recovery, never previously SUCCEEDED. Failed JSON reports may remain
only with matching recorded ownership/content and historical task binding.
No recovery, source write, action or model call occurs during preparation.

Preserve parent project/goal, freshly verified completed prefix and exact untouched
suffix. Require the same local capability and selection request. Brief request
and registry binding remain exact; JSON project/catalog, ordered paths and
repository bindings remain exact while source file content/identity can refresh.
The new candidate must be PREPARED with no output and current local inputs.
Hold source/control/all original-child/candidate leases through verification,
publication and fresh execution. Pin source cancellation, failed-child journal
and output snapshots, prefix verification hashes, and candidate/suffix bindings.

Create a single immutable replacement.json successor claim on the stopped source
parent after the new plan/journal are durable. Repeated preparation returns the
same successor for the same candidate; different candidates fail. An orphan
created before claim publication cannot execute. Never rewrite old plans,
journals, cancellation, outputs or claims. Execution requires the new inspected
hash and runs only the candidate and untouched suffix, with existing cancellation
and fail-stop. Replay checks prefix/new results locally without source history;
explicit verification refreshes source lineage, prefix and suffix.

This initial v7 supports one replacement hop from v1–v4 only. Reject nested v7,
continuation v5/v6 sources and service replacements rather than bypass their
policies or lose provenance. Reject v7 as a legacy/repeated-continuation root.
Read-only restart inspection must identify stopped v7 plans as requiring explicit
replacement review, without promising an unsupported continuation.

Cover failed-report preservation, recovered ownership, selected intent, scope
changes, exact prefix/admission/suffix, candidate freshness, all leases, immutable
claims, crash windows, cancellation, no-action replay and compatibility. Exercise
an installed fresh-process failure → explicit fixture fix → replacement trial.
Run full tests, eight suites, fresh install, budgets, isolated release preparation
and ten CI jobs. Attempt OpenCode review; record quota before verified Git fallback.
No production activation, canonical writes or production recovery-history changes.

## Operator flow

Inspect a stopped original v1–v4 sequence and its admitted failed child with
`freya.task_cli show`. A JSON failure report may stay in place when its recorded
ownership and content still match. An uncertain child needs the existing explicit
`recover` operation first; recovery must confirm output removal or absence. A
child with any historical SUCCEEDED event cannot be replaced, including after
recovery. Source files are repaired separately by the operator; this command does
not edit them or infer a fix.

Prepare a fresh brief or JSON check with the same original request and inspect
its hash. JSON inputs may have refreshed contents but must retain the exact
ordered paths and repository/catalog bindings. Selected tasks must retain the
same selection request, including allowed capabilities and goal.

Using the usual explicit `--db-path`, `--vault-root` and private `--task-dir`:

```sh
python -m freya.task_cli --db-path "$FREYA_DB" --vault-root "$FREYA_ROOT" \
  --task-dir "$FREYA_TASKS" prepare-replacement SOURCE_TASK_ID \
  --expected-plan SOURCE_PLAN_HASH --expected-journal SOURCE_JOURNAL_HASH \
  --replacement CANDIDATE_TASK_ID CANDIDATE_PLAN_HASH
```

Inspect the returned v7 plan and use its new hash with `run`. The old failed child
and freshly verified successful prefix never run again; only the candidate and
exact untouched suffix are admitted. One remaining step is supported. The new
parent is cancellable between admissions and stops on failure. Service checks may
remain in a verified prefix or untouched suffix, but service replacements are
refused; use their separately documented retry policy outside this operation.

The source parent's `show` response exposes `replacement_successor`. Repeating
preparation with the same candidate returns that successor's current state.
A non-PREPARED result exits with code 2 and grants no new action. A different
candidate is refused. Held source/control/member leases, stale inputs, unknown
outputs and malformed or changed claims fail before new child actions.

Preparation holds all leases through durable plan/journal creation and claim
publication. A crash before publication leaves an inert orphan; repeating the
command may create the one claimed successor. A crash after publication is
resolved by inspection or repeated preparation. Claims are immutable, and there
is no automatic orphan cleanup or history repair. Cooperative exclusive ownership
of the private workspace remains required.

Completed `run` replay checks local prefix/new-result integrity without network
or source-parent availability. `verify` also requires unchanged source plan,
journal, cancellation, failed-child history/report, fresh prefix and new results.
Changed history can invalidate verification without rewriting recorded success.
`reconcile` is read-only; stopped v7 parents report REPLACEMENT_REVIEW_REQUIRED.
This initial one-hop policy does not accept v5/v6/v7 sources or make v7 a valid
legacy continuation root. Further replacement/restart policy remains future work.

## Validation — 3 December 2026

1479 pytest tests pass, including 77 new replacement cases. Coverage includes all
original sequence schemas and failure positions, selected intent, refreshed JSON
snapshots, brief request equality, confirmed recovery, previous-success refusal,
exact admission, owned reports, source/claim/member changes, all leases,
cancellation, fail-stop, byte budgets and both claim-publication crash windows.
A mixed service/local trial verifies its service prefix freshly and proves
completed replay makes zero GETs. Legacy continuation sources are refused.

Local review found that repeated preparation needed to compare the full candidate
binding in an existing claim, including schema/project, rather than only its ID
and hash. Preparation and execution now reject a mismatched claim binding; the
regression passes. OpenCode review was attempted but returned provider.quota
HTTP 429, so local diff review and directly verified Git push are the fallback.

Eight standalone suites, fresh constrained installation/dependency checks, all
four installed CLI flows, performance budgets and isolated release preparation
pass. The installed task trial fails a JSON child, explicitly fixes only a
separate fixture input, and prepares/runs/verifies a replacement through fresh
CLI processes. Repeating preparation returns the same successor. A source held
by another process is refused. The original parent, completed prefix and failed
child plan/journal/report bytes, source database and repaired input fingerprint
stay unchanged during replacement. See the
[installed trial](/Users/yoboxo/freya_backups/child_replacement_20261203/installed-task.json)
and [validation record](/Users/yoboxo/freya_backups/child_replacement_20261203/validation.json).
No production activation, canonical writes or production recovery-history changes
were performed. Multi-hop replacement and automatic restart execution remain open.


An opt-in [bounded repeated replacement](repeated-replacement.md) now adds v8
previews with up to two hops total, including a prior v7 hop. The one-hop v7
contract above remains unchanged. Use `--repeatable` explicitly for the new
policy; existing successor claims are never rewritten to switch policies.


[Replacement-chain continuation](replacement-continuation.md) now supports
explicitly continuing safely cancelled/interrupted v7/v8 work through a bounded
v9 lineage. It retains all failed replacement evidence and claims; legacy
continuation and replacement limits remain unchanged.
