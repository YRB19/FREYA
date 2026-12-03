# Explicit bounded GitHub check retries

Implementation plan recorded before code, 3 December 2026.

Add opt-in prepare-retry for one fixed read-only GitHub attempt check. Preserve
all old plans/journals and keep their terminal replay behavior exact. A new v3
service plan binds a flat chain of at most two stopped source tasks, source plan
and journal hashes, the exact original catalog/request/profile/tools/expectation
and the original selected goal if present. Each retry needs a new inspected hash;
there is no automatic loop, fallback or changed remote scope.

Allow FAILED only for explicit transient codes (HTTP 429/500/502/503/504)
with no recorded output and no artifact. Allow ROLLED_BACK only
after explicit recovery attests removal/absence, no success ever occurred and no
known nontransient FAILED result occurred. Reject active, prepared, successful,
uncertain, known completed-nonsuccess, unowned/output-bearing and over-depth
sources. Brief/terminal/sequence retries and sequence child substitution remain
unsupported; the new service v3 can compose as an ordinary fixed sequence child.

Prepare offline under all source leases; validate exact flat links and snapshots,
original goal/scope and current catalog, then persist a new inspected preview.
Before fresh execution recheck the entire lineage under held leases through both
GETs and result journaling. Each run keeps the existing two-read, zero-model,
zero-remote-write service budget. Completed replay checks local integrity without
ancestor records/network; explicit verify rechecks lineage and current remote
result. Failed retry plans never self-retry. Source records remain unchanged.

Expose journal_hash on service inspection and prepare-retry TASK_ID with required
--expected-plan and --expected-journal. Preparation makes no service/model/action
calls. Retain interruption/recovery behavior and CLI failure exits. Test transient
whitelist, recovery, selected intent, exact lineage and scope, altered snapshots,
depth, leases, sibling previews, sequence composition, replay and no source writes.
Exercise installed synthetic HTTP success/failure and fresh-process inspection;
run full regressions, eight suites, fresh install, budgets, isolated release and
ten CI jobs. Attempt OpenCode review; record quota before verified Git fallback.
No production activation, canonical writes or recovery-history rewriting.

Each stopped source may authorize only one successor. Persist a create-only
retry.json control claim (source plan/journal and successor ID/hash) under its
control lease after the new plan and PREPARED journal are durable. Repeated
preparation returns that existing successor instead of creating sibling attempts.
Every fresh retry run validates all ancestor claims and its own claim binding;
no orphaned preview can execute. A crash before claim publication can leave an
inert orphan; a crash after publication is discoverable through source inspection.
Claims are never removed by task recovery. This bounds the complete supported
chain to the original plus two retries, rather than merely bounding each branch.

## Use

Inspect an eligible stopped service task with `show`. Use both hashes from that
inspection to prepare a new task; inspect its new hash before execution:

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-SOURCE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-retry task-SOURCE --expected-plan SOURCE_PLAN_HASH \
  --expected-journal SOURCE_JOURNAL_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-RETRY
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  run task-RETRY --expected-plan NEW_INSPECTED_PLAN_HASH
```

Global `--db-path` and `--vault-root` select isolated state. Preparation makes no
network, model or action request. v1/v2 source tasks keep their old schemas and
terminal replay behavior. The new `freya.github-check-task.v3` stores the exact
original request, catalog, profile, tools, expected success and selected goal
(where present), plus the flat source plan/journal hashes. Changing repository,
run, attempt, commit or catalog requires separately prepared work.

Eligible FAILED codes are `GITHUB_HTTP_429_NO_RETRY`, `GITHUB_HTTP_500_NO_RETRY`,
`GITHUB_HTTP_502_NO_RETRY`, `GITHUB_HTTP_503_NO_RETRY` and `GITHUB_HTTP_504_NO_RETRY`.
Such failures must have no CREATED event and no
output file. These codes still mean no automatic transport retry occurred.
An explicit new inspected task is a separate attempt. Authentication, permission,
missing-resource, malformed-response, identity and ambiguous transport failures
are outside this whitelist. A completed remote failure result is not transient.
The legacy `GITHUB_RUN_NOT_COMPLETED` code also covers malformed status values;
local review therefore excluded it from the initial policy. Pending-run retries
need a more precise receipt before they can be enabled.

An uncertain task needs existing explicit recovery first. ROLLED_BACK is eligible
only when the journal attests output removal/absence, no SUCCEEDED event ever
occurred, no nontransient FAILED event occurred and the artifact is still absent.
This can authorize a fresh read after recovery of an uncertain report; it never
silently deletes an output or converts historical success into failed work.
Unknown files, invalid records and held leases fail before preparation or actions.
Brief, JSON-check and sequence retries/replacements remain unsupported here.

A source has one create-only `retry.json` claim binding its stopped snapshot to
one successor ID/hash. Repeating `prepare-retry` returns that successor's current
state, without making another task or action. A non-PREPARED result exits with
code 2; inspect it rather than treating it as a new executable preview. The claim
is also visible as `retry_successor` in service inspection. Recovery does not
remove claims. The supported chain has at most two retry tasks after the original.
There is no reset, automatic retry loop or sibling budget. Separate manual task
preparation remains a distinct explicit operation outside this chain.

The new plan/journal become durable before claim publication. An interruption
before publication may leave a visible but inert orphan preview; it cannot run
without the matching claim. Repeating preparation can publish a different
successor, leaving the orphan inert. An interruption after claim publication is
resolved by inspection or repeated preparation, which returns the same task.
Malformed claims fail closed; there is no automatic repair or history rewrite.
Use the existing cooperative ownership contract for the private task workspace.

Fresh execution rechecks all source snapshots, output absence, exact flat links,
claims, goal/scope and current catalog under all source/control leases. Those
leases stay held through both credential-free GETs and result journaling. The
existing two-request budget, fixed endpoint, output ownership, failure states and
recovery behavior apply. Failed tasks never self-retry on `run`. Retry v3 plans
can be prepared members of a new fixed sequence; existing sequence fail-stop and
cancellation apply. This does not substitute children in an existing sequence.

Completed replay checks the new task's local report integrity without ancestor
availability or network. Explicit `verify` requires the pinned source lineage and
one independent fresh remote read. A changed ancestor may invalidate verification
without rewriting historical success. Claims and source plan/journal bytes remain
unchanged through retry execution, verification and replay.

## Validation — 3 December 2026

1402 pytest tests pass, including 63 new retry cases. Coverage includes all
transient codes, selected intent, recovery, ineligible/uncertain/completed sources,
flat lineage and claims, exact scope/catalog snapshots, chain bounds, interrupted
preparation/execution, byte limits, ancestor leases, no-network replay and fixed
sequence composition. Eight standalone suites, fresh constrained installation and
dependency checks, all four installed CLI flows, performance budgets and isolated
release preparation pass.

The installed service trial fails the original check with synthetic HTTP 429,
fails the first retry with HTTP 503 and completes the second retry. Fresh installed
processes inspect and idempotently prepare each preview offline, including a
busy-source lease refusal. Synthetic HTTPS execution and independent verification
retain original intent/scope; completed replay makes no request. Ancestor plans,
journals, claims, database and source fingerprints stay unchanged. See the
[installed trial](/Users/yoboxo/freya_backups/service_retries_20261203/installed-service.json)
and [validation record](/Users/yoboxo/freya_backups/service_retries_20261203/validation.json).
OpenCode review returned quota HTTP 429; local diff review and verified Git
fallback apply. No daemon activation, canonical write or recovery-history rewrite.
General child replacement and automatic restart execution remain open.
