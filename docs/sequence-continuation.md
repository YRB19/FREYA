# Inspected sequence continuation

Implementation plan recorded before code, 3 December 2026.

Prepare a new cancellable sequence v5 from a cancelled or safely interrupted
v1–v4 sequence, requiring its inspected plan and journal hashes. Preserve the
original records and cancellation request. Under source/control/all-child leases,
verify the successful prefix independently and require every remaining child to
be PREPARED. Allow a successful child whose parent success receipt was interrupted
only when the source journal attests that exact step admission. Reject uncertain,
failed, recovered or unexpectedly completed children, changed snapshots and no
remaining work. No child action or model call occurs during preparation.

The new immutable plan binds source plan/journal/cancellation snapshots, verified
prefix bindings/results, original goal/project and the exact untouched suffix
(one to three tasks). Execution needs the new inspected hash. Recheck the source
snapshots and prefix freshness while holding source and all-child leases before
any suffix action; keep leases through execution. Existing fail-stop, cancellation
and child verification apply. Completed replay checks prefix/suffix integrity
without network or new actions; explicit verify refreshes both. Reject nested
continuations in this slice. Earlier schemas retain their exact contracts.

Acceptance covers cancelled and interrupted prefixes, unflushed parent receipts,
single remaining task, changed sources/artifacts/records, journal/hash tampering,
concurrency, uncertain ownership, prefix freshness, legacy/model variants,
cancellation of the new plan and no-action/network replay. Expand installed CLI
validation; run full regressions, eight standalone suites, fresh installation,
budgets, isolated release preparation and ten CI jobs. Attempt OpenCode review
and record any quota blocker before verified Git fallback. No daemon activation,
canonical writes, source mutation or recovery-history rewrite.
