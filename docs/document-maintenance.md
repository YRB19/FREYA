# Reviewed source-document maintenance

Implementation plan recorded before code, 10 December 2026.

Add a separate, offline operator workflow for one exact, unique text replacement
in one existing Markdown file inside an explicitly accepted repository. Keep
canonical Notion notes, model selection, existing task/queue schemas, daemon
permissions and production state outside this slice. Registration alone grants
no write permission: applying requires the inspected exact plan hash and an
explicit exclusive-access assertion. Other editors and writers must be stopped
for application; advisory filesystem locks coordinate participating FREYA calls
but cannot enforce exclusion against arbitrary external writers.

Bind the plan to the accepted catalog, vault/repository/directory and file
identities, original mode and exact original/result bytes and hashes. Require
one match, a real change, valid UTF-8, bounded Markdown and secret-shaped text
refusal. Preserve every byte outside that replacement. Show the exact unified
diff before application. Confine descriptor-based reads/writes without symlink
following; refuse hardlinks, unsafe paths/types/modes and canonical targets.

Use an existing private task workspace outside the vault, on the same filesystem,
to stage replacement bytes. Persist the inspected plan and ordered journal before
effects. Hold parent-directory and source-file advisory leases; recheck the
complete source/catalog binding immediately before one atomic replacement.
Persist write intent before replacement; independently reopen/read back the
result and fsync both affected directories before the success receipt. Preserve
the original document in the private immutable plan. No automatic rollback,
adoption, source retry or repair is permitted after uncertain write intent.

Completed replay reads local history only. Independent verify checks current
source/catalog/result bindings without changing the journal. Read-only reconcile
reports before/result/changed/unavailable observations and private staging state;
matching result bytes without a success receipt do not establish completion.
Interrupted application requires inspection and a new explicit reviewed edit
based on the observed document. Staging residue remains private evidence.

Add strict plan/journal validation, bounded/sanitized CLI errors, regressions for
freshness/scope/forgery/path confinement, conflicting plans, permission changes,
lease contention, partial staging, fsync/replacement/receipt failures, missing
receipts, local replay and observation-only recovery. Add an installed three-project
cross-process preview/apply/verify/conflict/reconciliation trial to CI. Run full
tests, eight standalone suites, all installed flows, processing budgets, controller
evaluation, constrained fresh installation and isolated release preparation.
Attempt OpenCode review/commit/push; use the roadmap's recorded local review and
verified normal Git fallback if unavailable. Require all ten CI jobs to pass.
Do not apply this workflow to production documents or activate the daemon.
