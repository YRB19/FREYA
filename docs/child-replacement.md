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
