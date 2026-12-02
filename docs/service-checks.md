# Public GitHub Actions checks

Implementation plan recorded before code, 2 December 2026.

Add one explicit service task: inspect a specified public GitHub Actions run
attempt at an operator-supplied owner/repository, run ID, attempt number and
commit SHA. Preparation is offline. An inspected plan hash authorizes only GET
requests to the fixed GitHub API attempt endpoint and creation of `service.json`
in the existing private task workspace. No credentials, model, local Git config,
arbitrary URLs, service writes, log/artifact downloads or automatic retries.

Bind the project/catalog snapshot, exact remote scope, fixed API profile,
resource ceilings and tool contracts in an immutable version-1 plan. Do not add
the service to the existing goal selector in this batch: it retains its original
two-capability receipt contract. The operator's remote scope is explicit for
this task, not a persistent accepted project association.

Read one completed attempt, validate its repository, run/attempt identity and
commit independently of returned URLs, and write only a normalized enum/numeric
report. Read back the owned local bytes, then fetch that same attempt again and
compare the normalized result before recording success. A completed non-success
conclusion keeps a verified diagnostic report and records FAILED. Pending,
malformed, mismatched and unavailable responses fail without an artifact.

Use the existing private workspace, exclusive lease, durable journal, completed
replay and owned-output recovery semantics. No automatic re-fetch/replay after
interruption. Standalone verify checks current remote state; completed replay is
historical and performs no network operation. Report authority is remote service
metadata, not proof that every job passed or that a deployment is healthy.

Acceptance covers strict scope and plan validation before networking, header/
credential isolation, redirects, oversized/invalid responses, HTTP errors,
deadlines, identity/commit/attempt mismatches, remote changes, failure reports,
replay, interruption, artifact ownership, CLI dispatch and source/database
immutability. Run the full suite, eight standalone suites, installed-package
checks, release preparation, processing budgets and all ten CI jobs. Exercise a
real public run in an isolated workspace if reachable; record the actual result.
Use OpenCode for diff review/commit/push when available. Preserve production
PLAN_ONLY, canonical notes and recovery history.

API reference: [Get a workflow run attempt](https://docs.github.com/en/rest/actions/workflow-runs#get-a-workflow-run-attempt).
