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

## Use

Choose a new private directory outside the vault. `init` is explicit and preserves
an existing store. `show` returns the current `head_hash`; every set/unset must
supply that exact hash. A stale hash refuses the update, including after an
ambiguous write result. Inspect again before deciding on another change.

```sh
python -m freya.preferences_cli --preferences-dir /absolute/local/freya-preferences \
  --vault-root /absolute/vault init
python -m freya.preferences_cli --preferences-dir /absolute/local/freya-preferences \
  --vault-root /absolute/vault show
python -m freya.preferences_cli --preferences-dir /absolute/local/freya-preferences \
  --vault-root /absolute/vault set response_detail concise \
  --expected-head INSPECTED_HEAD_HASH --actor operator
```

Available keys are `response_detail` (`concise`, `standard`, `detailed`) and
`suggestions` (`include`, `omit`). Defaults are `standard` and `include`. Add
`--project NAME` to `show`, `set`, `unset` or `history` to resolve an accepted
project through the read-only catalog; use global `--db-path` for isolated state.
Project overrides win over global values, then built-in defaults. `unset KEY`
removes the selected scope's override and restores inheritance; it takes the
same `--expected-head` and `--actor` arguments. Setting an identical stored value
or unsetting a missing override is a no-op after the head check. `history` shows
every retained revision, its local actor label, timestamp and previous hash.
Labels and hash links do not authenticate a person or prevent the file owner
from replacing history. No preference is inferred from chats or model output.

Opt in to these preferences for a single read-only question:

```sh
python -m freya.reasoning_cli --db-path /absolute/local/state.sqlite3 \
  --vault-root /absolute/vault UsageOS 'What was recorded?' --query PostgreSQL \
  --preferences-dir /absolute/local/freya-preferences
```

Preview is still the default. `--ask --config MODEL_CONFIG` uses the existing
explicit provider and cost limits. The packet contains only the selected typed
values, canonical project, revision and head hash, tagged `PRESENTATION_ONLY`.
It sends no preference-store path, actor labels, history or other project scopes
to the model. Preferences are outside the citable evidence array and cannot be
used as evidence IDs. An in-flight request keeps its captured snapshot; later
changes apply to the next request. The packet hash binds that snapshot and all
evidence. Altered bindings fail before generation. Omitting `--preferences-dir`
preserves the existing packet and behavior. Missing or invalid stores fail before
provider configuration; reads never initialize them.

Response detail is a fixed wording instruction, not a guaranteed word count.
`suggestions=omit` also removes the suggestions array contents locally after full
response validation. Findings still require locally resolved citations; unknowns
and authority labels remain visible. Preferences cannot select a provider, alter
budgets, grant approval, enable tools, trigger retries or change task plans.

The private store uses a nonblocking lease and complete atomic history replacement
with file/directory fsync. A file-write failure before replacement leaves the old
history intact. A directory-fsync failure after replacement is ambiguous: inspect
the published revision before any next update. Invalid/truncated records, unsafe
permissions, links, replaced roots or busy leases fail closed without repair.
The pilot allows 32 active project scopes, 256 changes and 256000 bytes; reaching
a limit refuses the update and preserves all history. Migration/compaction remains
separate work. Lease files can be created by inspection; source vault, state
database, canonical notes and recovery records are not written.

## Validation — 3 December 2026

1339 pytest tests pass, including 65 new preference cases. They cover restart
persistence, global/project inheritance and unset, exact head checks, no-op
updates, linked history validation, malformed JSON and packet tampering, private
root/file boundaries, nonblocking leases, replaced destinations, failed atomic
publication/fsync, scope/revision limits, source/citation separation, local
suggestion omission and explicit opt-in compatibility. Eight standalone suites,
fresh constrained installation/dependency checks, all four installed CLI flows,
performance budgets and isolated release preparation pass.

The installed preference trial uses fresh processes to initialize, update and
inspect global/project settings and reject a stale revision. A reasoning preview
captures the correct head; a synthetic real OpenAI transport response preserves
citations and unknowns while omitting suggestions locally. Preference history,
source files and database fingerprints remain unchanged during reasoning, with
zero live model/network, canonical or production operations. See the
[installed trial](/Users/yoboxo/freya_backups/durable_preferences_20261203/installed-preferences.json)
and [validation record](/Users/yoboxo/freya_backups/durable_preferences_20261203/validation.json).
OpenCode review returned quota HTTP 429; local diff review and verified Git
fallback apply. Production was not activated. Child retry/replacement policy and
automatic restart execution remain open milestone-3 work.
