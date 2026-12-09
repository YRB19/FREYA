# Repeated three-project controller evaluation

Implementation plan recorded before code, 8 December 2026.

Add an installed, offline `python -m freya.controller_evaluation` command with
1–30 bounded cycles (default five), covering three explicitly registered synthetic
projects. Create and remove only a fresh temporary vault/database/task workspace;
accept no existing database or vault path. Refuse ambient canonical pipeline
hooks and require a separate process. Keep production, credentials, canonical
notes and old recovery records untouched. Bound output and withhold exception
prose, source excerpts, private paths and synthetic credentials.

Register all projects before pinning evidence/tasks. Ingest role-aware synthetic
user decisions, create an evidence brief and an explicitly scoped model-selected
JSON check per project, then cancel original sequences and claim exact v12
continuations. Bind those targets into priority-ordered v2 queues. Advance source
configuration between cycles with new explicit goals; never reuse old hashes as
fresh authority. Preserve per-cycle source/database bytes during controller work.

Rotate normal completion, cooperative cancellation after the first target,
elapsed admission exhaustion after the first target, lost queue completion
receipt, and a visible invalid-JSON failure. Use instance-local deterministic
clock/receipt fault injection only in the temporary trial. Independently verify
successful targets and queues. Reconcile interrupted work without adoption or
action replay; inspect and explicitly requeue only still-prepared targets. Preserve
prior plans/journals/claims and stop reports. No automatic continuation of failed
or partly executed actions. Check recorded cross-project reports, overlap
semantics, partial coverage, priorities, historical freshness and local replay.

Exercise the actual OpenAI client and selection cost validators against a closed
in-memory transport and explicit synthetic credential, with no live requests or
environment secret loading. Verify reservation at the exact cost ceiling, rejection
below it, retry-inclusive reserve rejection before generation, and token-ceiling
rejection before generation. Bound selected-task metadata with existing per-request
limits. Count simulated token/cost usage separately from zero live cost; verify
execution, reporting, verification and replay add no model calls. These validate
existing per-request gates, not shared spending authority. A durable aggregate
budget across separate planning requests, provider invoice enforcement and a
wall-clock production trial remain open.

Report cycle/scenario/project outcomes, exact observed queue/report hashes,
expected failures and unreceipted completions, explicit requeue counts, synthetic
model counters and cost estimates, operation timings, source/database/history
checks and zero live/model/canonical/production operations. Derive pass/fail from
observed invariants, not expected counters alone. Emit no full plans/evidence or
raw errors. Add a small five-scenario installed trial to each CI job; run a larger
local trial (at least 20 cycles) plus regressions, full tests, eight standalone
suites, all installed flows, fresh constrained installation/dependency checks,
processing budgets, isolated release preparation and ten CI jobs. Attempt
OpenCode review; use documented local-review/verified-Git fallback if unavailable.

## Run the trial

Run in a separate process. There is no existing-vault/database mode, no live
provider option and no external task discovery:

```sh
python -m freya.controller_evaluation --cycles 20 --output /absolute/local/controller-trial.json
```

`--cycles` accepts an integer from 1 to 30. Five cycles exercise each scenario
once; additional cycles rotate the project receiving first priority. The default
is five. A requested output file must be new; existing files and symlinks are
refused. Reports are created with mode 0600. No report file is created unless the
trial completes. CLI exit 0 means the observed trial invariants passed; a failure
exits 2 with a bounded code and withheld exception prose.

Each cycle advances configuration in three temporary registered projects (Lumen,
Prism and Harbor), prepares a scoped model-selected JSON check and an evidence
brief per project, and binds claimed continuations into a priority queue. The
original goal, exact source/plan/journal bindings, claims and historical action
limits remain in force. User-role chat excerpts retain UNVERIFIED_EXPORT_METADATA
authority; source hashes and JSON pointers make them attributable without treating
exported roles as authenticated decisions or proof of implementation.

The scenarios rotate through successful execution, cancellation after one target,
admission-budget exhaustion after one target, loss of a queue completion receipt,
and an invalid-JSON diagnostic failure. Clock and receipt faults are deterministic
instance-local fixtures; their original methods are restored in `finally` blocks.
They do not measure elapsed-time deadline precision in production. The other
scenarios use the real monotonic admission clock with a generous 60-second budget
to avoid mistaking host scheduling delays for the injected stop. Successful
results are independently verified. An interrupted queue records recovery without
adopting a completed target whose receipt was lost. Only still-prepared targets
enter a new explicit queue. The failed/uncertain history remains unchanged; no
partly executed task is retried or automatically replaced.

Cross-project reports preserve overlapping histories and NOT_CHECKED freshness,
including a partial report with one explicitly missing queue. Project outcomes
include terminal plan/journal hashes and distinguish successful independent checks
from a verified failed-child diagnostic. Before the next cycle, changed source
configuration must make an older successful target fail fresh verification.
Controller work must preserve source bytes, database logical state and main/WAL
file hashes, along with earlier plan/journal/claim bytes. SQLite coordination
metadata is excluded. Source changes are deliberate fixture setup between cycles.

## Cost interpretation and limits

The real OpenAI client and task-selection validators receive closed in-memory
responses and an explicit synthetic credential. The transport has no live HTTP
fallback, and no environment secret is loaded. Synthetic rates are $1/$2 per
million input/output tokens; they are test data, not current provider prices.
The fixture counts 100 input tokens, reserves 1124 input plus 128 output tokens,
and uses 50 reported output tokens. The $0.00138 reserve is admitted exactly at
the configured ceiling. A lower ceiling, retry-inclusive reserve above the same
ceiling, and insufficient reserved input capacity must reject before generation.

Reports separate planning generations from cost-probe generations and count
observed rejections, synthetic token usage, and estimated/reserved costs at those
fictional rates. Live requests and live model spending are zero. Execution,
verification, reporting and terminal replay must add no model calls. A token-count
request is a separate simulated request, not a generation. These checks validate
existing per-request gates; they do not create a shared spending ledger across
independent asks, prevent external account spending or guarantee provider invoices.
Optional [durable shared planning reservations](planning-budgets.md) are now
available separately. This historical evaluation continues to exercise the
per-request gates without a shared ledger.

Cycle timings use the real performance clock and describe this bounded temporary
workload. They are not latency guarantees or a wall-clock unattended trial. The
report hash binds its redacted observations, including timings and exact captured
queue/report hashes. Temporary artifacts and sources are removed at completion,
so those hashes are historical observations, not retained execution authority or
an independently re-verifiable archive. Reports omit full plans, evidence excerpts,
private paths, exception prose and synthetic credentials; encoded output is capped
at 256000 bytes. CI runs all five scenarios on Linux/macOS with Python 3.10–3.14.
A longer production trial, source-document maintenance and unattended execution
remain open.

## Validation — 8 December 2026

2483 pytest tests pass, including 37 new evaluation regressions. The maximum
30-cycle case verifies exact project rotation and priority outcome order. Fault
regressions detect misleading freshness, merged reports, wrong receipt totals,
unrelated stale-verification errors, unexpected history additions during requeue,
prior-cycle changes and observation writes. Every evaluation test has live-network
and secret-loader tripwires. Cleanup is checked after successful runs, setup
failure and cycle failure; existing/symlinked output files remain unchanged, and
both compact and emitted JSON byte ceilings fail closed.

The fresh installed 20-cycle run observed 60 project targets: 56 independently
verified successes, four expected invalid-JSON failures, four unreceipted successes
left unadopted in their stopped queues, and 32 explicitly requeued untouched targets.
It rejected 40 cost and 20 token probes before generation. The closed transport
observed 140 token-count requests and 80 generations (60 planning, 20 boundary
probes), with 8000/4000 simulated input/output tokens. At the fictional rates,
estimated generation cost totaled $0.016 and reservations $0.1104; live requests,
spending and execution-time model calls were zero. The run took 6.789 seconds,
with cycle p95 414.896 ms on this local warm-cache environment, not a latency SLA.
Four existing installed CLI flows, eight standalone suites, constrained fresh
installation/dependency checks, processing budgets and isolated release preparation
also pass. CI adds the five-scenario installed run to every supported job.

OpenCode reviewed the diff and confirmed closure of five low findings: use a
generous real budget outside the injected deadline case; bound the emitted pretty
report as well as compact JSON; detect additions inside sealed history; require
the expected stale-source error; and assert exact rotation with offline tripwires
in every test. History observation windows and individually scoped child goals
were also tightened. No unresolved review findings remain.

Evidence: [validation record](/Users/yoboxo/freya_backups/controller_evaluation_20261208/validation.json),
[installed trial](/Users/yoboxo/freya_backups/controller_evaluation_20261208/installed-controller.json)
and [review recheck](/Users/yoboxo/freya_backups/controller_evaluation_20261208/opencode-review-recheck.jsonl).
