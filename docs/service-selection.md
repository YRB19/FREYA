# Service checks in scoped goal selection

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
