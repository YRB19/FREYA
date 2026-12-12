# Cited documentation and design context

Implementation plan recorded before runtime changes, 12 December 2026.

The preceding NetOS advice trial found an over-specific path claim, generic
suggestions, missing GET-handler context for a design question and an inventory
instead of useful documentation. Address these gaps without registering projects,
changing production data, editing NetOS, applying documentation or activating a
service. Keep existing source, packet, history, cost and time ceilings.

## Changes

1. Version the excerpt strategy. New packets filter a bounded set of answer-format
   instructions from lexical retrieval, preserving explicit filenames and domain
   terms such as tests. Keep the old strategy for validating retained packets;
   do not rewrite old snapshots, advice or drafts. Check the failed design question
   on its retained source snapshot and on fresh read-only NetOS context.
2. Strengthen reasoning instructions: every factual clause must be supported by
   its own attached evidence IDs. Opaque helper names do not establish returned
   path shapes or runtime behavior. Requested opinions should name a concrete,
   prioritized improvement, its evidence and tradeoff; admit missing context.
3. Give model-assisted `draft-doc` a separate, packet-bound documentation response
   contract. Request short prose sections describing purpose, architecture, data
   flow, setup, boundaries or open decisions only where supported. Each paragraph
   and proposed improvement cites evidence IDs and supplies an exact supporting
   quote for each cited item. Proposals also carry priority and tradeoff. Validate
   shape, membership, quote equality and byte/count ceilings locally. Invalid
   support withholds the whole answer using a fixed diagnostic, without partial
   advice/draft publication or automatic retry. Exact quote checks are not an
   entailment or truth proof.
4. Render private review-only prose before a source-manifest appendix, with locally
   constructed citation references and an inspectable quote appendix. Label the
   supplied session purpose as session context. Keep unknowns and unaccepted
   proposals separate. Preserve offline drafting without a model, source/note
   freshness checks, legacy advice reuse and historical draft verification.

Keep the documentation retrieval question short; answer-format instructions live
in the separate documentation prompt, where they cannot crowd source selection.
OpenCode review also identified model-authored Markdown fences hiding citations;
escape block markers and trim leading indentation before rendering prose.

## Validation and evaluation

Cover valid cited prose/proposals, invented IDs/quotes, omitted support, malformed
or oversized output, injection-shaped prose, secret output, stale in-flight source
and legacy packet/draft compatibility. Exercise the real installed CLI with a
closed synthetic transport, including quote refusal without private publication.
Check exact citations and bounded retrieval independently, including explicit test
filenames and the original design question. Run the full suite, eight standalone
suites, seven installed workflows, constrained fresh installation, performance/
controller budgets and isolated release preparation. Keep production reads/writes
and NetOS access denied to validation children; hash protected data through the
separate read-only preservation helper over measured windows.

After offline validation, create a new private NetOS trial; never resume/replay the
previous stopped live trial. Use the already selected source scope, the operator's
read-only credential source and explicit locally verified OpenAI configuration.
Make at most three fresh requests: design opinion, documentation, and missing-
context evaluation, each capped at $0.005 with zero retries (total at most $0.015).
Use the reviewed layered write/read/network guards; keep the offline launcher
network-disabled. Stop the trial at any failure or stale answer; no automatic
replacement request. Record model/provider validation failures separately from
independent quality judgments. Keep NetOS and production manifests, concurrent
changes, original outputs and unaccepted review notes without restoration.

Independently assess each finding/paragraph against its own references and quotes,
opinion specificity/tradeoffs and whether documentation teaches a supported cross-
file story. Model acceptance or quote membership alone cannot pass usefulness.
Report partial/failed criteria candidly. Useful feature-change observation,
reviewed application and conversational/proactive operation stay open until
separately demonstrated. Request OpenCode review, commit and normal publication
after validation; use only the documented fallback if unavailable. Verify remote
bytes and all ten hosted CI jobs. No production deployment is part of this slice.

## Implementation and bounded trial — 12 December 2026

The repair is implemented: versioned instruction-filtered retrieval, a short
documentation query, stronger per-finding support instructions, a separately
bound prose/quote contract, whole-answer `INVALID_SUPPORT` refusal and locally
rendered references before the source manifest. Markdown fences and indentation
cannot hide those references. Exact quote checks remain membership checks, not
factual entailment. Retained v1 strategy packets and generic advice remain usable
without rewriting history.

All **2826 tests** pass, including **148 second-brain cases**; the combined
reasoning/brain selection passes **204 tests**. The 25 required validation steps
include constrained installation, eight standalone suites, seven installed
workflows, measured processing/controller budgets and an isolated release with
no activation. Installed brain validation exercises 22 CLI operations / 44 guard
self-checks and eight synthetic HTTP requests, with zero live requests. Final
checkout, installed runtime and isolated release hashes match for all five
affected runtime modules. OpenCode found a fence-rendering defect; the fix and
follow-up retrieval/rendering changes received a no-blocker review.

On the retained original design snapshot, v1 omits the GET handler and v2 selects
both routing and GET code. The new read-only NetOS trial observes 21 supported
files, independently checks 66 question-preview excerpts and completes six
offline polls without changes. A final-runtime recheck matches 22 additional
design/documentation excerpts, verifies the private offline draft and unchanged
restart, and reads one copied historical advice packet without changing original
or copied history bytes/mtimes.

The **fresh live trial stops on its first design call**: the completed answer
fails local citation membership (`INVALID_CITATION`) and is withheld without an
advice record or replacement request. Two HTTP requests (count + response) cost
an estimated **$0.000968**; all 11 guard self-checks pass with zero unexpected
violations. Documentation and missing-context calls are **not attempted**. Their
live usefulness, quote quality and factual support remain unevaluated; synthetic
format validation cannot substitute for those criteria. The milestone stays open.

Final validation, final offline checks and live-window production hashes match
separately. An earlier validation interval records changed database bytes with
matching protected source/canonical/recovery hashes, without attribution or
restoration. Live NetOS manifests match 97,094 entries / 1,682,577,424 hashed bytes,
with no unstable/unreadable files. The credential is read only into memory; an
exact-value check finds no persistence in 138 top-level/session evidence files.
No NetOS file writes, project code/test execution, production connection,
registration, canonical application or service activation occurred.

Next investigate packet-bound citation-ID generation reliability before a
separately bounded fresh evaluation. Do not replay either stopped live trial.
Useful live documentation/opinions, feature-change observation, reviewed
application and conversational/proactive operation remain open.

Private evidence: [final validation](/Users/yoboxo/freya_backups/brain_documentation_20261212T115701Z/final-validation.json),
[retained selection comparison](/Users/yoboxo/freya_backups/brain_documentation_20261212T115701Z/retained-design-selection.json),
[final offline checks](/Users/yoboxo/freya_backups/brain_documentation_20261212T115701Z/final-offline-checks.json),
[live report](/Users/yoboxo/freya_backups/brain_documentation_20261212T115701Z/live-report.json)
and [OpenCode reviews](/Users/yoboxo/freya_backups/brain_documentation_20261212T115701Z/opencode-review-summaries.json).
