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
