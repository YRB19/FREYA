# Bounded project task sequences

Implementation plan recorded before code, 2 December 2026.

Compose two or three existing, individually prepared brief, JSON-check or public
GitHub-check tasks into an operator-ordered sequence. Require explicit child IDs
and exact inspected plan hashes, unique members and one project/workspace/vault.
Reject nested sequences, unknown schemas, malformed scope, completed children and
hash mismatches before persisting the parent. Keep all existing plan and receipt
contracts unchanged. The parent has a new strict schema and hash, bounded goal,
fixed limits and a linear list of child bindings; it cannot invent arguments,
pass outputs between tasks, call a model or select arbitrary tools.

Preparation and inspection perform no action, subprocess or remote request. An
explicit run requires the inspected parent hash. Take the parent lease and all
child leases nonblockingly before starting; load every child with its pinned hash
and require PREPARED. Hold these leases through the ordered run. Each child keeps
its existing source/profile freshness checks, action budgets, independent result
verification and ownership journal. Stop on the first failed or uncertain child;
retain earlier verified outputs and leave later tasks untouched. This is not an
atomic transaction, and successful earlier outputs are not automatically undone.

Durably record parent start, each step start/success and terminal result. Validate
journal details against ordered child bindings, not only generic state changes.
Interrupted parents never resume automatically, including a crash after child
success but before the parent step receipt. Inspect and recover affected children
through their existing explicit recovery contracts; prepare new work to continue.
Parent recovery cannot remove child outputs. Cancellation/resume remains a later
milestone. Completed successful replay checks child artifact integrity without
another action, model, subprocess or service request. Explicit verification checks
all child results and current sources/service state without rewriting history.

Acceptance covers mixed ordered tasks, success/failure/uncertainty at each step,
all selected and legacy child schemas, duplicate/nested/cross-project members,
rehashed plan and journal tampering, expected-hash gating, all-child preflight,
concurrent direct and sequence runs, interrupted step receipts, changed outputs,
replay without networking, verification and owned child recovery. Extend installed
CLI validation, run full regressions, eight standalone suites, fresh constrained
installation, processing budgets, isolated release preparation and ten CI jobs.
Use OpenCode review/commit/push when available; record quota blockers and verify
normal Git fallback directly. Preserve the production PLAN_ONLY daemon, canonical
notes and recovery history. No deployment or activation belongs to this batch.
