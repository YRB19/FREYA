# Shared planning reservations

Implementation plan recorded before code, 9 December 2026.

Add an explicitly initialized, private, vault-bound planning budget outside the
source vault. One immutable USD/request-count policy and an append-only,
hash-linked reservation history with a durable head checkpoint cover calls across projects, processes and
restarts. Bound records, requests and output; validate the entire history under
a nonblocking process lease before admission. Refuse missing, corrupt, partial,
busy, replaced or unsafe state. Never reset, refill, adopt or silently repair it.

Reserve a conservative ceiling before token counting or generation: configured
maximum input/output tokens at configured rates, including every allowed retry.
Use integer nanodollars and round reservation amounts upward. Persist and fsync
the reservation before any provider request. Every admitted call consumes one
request and its full reservation permanently, including cancellation, rejection,
timeout, malformed output or process interruption. No automatic refunds,
settlement, retries of ambiguous requests or invoice claims. This deliberately
trades available budget for safety after uncertain outcomes. Existing per-request
token, cost, retry and timeout checks remain in force.

Offer `freya.budget_cli init/show` and opt-in `--budget-dir` on project reasoning
and the three model-backed task preparation commands. Use the same ledger across
explicit asks; preserve existing unbudgeted operation when it is omitted. Both
OpenAI and explicitly selected Anthropic use the shared reservation hook. Keep
model metrics and old task/queue schemas unchanged. Offline previews, no-evidence
answers, manual choices and execution/verification/replay make no reservations.
Store only typed model configuration and reservation metadata, never goals,
evidence, credentials, responses or provider error prose. Inspection is local,
read-only and carries no task, freshness or execution authority.

Validate exact integer boundaries, multiple requests and processes, concurrent
admissions, restarts, exhausted limits, retry arithmetic, ambiguous failures,
partial writes/fsync failures, strict history validation and workspace safety.
Exercise both provider transports offline, all CLI integrations and unchanged
task receipt validation. Add a fresh installed cross-process trial to CI. Run the
full suite, eight standalone suites, installed flows, constrained installation,
processing budgets, controller evaluation, isolated release preparation and ten
CI jobs. Obtain OpenCode review/commit/push when available; otherwise record its
blocker and use the roadmap's verified local-review/Git fallback. Do not activate
production, read credentials, mutate canonical notes or rewrite recovery records.

This is optional local reservation authority for participating requests, not an
account-wide spend limit. Independently selected ledgers have independent caps;
deleting or replacing a whole ledger outside FREYA cannot be detected across
fresh processes. Provider invoices, rate changes, external calls, document
maintenance and an unattended production trial remain outside this slice.

## Operator flow

Initialize once, outside the source vault, using an explicit decimal USD ceiling
and 1–256 logical requests. The parent directory must exist. FREYA creates the
private directory with mode 0700 and its records with mode 0600. Policy amounts
accept up to nine decimal places, from $0.000000001 through $1000000.

```sh
python -m freya.budget_cli --vault-root /absolute/vault \
  --budget-dir /absolute/private/planning-budget init --max-cost-usd 1 --max-requests 20
python -m freya.budget_cli --vault-root /absolute/vault \
  --budget-dir /absolute/private/planning-budget show
```

Pass that same `--budget-dir` to `freya.reasoning_cli --ask`, or after the
`prepare`, `prepare-goal` or `prepare-sequence` subcommand of `freya.task_cli`
alongside `--ask --config /absolute/model.json`. The ledger must already exist
and match the source vault. Both explicitly selected reasoning providers support
it; task selection and ordering retain their OpenAI-only contract. Omitting the
option retains per-request limits alone. There is no implicit global budget or
automatic daemon enrollment. Previews, manual choices, no-evidence answers and
selection short circuits that need no model do not open the ledger.

Each completion reserves:

`ceil((max_input_tokens × input_rate + max_output_tokens × output_rate) × (1 + retries) × 1000)`

integer nanodollars, where rates are USD per million tokens. Exact rational
arithmetic preserves upward rounding even for tiny configured rates. This uses
the full configured input ceiling, which can exceed the existing count-based
per-request reserve returned in model metrics. Prices are operator configuration;
the ledger does not fetch or verify them. Token-count transport retries are part
of the same logical request; the reservation covers generation retry capacity.
Provider token-count billing outside configured token rates is not enforced.

Admission holds a nonblocking process lease, verifies all records, then appends
and fsyncs a reservation and durably replaces its head checkpoint before any
provider call. Busy state rejects before network access. Existing transport
rules still allow only explicitly configured 429 retries; ambiguous failures
are never replayed. A reservation remains charged even when failure occurs
before generation, before token counting, or during output/schema validation.
Actual reported usage remains informational and cannot release authority.

`show` reports exact decimal limits, reserved/remaining amounts, reserved and
remaining requests, and the validated head hash. It makes no model calls or
record edits. A positive remainder does not guarantee the next configured call
fits. Exhaustion exits 2 with `SHARED_PLANNING_BUDGET_EXHAUSTED` before token
counting. Existing task metrics and plan/journal schemas remain unchanged;
the ledger grants no execution or freshness authority.

There is no reset, refill, settlement or refund command. Failed initialization,
partial appends, journal/checkpoint mismatches, leftover checkpoint stages, missing
records and unsafe/replaced state fail closed. Complete-line history truncation
also disagrees with the checkpoint. Preserve uncertain state for inspection;
FREYA does not repair it or discover/select a replacement budget. A caller able
to rewrite all history and checkpoints, or replace the entire directory between
processes, can bypass a local ledger. Hashes detect inconsistency, not malicious
same-user rewriting. Independent ledgers and calls omitting this opt-in remain
outside each other's limits.

## Validation — 9 December 2026

2557 pytest tests pass, including 74 focused regressions covering both providers, exact cost and
request boundaries, tiny-rate rounding, changed ambient decimal precision,
retry-inclusive reserves, retained timeout/billing/schema/interrupt charges,
partial writes, fsync/replace failures, complete-line truncation, corrupted
configuration/checkpoints, unsafe/missing entries, process interruption and the
256-request bound. The four model-backed CLI paths retain their existing metrics;
execution, verification and replay do not consume further reservations.

A constrained fresh installed cross-process trial registers three synthetic
projects and sends four explicit asks through the real reasoning CLI and provider
client against closed in-memory HTTP responses. Two answers succeed; a timeout
retains its reservation; the fourth ask rejects before token counting. Five
synthetic HTTP requests consume three permanent reservations totaling $0.008064
at fictional rates. Six competing processes admit exactly two requests into a
separate two-slot ledger; four observe exhaustion. Ledger inspection and task
execution/verification/replay preserve all budget bytes. Source and database
bytes remain unchanged after SQLite read-coordination fixture setup.

Eight standalone suites, the four existing installed CLI flows, a 20-cycle
controller evaluation, measured processing budgets, dependency checks and isolated
release preparation pass. No production activation, canonical operation, FREYA
live provider request or production secret/recovery access occurred.

OpenCode review returned provider.quota (HTTP 429). The roadmap's local diff
review and verified Git publication fallback applies. Local review removed the
ambient decimal precision dependency; no actionable findings remain.

Evidence: [validation record](/Users/yoboxo/freya_backups/planning_budget_20261209/validation.json),
[installed trial](/Users/yoboxo/freya_backups/planning_budget_20261209/installed-budget-final.json)
and [local review](/Users/yoboxo/freya_backups/planning_budget_20261209/local-review.json).
