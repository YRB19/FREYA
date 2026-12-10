# New-project second brain workflow

Implementation plan recorded before code, 11 December 2026.

This is the next product milestone: start a project, code alongside FREYA, ask
source-linked design questions, retain explicit project notes and keep useful
documentation current. Demonstrate this on a real project before claiming an
independent second brain or unattended documentation maintenance.

## First slice

Provide a separate CLI session for one explicitly selected project folder,
including repositories outside the current vault. Store private session metadata,
bounded immutable source snapshots, operator notes, advice and documentation
drafts in an explicitly selected private workspace outside the project, production
vault and production data. Do not open production SQLite, register projects,
change canonical write scopes, activate services or execute project code.

Implement initialization, fresh context refresh/status, bounded foreground watch,
explicit operator notes, question preview/optional OpenAI advice, offline or
model-assisted documentation drafts, and independent draft freshness verification.
Questions select bounded source excerpts automatically; retain exact relative
paths, source hashes and line ranges. No literal retrieval query is required.
Use the existing structured reasoning client, citation validation and explicit
model/token/cost/timeout configuration. Only explicit `--ask` may construct a
provider client; source changes during a call withhold the answer as stale.
Model opinions and operator notes never establish implementation facts.

Read only supported bounded UTF-8 text. Skip hidden/generated/dependency paths,
metadata, secret filenames/content, binary/unsupported/oversized files, symlinks
and hardlinks. Use confined descriptor reads and pin project/workspace identities.
Report exclusions, coverage and byte/file/history limits. Refuse scan overflow or
unsafe/invalid private records without publishing a misleading fresh snapshot.
Snapshots describe bounded observations, not an atomic whole-codebase model.
Keep unchanged refreshes write-free; retain history and source changes/deletions.
Workspace leases coordinate FREYA writers. No claim of protection against a
same-user adversary or uncooperative source editors is made.

Watch is an explicitly started, finite foreground process, with bounded polling
and no model calls. Advice stays opt-in with no tools or action authority.
Documentation drafts stay in private storage, carry source bindings and distinguish
observed text, supplied notes, model suggestions and unknowns. Verify against a
fresh scan; no draft is applied to project files. Any future application workflow
needs an exact diff, fresh source checks and separately integrated write scope.

## Validation and publication

Exercise a disposable new project from an empty folder through code additions,
notes, refresh/watch, advice with a closed synthetic transport, documentation
draft and stale-draft refusal after a code edit. Check deletion, restart, unchanged
cache reuse, no-evidence behavior, model citation failures, source change during
reasoning, scan/path/secret limits, record corruption and interrupted/concurrent
private publication. Add an installed outside-checkout trial to CI. Run the full
suite, eight standalone suites, installed flows, fresh constrained installation,
processing/controller checks and isolated release preparation. Preserve production
source/canonical/recovery/database evidence over a clearly measured validation
window; record unrelated later activity separately without restoring data.

Attempt OpenCode review/commit/push; record quota/unavailability and use the
roadmap's local-review and directly verified Git fallback when needed. Keep the
change granular and monitor all ten hosted jobs. Do not onboard an actual user
project or enable a production service during implementation.

## Later stages of this milestone

1. Run this workflow alongside the operator on a selected real project; evaluate
   context usefulness, advice quality, missed changes and documentation usefulness.
2. Add inspected documentation application with explicit source/write ownership,
   then demonstrate a complete useful edit and verification while preserving code.
3. Add a convenient conversational interface and reviewed proactive suggestions;
   evaluate longer sessions and restart behavior before unattended operation.
4. Expand supported code/repository tools, semantic context and larger projects
   using measured budgets. Broader laptop/web/app automation remains subsequent
   work toward the original personal-agent target.
