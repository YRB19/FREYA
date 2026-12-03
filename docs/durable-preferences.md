# Durable presentation preferences

Implementation plan recorded before code, 3 December 2026.

Add a private, vault-bound preference store outside the source vault, independent
of facts, accepted decisions, model configuration and task execution authority.
Support only response_detail (concise/standard/detailed) and suggestions
(include/omit), with global defaults and project overrides. Store explicit local
operator changes in a hash-linked revision history. Require the inspected head
hash for set/unset; stale or malformed history fails closed. Preserve prior
revisions and make no-op writes idempotent. Bound the pilot to 32 project scopes,
256 revisions and 256 KB; refuse overflow rather than prune history.

Use descriptor-confined private regular files and a nonblocking process lease.
Atomically replace the complete validated history, fsync file/directory and refuse
unsafe roots, symlinks, hard links, permissions, path replacement and corrupted
records. Reads never initialize a missing store. Bind history to the vault root;
local hash links provide integrity checking, not authentication against the owner.

Add preferences CLI init/show/history/set/unset. Resolve project names through
the accepted read-only catalog before project-scoped changes. No model or
canonical/source/database writes. Integrate an explicit --preferences-dir only
with read-only reasoning preview/answer. Resolve a snapshot at request time and
bind its head hash, project and effective values into the packet hash, outside
citable evidence. Validate typed presentation values before model construction;
use fixed prompt instructions and locally omit suggestions when requested.
Do not change source citations, unknowns, provider/budget configuration, task
schemas, action permissions, cancellation, recovery or execution behavior.

Cover restart persistence, inheritance/unset, stale concurrent updates, audit and
packet tampering, private path/file boundaries, atomic failures, bounds and
no-action/no-fact promotion. Exercise installed cross-process CLI persistence and
synthetic OpenAI reasoning. Run full regressions, eight standalone suites, fresh
constrained install, budgets, isolated release preparation and ten CI jobs.
Attempt OpenCode diff review and record quota before verified Git fallback.
No production activation, canonical write or recovery-history change.
