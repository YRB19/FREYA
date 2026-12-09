# Shared planning reservations

Implementation plan recorded before code, 9 December 2026.

Add an explicitly initialized, private, vault-bound planning budget outside the
source vault. One immutable USD/request-count policy and an append-only,
hash-linked reservation history cover model calls across projects, processes and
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
