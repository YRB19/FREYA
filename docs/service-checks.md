# Public GitHub Actions checks

The [scoped goal selector](service-selection.md) now includes this fixed service
check using a new selected-plan version. The standalone version-1 contract and
its original implementation plan below remain supported.

An explicit [bounded retry workflow](service-retries.md) is available for eligible
transient failures or confirmed recovery. It prepares a new inspected v3 task,
preserves original scope and source history, and allows one successor per source
with at most two retries. Existing `run` and transport calls never self-retry.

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

## Operator workflow

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-github FREYA --repository YRB19/FREYA --run-id 46808116876 \
  --attempt 1 --head-sha 304d8ccc2a0b4afad563f8f158e99126c5aab1eb
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-REPLACE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  run task-REPLACE --expected-plan REPLACE_WITH_INSPECTED_PLAN_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks verify task-REPLACE
```

Global `--db-path` and `--vault-root` select the source catalog; the project must
be built-in or accepted. The remote repository is explicitly supplied for this
task and is not inferred from local Git config or registered as project fact.
Secret-shaped repository input is rejected before saving a plan or making a
request. Repository and SHA are normalized to lowercase. The attempt is pinned: the
report makes no assertion about a newer rerun, the branch tip or another workflow.
Private resources and enterprise hosts are unsupported. No token or proxy is
loaded, including from GitHub environment variables, Git config or `.netrc`.
TLS verifies the fixed hostname against OpenSSL's compiled system CA locations;
`SSL_CERT_FILE`, `SSL_CERT_DIR` and `SSLKEYLOGFILE` overrides are ignored. Session
key logging is disabled. Missing system CA locations fail closed. Environment
customization of TLS trust is unsupported for this fixed public profile.

`show` checks the saved plan and journal without networking. `run` makes at most
two credential-free GET requests; `verify` makes one. Each response is at most
256,000 bytes; compressed responses, redirects and automatic retries are refused.
The API version is fixed at 2026-03-10. A shared 20-second transport deadline is
checked before requests and between bounded `read1` calls, with socket timeouts.
This is not a process-killing wall-clock limit: operating-system DNS resolution
and header/socket reads can exceed the remaining deadline before control returns.
The client closes the response and rejects a late result when control returns.

`service.json` contains only the normalized scope, numeric workflow identity,
completed status, allowlisted conclusion and a locally constructed GitHub link.
Remote prose, response URLs, logs, job steps and artifact bytes are excluded.
Success means the specified attempt reports `success` and two normalized reads
match, with exact owned-file read-back. Both reads use GitHub's endpoint; they do
not independently reproduce CI execution or certify all required jobs. A stable
non-success conclusion records FAILED with a verified report. The CLI exits 2
for non-SUCCEEDED run/verify results. Failed transport/identity checks before the
write have no report; errors after a write require recovery and retain the file.

Completed replay checks local integrity and reports NOT_RECHECKED remote
freshness without network calls. `verify` reads the service again but leaves
historical journal state unchanged. If execution stops after STARTED, another
`run` records RECOVERY_REQUIRED without repeating a request. Use the existing
`recover TASK --expected-plan HASH` command: only an exactly matching, durably
owned report may be removed. Unowned, replaced, linked or edited files are
preserved for inspection. There are no remote mutations to undo. The existing
[private workspace and ownership limits](verified-tasks.md) apply.

## Validation — 2 December 2026

**992 pytest tests and eight standalone suites pass**, including 88 new service
cases. Synthetic responses exercise the real HTTPS client, including strict
scope, secret-shaped input rejection, credential/header isolation, redirects, HTTP/encoding/byte/deadline
failures, built-in projects without custom configuration, remote identity and conclusion validation, changed metadata, source
catalog changes, failed reports, replay and interrupted-output recovery. The
fresh installed CLI flow covers both success and failed conclusions, read-back,
fresh verification, offline preparation and replay without network requests.
The CI installed-package step now runs this service flow in all ten supported
Linux/macOS Intel × Python 3.10–3.14 jobs.

A live anonymous check of the public FREYA run shown above succeeded in about
one second, created a 505-byte report, independently fetched the same attempt,
verified it again and replayed without a request. Its synthetic local catalog
database remained byte-identical, with zero source files, model calls, remote
writes or production operations. Processing budgets and isolated release
preparation pass without activating a service. Production remains PLAN_ONLY;
canonical notes and recovery history are unchanged.

Evidence: [live trial](/Users/yoboxo/freya_backups/service_checks_20261202/live_validation.json),
[installed flow](/Users/yoboxo/freya_backups/service_checks_20261202/installed_service.json)
and [batch report](/Users/yoboxo/freya_backups/service_checks_20261202/validation.json).
This is one read-only service contract; goal-selector expansion, service writes,
multi-action control and milestone-3 cancellation/resume remain open.

OpenCode review prompted explicit system TLS trust without environment key
logging, library-result redaction and a plan-byte check before directory
creation. Regressions cover those fixes. Built-in project names are intentionally
supported alongside accepted projects: this task consumes no registered source
files and the remote scope is an explicit operator input. The documented socket/
deadline behavior remains a cooperative transport limit, not a hard wall-clock
supervisor. These two design choices were retained after review.

The first CI run exposed a repeatable macOS/Python 3.12 failure in the existing
terminal output-limit test. That test shortened every worker's wall budget to
0.4 seconds, including output/error cases. Only the timeout case now uses the
short deadline; output/error cases use the unchanged five-second production
budget and still require the exact failure code and confirmed child reaping.
Unconfirmed cleanup still requires recovery. Both failed attempts are preserved
in the batch report; the correction changes tests only.
