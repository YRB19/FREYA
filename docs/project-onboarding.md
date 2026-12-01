# Reviewed project onboarding

FREYA can register a project and associate its repository, documents and chats
without editing Python's built-in entity list. Onboarding changes local
configuration; it neither creates project files nor grants canonical write
authority. The daemon remains PLAN_ONLY.

## Prepare, inspect, accept

Write an explicit JSON manifest, for example `lumen-project.json`:

```json
{
  "name": "Lumen",
  "canonical_path": "Notion/Lumen/Lumen.md",
  "aliases": ["LumenApp"],
  "sources": [
    {"kind": "repository", "path": "Projects/Lumen", "scope": "tree"},
    {"kind": "document", "path": "Docs/Lumen.md", "scope": "file"},
    {"kind": "chat", "path": "Conversations/Lumen", "scope": "tree"}
  ]
}
```

All paths are relative to the configured vault. `tree` includes descendants;
`file` matches one exact path. Missing paths are allowed for future projects,
but existing paths must match their declared filesystem type. Repository means
a source tree association: this command does not clone, execute, scan Git
credentials, or require a `.git` directory. Canonical targets must be explicit
Markdown paths under `Notion/`; canonical files cannot serve as source evidence.

```sh
/opt/homebrew/bin/python3.14 -m freya.project_cli prepare lumen-project.json
/opt/homebrew/bin/python3.14 -m freya.project_cli show REQUEST_ID
/opt/homebrew/bin/python3.14 -m freya.project_cli accept REQUEST_ID --reviewer owner --reason "Checked project and source ownership"
/opt/homebrew/bin/python3.14 -m freya.project_cli list
/opt/homebrew/bin/python3.14 -m freya.project_cli resolve Projects/Lumen/README.md
/opt/homebrew/bin/python3.14 -m freya.project_cli history
```

Use `reject REQUEST_ID --reviewer owner --reason "..."` to decline a request.
Preparation and inspection do not activate it. Accepted/rejected requests retain
their immutable payload and recorded decision; repeating the same decision is
idempotent. A rejected configuration can be proposed again in a new request.
Reviewer and reason are required; they are operator labels, not signed identity.
Commands make no MCP or model calls. Manifest files are bounded to 64 KiB, with
at most 30 aliases and 100 associations. Secret-shaped configuration is rejected;
actor/reason fields are redacted before storage.

The CLI uses the existing local state DB and vault by default. For isolated use,
pass `--db-path PATH --vault-root PATH` before the command. A missing DB is an
error. Accepted configuration is bound to its resolved vault root; it cannot be
silently reused against a different vault.

## Ownership and history

Names, aliases and canonical targets cannot collide with another registered or
built-in entity. Associations must be disjoint, including case variants and
parent/child overlaps. A source root that strongly identifies another built-in
entity is rejected. If a descendant later identifies a different built-in entity,
that file becomes AMBIGUOUS instead of silently overriding ownership. Incidental
content mentions cannot override a registered source; unbound mentions of new
project names/aliases remain discovery candidates, not automatic ownership.

Paths must be normalized and confined to the vault, with no hidden components,
parent traversal or links inside the vault. The watcher checks confinement
before hashing/ingesting a file. OS path aliases above the resolved vault remain
usable. Files can still change after a check; this is not filesystem atomicity.

To attach more sources or aliases, propose the **full** manifest with additive
entries. Built-in entities can gain associations only with their existing exact
name and canonical target. Renaming, removing/reassigning an association, changing
its kind, or retargeting canonical content requires a future migration workflow;
these changes are rejected rather than rewriting provenance. Overlapping sources
inside one project are also refused, so a chat subtree cannot be hidden beneath
a broader document association.

Acceptance serializes collision checking and saves configuration + decision in
one SQLite transaction. A catalog-changing acceptance makes pending requests stale, so they
must be prepared/inspected against the current catalog. No source or canonical
file is created, deleted or moved.

## Reprocessing, evidence and write boundaries

The catalog digest participates in extraction caching and plan/review freshness.
An accepted update conservatively invalidates **all** earlier catalog-dependent
plans/approvals, including candidate-derived plans. Old plans remain immutable.
The watcher retries unchanged VERIFIED/IGNORED inputs after a catalog change;
normal reconciliation re-extracts relevant sources and builds new plans. The
periodic interval is currently 15 minutes; file events may process them sooner.
Unchanged content under the same catalog reuses extraction without new plans or
canonical reads. Associations do not bypass normal classifier/size/noise rules.

All registered `chat` sources require speaker/acceptance review, including code
examples. Known chat-export paths keep their existing authority restrictions even
if an association says `document`. Supported repository/document evidence follows
the existing extraction rules. Changed/ambiguous attribution withdraws unsupported
ACTIVE graph claims to NEEDS_REVIEW while preserving their evidence and history.

Plans use the project-specific canonical target without changing global Python
registries. Candidate clarification remains available through the
[candidate workflow](candidate-clarification.md). A new project's plan cannot be
accepted for APPLY: inspection exposes `PROJECT_WRITE_SCOPE_NOT_INTEGRATED`.
The external enforcer's scope registry has not been changed. Adding a local
project does not authorize arbitrary `Notion/` writes. Built-in entities retain
their existing reviewed execution requirements, writer-ownership restriction and
isolated integration gate.

This is G2's vault-scoped onboarding foundation. Watching repositories outside
the vault, converting original provider conversations, retrieval/overview commands,
renaming/migration, UI and integration of new project write scopes remain open.
Claude orchestration follows those source/authority boundaries; no model API is
called by this batch.

## Validation — 1 December 2026

All **551 pytest tests** and eight standalone suites pass. The 44 new cases cover
the actual onboarding → source pipeline → chat candidate → derived plan flow,
collision checks, atomic concurrent approval, stale requests/reviews, cache
invalidation, graph attribution changes, symlink confinement and CLI limits.

A copied production DB onboarded FREYA's existing chat folder only in that copy.
It reprocessed **174 sources**, created 174 source plans and three new-project
latest plans, and exercised 14 candidate dismissals with three idempotent derived
plans. All 389 original copied plans remained intact and were invalidated against
the changed catalog. Repeating unchanged inputs produced **zero new plans and
zero MCP reads** (0.541 seconds versus 3.505 seconds for the first pass on this
local dataset; these are trial measurements, not latency promises). Production
source/plan/graph/transaction/decision tables, canonical Markdown and recovery
files retained their fingerprints. No production project was registered.
Local evidence: `~/freya_backups/project_onboarding_20261201/validation.json`.
