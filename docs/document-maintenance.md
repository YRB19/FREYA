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
identities, original mode/group and exact original/result bytes and hashes. Require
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

## Operator flow

This is a separate manual workflow, not a tool available to the model, task
selector, sequences or execution queues. It changes one existing `.md` file
inside an explicitly accepted repository tree. Only user-owned regular files
with one link and mode 0600, 0640 or 0644 are supported. Symlinks, hidden paths,
canonical `Notion/` targets, secret-shaped text and known secret filenames are
refused. Markdown syntax and factual correctness are not verified.

Use a private task directory outside the source vault on the same filesystem.
Its parent must exist. Put the exact old and new text fragments in two ordinary
UTF-8 files (each at most 8000 bytes); the old fragment must occur exactly once.
The result must differ and remain a nonempty UTF-8 document of at most 32000
bytes. Replacement preserves bytes outside that occurrence, including line
endings. No newline normalization or Markdown rewriting occurs.

```sh
python -m freya.document_cli --db-path /absolute/state.sqlite3 \
  --vault-root /absolute/vault --task-dir /absolute/private/document-tasks \
  prepare Lumen Projects/Lumen/README.md \
  --old-text-file /absolute/old.txt --new-text-file /absolute/new.txt
```

Read the returned `plan`, including its exact `diff`, original/result text,
path and hashes. `show TASK_ID` reads that same immutable plan and journal. A
preview creates only private task records; it does not change the source.
Stop other source editors and catalog/onboarding writers before application.
Then explicitly apply the inspected hash:

```sh
python -m freya.document_cli --db-path /absolute/state.sqlite3 \
  --vault-root /absolute/vault --task-dir /absolute/private/document-tasks \
  apply TASK_ID --expected-plan INSPECTED_HASH --exclusive-access
```

`--exclusive-access` is the caller's assertion that other writers are stopped;
it does not freeze arbitrary editors. Parent-directory/source-file advisory
leases coordinate participating FREYA editors across task workspaces. Complete
source/catalog bindings are checked before staging and immediately before write
intent, then independently after replacement. There is no portable atomic
compare-and-swap against uncooperative external file writers: a writer racing
after the last check can invalidate this contract. Keep access exclusive for
the entire application. Scope registration and caller assertions do not
authenticate a human reviewer or approve source claims as project facts.

The workflow preserves basic file mode and group, replaces the inode and updates file
timestamps. It refuses detected ACLs, user extended attributes and nonzero file
flags rather than discard them. Linux queries descriptor-based attribute names;
macOS uses the native descriptor metadata APIs. macOS `com.apple.provenance`
bookkeeping is permitted and regenerated for the new inode. Arbitrary metadata,
ACL/xattr preservation, owner changes and multi-file edits are unsupported.
If the original group cannot be set on the private stage, application fails
before write intent without replacing the source.
Source and workspace metadata must fit these restrictions.

## Verification and interruption

`verify TASK_ID` independently checks the current exact result identity, bytes,
mode, directory bindings and catalog. It requires a durable success receipt and
does not edit the journal. Apply exits 0 only for recorded success; failure and
uncertainty exit 2. Reapplying a completed task returns historical success with
`replayed: true` and freshness `NOT_CHECKED`, without opening source/catalog
content or performing another replacement. Use `verify` for current state.

`reconcile TASK_ID` observes source and private staging state without changing
either, adopting a result or replaying an action. Source observations distinguish
`BEFORE_MATCH`, `RESULT_BYTES_MATCH`, `CHANGED` and `UNAVAILABLE`; result bytes alone
do not establish identity, mode, freshness or completion. Private stage bytes and
whether their identity has a durable staging receipt are reported separately.
Identity attestation is `null` when stage bytes cannot be observed or are absent.
Full observation coverage exits 0 with `OBSERVED`, even for a failed/interrupted
task; unavailable observations yield `PARTIAL` and exit 2. Neither is permission
to resume the edit. Stage residue remains private evidence.

Interrupted apply never retries, adopts a matching result, restores original
bytes or deletes unknown files. Inspect/reconcile the exact history, inspect the
document, and prepare a new explicitly reviewed edit from its current bytes if
needed. The original text remains in the private plan. A stage failure can leave
private partial staging bytes; a write-intent interruption can leave either
original or replacement source bytes, including a completed write with no success
receipt. No automatic recovery or rollback can overwrite intervening edits.

## Validation — 10 December 2026

All **2637 pytest tests** pass, including 80 document-specific cases covering
confinement, freshness, forged plans/journals, metadata, leases and interruption
boundaries. Eight standalone suites, constrained fresh installation, dependency
checks, seven installed flows, processing budgets, the 20-cycle controller
evaluation and isolated release preparation also pass.

The installed cross-process trial uses three temporary projects and five exact
previews. Two edits receive durable success receipts and independent verification.
A third replacement deliberately loses its success receipt: reconciliation
observes result bytes without adopting completion, and reapplication performs no
write. Competing/stale previews reject, a new explicit preview preserves an
external edit, and completed replay remains historical after a later external
change. Plans, prior journals, protected sibling files and the project database
remain unchanged outside the expected append-only task history. The trial uses
no credentials, live requests, canonical operations or production state.

The installed document trial is included in every Linux/macOS × Python 3.10–3.14
CI job. The publication and CI results are recorded separately in the
[validation report](/Users/yoboxo/freya_backups/document_maintenance_20261210/validation.json).
