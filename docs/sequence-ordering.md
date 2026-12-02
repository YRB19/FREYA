# Model-suggested fixed sequence order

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
