# Model-suggested fixed sequence order

[Inspected continuation](sequence-continuation.md) can now prepare an untouched
suffix from a stopped v1–v4 sequence under a new plan hash.

[Opt-in cooperative cancellation](sequence-cancellation.md) now adds new sequence
versions; earlier plans retain their original contracts.

Implementation plan recorded before code, 2 December 2026.

Opt-in OpenAI ordering may permute exactly the two or three operator-supplied
prepared child plans, or ask for clarification with an empty order. It cannot
omit/add tasks or change arguments. Validate the full candidate scope and hold
all child leases before credentials/model access, through parent persistence.
Send only project, goal and temporary candidate aliases with fixed descriptions;
exclude IDs, hashes, paths, source content, child goals and remote scope. Use
one existing bounded OpenAI completion and validate its metrics. No fallback.

Save model ordering in a new sequence plan v2 with an exact proposal receipt,
original candidate bindings, response, budget and metrics. Loader validation
binds its permutation, project and goal to the actual ordered children. Keep
operator sequence v1 exact. Clarification creates no parent; model ordering
never executes. Existing inspected-hash run, verification, fail-stop, recovery
and no-network replay contracts remain unchanged. Run/verify/recovery call no
model. Recheck candidates before persistence even while leases are held.

Cover permutations, clarification, malformed/duplicate/extra response fields,
invalid metrics, tampering, legacy compatibility, stale candidate records,
leases, minimized real-client synthetic HTTP, CLI and installed flows. Run full
regressions, eight standalone suites, fresh install, budgets, isolated release
preparation and ten CI jobs. Attempt OpenCode review; record quota blockers and
verify Git fallback. No production activation, canonical writes or recovery
history changes. Live model validation requires existing local credentials.

## Use

Prepare and inspect two or three fixed child tasks as described in
[task sequences](task-sequences.md). Add `--ask --config /absolute/local/openai.json`
to the existing `prepare-sequence PROJECT GOAL --step TASK_ID PLAN_HASH ...`
command to opt into model ordering. Use the existing [provider configuration](project-reasoning.md).
Without `--ask`, ordering stays operator supplied with sequence plan v1.

The model receives temporary `step1`…`step3` aliases, fixed capability descriptions,
project and composite goal. It receives no child IDs, hashes, child goals, source
text, paths, queries or GitHub scope. Anything written into the composite goal
is sent as that goal. Candidates of the same kind are indistinguishable to the
model; it cannot reason about hidden arguments or prove that an order meets the
goal. The model must return exactly every alias once, or an empty order with a
clarification reason. No subset, extra action, branching or output passing is
available. The proposal remains UNVERIFIED_MODEL_ORDER.

Clarification returns NEEDS_CLARIFICATION (CLI exit 2) without a parent plan or
child action. A valid order creates `freya.sequence-task.v2`: its hash includes
the original candidates, exact response, provider budget and measured usage.
Inspect the saved order and the child previews before running with the parent
hash. The v2 loader binds its proposal to the actual ordered children, goal and
project. The execution profile still permits zero model calls: the one planning
completion occurs only during preparation. All existing sequence v1, child and
receipt contracts remain unchanged.

All candidates are leased and validated before model credentials are loaded;
their records are checked again after the request. Holding leases blocks other
FREYA operations on these children during model latency. Invalid scope, stale
hash/state, malformed responses, duplicate keys, invalid metrics or provider
budget failure creates no parent. The normal provider retry limit applies to
one logical completion; there is no automatic provider fallback. Run, verify,
replay and recovery never call the model. Cancellation/resume remains ahead.

## Validation — 2 December 2026

1155 pytest tests pass, including 36 new ordering cases and all 77 existing
sequence cases. Tests use the real OpenAI client with synthetic HTTP, covering
all three-task permutations, minimized prompt/schema, clarification, forged
scope/receipt/usage, credential ordering, candidate changes during the request,
leases, compatibility, execution and replay. Installed CLI ordering exercises
clarification and reversed order, independent verification and no-model replay.
Eight standalone suites, fresh constrained installation, dependency checks,
processing budgets and isolated release preparation pass.

See the [external validation record](/Users/yoboxo/freya_backups/sequence_ordering_20261202/validation.json).
Live model ordering is not validated: OPENAI_API_KEY and OPENAI_API_KEY_FILE are
absent from this process. No production deployment, daemon activation, canonical
write or recovery-history mutation was performed.

OpenCode inspected the diff but hit provider quota (HTTP 429) before returning
a review result. Local review and directly verified Git push are the fallback.
