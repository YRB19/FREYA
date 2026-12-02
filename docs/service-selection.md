# Service checks in scoped goal selection

[Bounded task sequences](task-sequences.md) can now compose two or three inspected
prepared tasks in an explicit operator order, preserving their existing contracts.

Implementation plan recorded before code, 2 December 2026.

Extend `prepare-goal` with one capability, `github-check`, using the existing
public GitHub Actions check. The operator must explicitly allow it and supply
the complete owner/repository, run ID, attempt and expected commit. Validate and
normalize that exact scope before credentials or model selection. Invalid,
partial and unused service arguments fail closed. Preparation never contacts
GitHub and never loads GitHub credentials. Eligibility means locally valid
scope and a known project, not remote existence, completion or success.

Preserve receipt `freya.task-selection.v1` and its original brief/JSON scope.
Service-enabled selections use `freya.task-selection.v2`, with exactly one new
request field for normalized GitHub scope and up to three allowlisted candidates.
Bind the local project/catalog, exact service scope and fixed service profile
in its candidate snapshot. Recollect after selection and recheck in the chosen
backend before persistence. The model still receives only goal/project and fixed
capability descriptions/counts; no scope, source text, remote metadata, paths,
queries or API arguments. It returns only a capability ID or `clarify` and a
bounded unverified explanation. Existing one-completion budgeting applies.

Use new selected plan versions rather than broadening old schemas: brief/JSON
version 3 carries receipt v2; GitHub version 2 carries receipt v2. Existing brief/
JSON v1/v2, selection v1 and standalone GitHub v1 retain their exact contracts.
The plan hash covers the full receipt and original goal. Selected briefs remain
offline drafts. Run/verify/replay/recovery call no model; GitHub networking stays
behind the inspected expected plan hash and existing fixed service limits.
No action loop, service writes, automatic provider fallback or daemon activation.

Acceptance covers all three choices and their version bindings, single-capability
offline selection, pending choice/clarification, strict scope before credentials,
no GitHub access before run, minimized synthetic real-provider requests, stale
catalog/profile/backend snapshots, rehashed receipt tampering, budget failures,
interrupted selected-service recovery, completed replay and all legacy schemas.
Expand installed CLI validation, then run full regressions, eight standalone
suites, processing budgets, isolated release preparation and the ten-job CI
matrix. Exercise a selected anonymous public check in isolated state; record
whether live model selection was tested. Use OpenCode for review/commit/push
when available. Preserve production PLAN_ONLY, canonical notes and recovery
history throughout.

## Operator workflow

Use the existing [task workspace and provider configuration](task-selection.md).
Supply all four service scope fields whenever `github-check` is allowed; partial,
invalid, unused or secret-shaped scope fails before model configuration or task
persistence. Repository and SHA are normalized. Eligibility means valid local
scope and a known project; it does not establish that a remote run exists or passed.

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-goal FREYA 'Check the specified completed CI attempt.' \
  --allow github-check --allow json-check \
  --file Projects/FREYA/config.json \
  --repository YRB19/FREYA --run-id 46815444093 --attempt 1 \
  --head-sha 00d7f56115ee14f5d09d252243fe7e31ec983220 \
  --select github-check
```

This pins a historical passing run. Supply the intended run and commit for a new
check. Explicit `--select` and a single eligible capability are offline, even if
`--ask` is supplied. Multiple eligible capabilities without a choice return
SELECTION_REQUIRED without a task. Replace `--select` with `--ask --config` and an
existing local OpenAI configuration path to opt into one bounded selection. The
model receives project, goal and fixed capability descriptions/counts, not the
structured service scope, source text, paths, queries or remote metadata. Text
written into the operator's goal is still sent as part of that goal.

Inspect the saved plan with `show`, then use `run --expected-plan` with its exact
hash. Existing [service verification and recovery](service-checks.md) applies.
Preparation never constructs the service client or contacts GitHub; run and
standalone verification make only the fixed anonymous reads. Completed replay
performs no network requests. No model runs during execution, verification or recovery.

## Compatibility

| Plan | Standalone | Original selection receipt v1 | Service-enabled selection receipt v2 |
| --- | --- | --- | --- |
| Brief | v1 | v2 | v3 |
| JSON check | v1 | v2 | v3 |
| GitHub check | v1 | Unsupported | v2 |

Receipt v1 keeps its exact original fields and two-capability allowlist. Receipt
v2 adds exactly `github` to the request, requires `github-check` in the allowlist,
and binds its complete normalized scope, catalog and fixed profile. All candidate
snapshots are recollected after selection and the chosen backend rechecks before
persistence. Plan loaders enforce the matching receipt version and request binding.

## Validation — 2 December 2026

1042 pytest tests pass, including 50 new service-selection cases. Eight standalone
suites, processing budgets, fresh constrained installation and `pip check`, installed
CLI flows outside the checkout, and isolated release preparation pass. Coverage
includes all three choices, one real OpenAI client with synthetic HTTP, minimized
prompts, stale inputs, scope/receipt/version tampering, interruption and replay.

An installed-package anonymous public-run trial prepared without GitHub calls,
ran in 0.658 seconds with two reads, independently verified with a third, and
replayed without another request. Source and database hashes stayed unchanged;
there were no model calls, service writes or production operations. See the
[external validation record](/Users/yoboxo/freya_backups/service_selection_20261202/validation.json)
and [live trial](/Users/yoboxo/freya_backups/service_selection_20261202/live_validation.json).
Live OpenAI selection was not exercised: neither OPENAI_API_KEY nor
OPENAI_API_KEY_FILE was configured. No deployment or daemon activation occurred.

This completes one selected task at a time. Bounded multi-action planning,
cancellation/resume, service writes and broader project evaluation remain open.
