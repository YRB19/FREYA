# Bounded restart coordination

Implementation plan recorded before code, 5 December 2026.

Add prepare-restart with one to three explicit source task/plan/journal bindings.
This first coordinator supports safely stopped v7–v11 sources: v7/v8/v9 route to
replacement-aware v9; v10/v11 route to v11. Original/v5/v6 work retains its manual
continuation policy because it lacks the immutable successor claims required for
crash-safe coordinated publication. Never scan a workspace or infer new work.

Prepare a new freya.restart-task.v1 with fixed ordered source snapshots and exact
continuation previews (schema, project, goal, children, profile and full receipt).
Capture through existing guarded continuation services, rejecting existing claims
on newly queued sources, changed expected hashes, unsafe work, exhausted bounds,
duplicates and oversized plans before new workspace creation. Plan preparation
publishes no successor and performs no child action. Fresh successful service
prefixes may require bounded GETs. Keep existing continuation/replacement caps.

Running the inspected restart hash publishes at most three continuation previews,
never runs children. Recheck each exact preview inside its existing source/ancestor/
control/member leases before publication, using an optional expected-preview
binding in the existing v9/v11 preparation path. Same-source races adopt only the
exact matching immutable successor. Source/claim changes fail-stop; preserve all
already published previews and remaining work. No rollback, recovery or cleanup.

Use a closed bounded durable journal with exact ordered admission and publication
receipts. Interruption at STARTED/admitted/publication boundaries may resume only
this idempotent preview publication. Before-claim orphans remain inert; after-claim
interruption adopts the same successor. Record publication before moving on.
Completed replay returns local durable publication receipts without ancestors,
network or new actions. A successful coordinator means previews published, never
child success or execution authorization. Operators inspect/run successor hashes.

Support cooperative cancellation between publication admissions; an admitted
publication may finish. A cancelled/failed batch is terminal and never silently
restarts. Read-only reconciliation distinguishes pending publication, interrupted
idempotent publication, terminal outcomes and historical completion, with unchecked
freshness. Explicit verification checks published bindings and complete pinned
source history/fresh prefix, while reporting successor current states separately
from child verification. Recovery cannot delete artifacts or grant execution.

Test schema routes/caps, fixed binding and ordering, no child/model/canonical
operations, source/receipt/claim changes, all relevant leases, successor races,
publication/journal crash boundaries, cancellation, fail-stop, closed journals,
byte limits, idempotent completed replay and read-only reconciliation. Extend the
fresh-process installed task trial with coordinated publication and separate
successor execution. Run full tests, constrained install, four installed flows,
eight standalone suites, budgets, isolated release and ten CI jobs. Attempt scoped
OpenCode review, recording quota plus local diff review/verified Git fallback if
needed. No production activation or canonical/recovery-history writes.
