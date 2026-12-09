# Processing budgets and repeatable measurements

FREYA's deterministic ingestion and source-linked retrieval now have an offline
benchmark command. It measures processing, extraction reuse, failures and queue
capacity. It never asks a model or executes a canonical proposal. Explicit
reasoning retains its separate per-request token, cost and timeout limits in the
[reasoning guide](project-reasoning.md).

## Run the measurements

```sh
python -m freya.performance --enforce-budgets --output /absolute/local/synthetic-performance.json
```

The default creates temporary UsageOS, ResearchOS and StudioOS projects, each
with eight documents, one Python file and a 100-message native conversation.
It measures 30 initial file settlements, 150 unchanged settlements, and 15 each
of cached and source-verified searches. It also checks content/rule invalidation,
stale-source exclusion, unchanged plan counts and a burst exceeding queue
capacity. Temporary files and the state database are removed after the run.
Canonical hooks must be unset; run it in a separate process. There are no
credentials, MCP initialization, model requests or canonical operations.

`--documents` allows 1..50 documents per project; `--messages` allows 1..300 chat
messages per project; `--repeats` allows 1..30. Workload limits keep the command
bounded. Reports contain aggregate measurements, versions and match/exclusion
counts, without source excerpts, raw exception prose or machine-specific paths.

An explicit mode probes an existing database using only SQLite read-only
connections and the existing source verifier:

```sh
python -m freya.performance \
  --db-path /absolute/local/freya_state.sqlite3 \
  --vault-root /absolute/vault \
  --project UsageOS --project ResearchOS --project StudioOS \
  --query PostgreSQL --repeats 10 --enforce-budgets \
  --output /absolute/local/retrieval-performance.json
```

All three path/project options are required together. Choose 1..10 distinct
projects. This mode does not initialize or migrate a write-capable store, run
extraction, or change source files. A missing database is never created.
Database fingerprints before and after the probe detect concurrent changes;
a difference does not identify their writer. Fingerprinting and workload setup
are outside the individual operation latency measurements. Source verification
uses the existing per-source and total byte limits and can exclude stale,
unavailable or oversized sources.

## Budgets and interpretation

| Operation | p95 budget |
| --- | ---: |
| Initial file settlement, including extraction/planning | 1,000 ms |
| Unchanged file settlement, including hashing and state check | 100 ms |
| Cached literal evidence search | 500 ms |
| Search with bounded source hash verification | 1,000 ms |

Percentiles use the nearest-rank method; small sample p95 values can equal the
maximum. Reports include per-project retrieval timings, operation counts,
failure counts/rates, extraction cache hits, and zero model/token usage for
these deterministic paths. This is extraction reuse, not a stored model-response
cache. Exception details are bounded to 100 records while failure counts remain
complete. Missing matches and excluded sources are visible separately from
operation failures. Timing a query that returns no evidence does not establish
recall or answer quality.

The command exits with status 2 if correctness checks or operations fail.
`--enforce-budgets` also makes budget violations fail the command. Without that
flag, timing violations remain visible in the report. CI enforces the same
generous budgets on a smaller isolated workload (four documents and 40 chat
messages per project, two repetitions), on Linux/macOS and Python 3.10–3.14.
CI JSON is printed in the job log. These budgets describe this pilot workload;
larger catalogs, concurrent writers, canonical MCP reads and live reasoning need
their own measurements.
Settlement timings measure processing after dispatch, excluding the 1.5-second
debounce quiet period and time waiting behind other callbacks or reconciliation.

## Watcher processing and recovery

The application debounce queue holds at most **1,024 distinct pending paths** by
default, plus at most one in-flight callback. `main.py --max-pending-paths` accepts
1..10,000. A single worker replaces one timer thread per event path. Repeated
events update the path's quiet deadline; a new event during its callback remains
pending for a later pass. Pipeline state access and reconciliation stay serialized.
This bounds FREYA's debounce backlog; it does not impose a memory limit on the
OS event stream or watchdog's upstream event queue.

When full, the queue counts overflow and sets `needs_reconcile`. The periodic
reconciliation (normally every 15 minutes, also run at startup) scans disk to
recover changes the event stream omitted. A successful scan clears the flag only
if no new overflow or callback failure occurred during that scan. Failed scans
leave the flag set. Worker exceptions are counted without killing the worker.
Returned/logged reconciliation summaries include cumulative queue and processing
metrics since process start; these counters are not a durable task journal.
`settle_failures` and `callback_failures` count escaped exceptions; the daemon's
existing processing wrapper also records handled pipeline failures in state
health as FAILED sources.

Shutdown cancels pending paths and rejects later enqueue attempts. An in-flight
callback may finish; shutdown waits up to five seconds and logs if it remains
active. It does not forcibly interrupt a database operation. Startup reconciliation
recovers cancelled pending work from disk.

Unchanged completed extraction in NEEDS_REVIEW is now reusable. The state gate
checks source/extracted hashes, extraction status/version, conversation parser
version and project registry before skipping the pipeline. Review decisions,
plans and NEEDS_REVIEW status remain intact. Changed input, outdated rules or
parser, registry changes, incomplete extraction and failed processing still
re-enter the pipeline. Reuse never accepts a review or establishes implementation.
Neither watcher processing nor these benchmarks invoke project reasoning.

## Local validation — 1 December 2026

**744 pytest tests and eight standalone suites pass**, including 29 new queue,
cache and benchmark cases. An installed-package benchmark passed outside the
checkout. A real filesystem-event smoke test processed a new source once,
reused it after an unchanged edit, and stopped its worker cleanly.

The default synthetic run measured p95 initial settlement **16.206 ms**, unchanged
settlement **2.116 ms**, cached search **14.960 ms**, and verified search
**16.737 ms**. All nine correctness checks passed, with **150/150** extraction
cache hits, zero failures and zero model/canonical operations. A 640-path burst
at capacity 64 retained 64 pending paths and recorded 576 overflow events.

Read-only production retrieval made 60 searches across UsageOS, ResearchOS and
StudioOS. Aggregate p95 was **11.501 ms** cached and **19.425 ms** source-verified,
with zero operation failures and an unchanged database fingerprint. The PostgreSQL
query returned six verified matches for UsageOS and none for the other two
projects; excluded-source counts were 7, 4 and 1 respectively. This measures the
current filtered evidence path, not complete project coverage.

Evidence: [synthetic report](/Users/yoboxo/freya_backups/runtime_reasoning_20261201/processing_budgets_synthetic.json)
and [read-only retrieval report](/Users/yoboxo/freya_backups/runtime_reasoning_20261201/processing_budgets_retrieval.json).
These are local warm-cache measurements, not a service-level guarantee.
The production daemon was not redeployed. Canonical notes and recovery history
were not touched. Longer trials, larger project catalogs and future controller
model/action budgets remain open.

## Controller trials — 8 December 2026

The separate [controller evaluation](controller-evaluation.md) now exercises
1–30 cycles across three temporary registered projects, including queue priorities,
stops, explicit requeue, historical reports and independent result checks. It also
validates existing per-request OpenAI cost/token gates through a closed synthetic
transport. Those simulated cost estimates are separate from zero live spending;
there is no shared planning-spend ledger or invoice guarantee. This trial adds no
new settlement/retrieval latency guarantees or production scheduling authority.

## Shared planning reservations — 9 December 2026

Optional [planning budgets](planning-budgets.md) now reserve a durable shared
USD/request ceiling before participating provider calls. These conservative local
reservations are separate from performance measurements and queue elapsed-time
admission limits. Failed calls retain their full configured token/retry reserve;
invoice enforcement and automatic settlement remain outside FREYA.
