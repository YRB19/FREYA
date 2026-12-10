# FREYA and ProfileOS source-association review

Plan recorded before proposal preparation, 11 December 2026.

Prepare and independently inspect two review-only manifests for the six files
identified by the [ownership review](source-eligibility-review.md). The operator
selected `Notion/FREYA/FREYA.md` and `Notion/ProfileOS/ProfileOS.md` as draft
canonical targets. Neither target exists; this review must not create either
note, register a production project or grant canonical write authority.

Use exact file scopes and no aliases. Associate the four FREYA audit files as
document files, with the reproducer and JSON explicitly identified as supplemental
artifacts in the review record. The schema has no separate artifact kind:
`document` association does not select a parser or make an artifact a fact.
Associate the two ProfileOS exports as chat files; their folder/provider labels
and role headings remain unauthenticated. Keep FMDS out of both manifests.

Read production SQLite only through `ReadOnlyStateView`; copy a consistent
snapshot into private evidence outside the vault. Run preparation/inspection
only against the copy. Preserve source, canonical, recovery and database hashes
over the measured copy/inspection window. Guard filesystem writes, connections,
credentials, network and canonical access. Recheck bounded source bytes and
paths against the earlier ownership evidence, and inspect current catalog
collisions and parser eligibility.

Independently check exact manifest keys, names, file boundaries, target paths,
source hashes, types, source roles and exclusions. Exercise proposed ownership
and catalog invalidation only in a separate disposable branch. A second proposal
prepared before a first catalog-changing acceptance must become stale there;
preparing it again is a separate operation. Do not reuse copied request IDs as
production requests. Demonstrate source-authority and new-project write-scope
boundaries with disposable fixtures, without executing archived source code.

Record acceptance effects: registering a project changes the global catalog
digest, invalidates earlier catalog-dependent plans/approvals, and can cause the
live watcher to reprocess sources. Review-only inspection authorizes none of
those production effects. Keep original evidence, immutable plans, transaction
history and recovery artifacts intact. Record findings, exact draft manifests,
private validation evidence and next steps in the checkout. Use OpenCode for
review, commit and push when available, otherwise the roadmap's recorded local
review and directly verified Git fallback. Run appropriate existing checks and
monitor CI for the published documentation/proposal change.

## Inspection result — 11 December 2026

**Ownership and structural inspection passed. Production acceptance was not
performed.** The drafts below are review artifacts, not recorded production
requests or approvals. The operator's target selection does not approve project
registration, note creation, source reprocessing or evidence decisions.

| Draft | Canonical target (absent during inspection) | Association |
| --- | --- | --- |
| [FREYA](source-associations/freya.draft.json) | `Notion/FREYA/FREYA.md` | Four document files, no aliases |
| [ProfileOS](source-associations/profileos.draft.json) | `Notion/ProfileOS/ProfileOS.md` | Two chat files, no aliases |

All paths are vault-relative, confined regular files with exact `file` scope.
There is no accepted dynamic project in the inspected production snapshot, and
neither draft collides with the built-in registry or the other draft. No tree or
repository scope is proposed. The ownership conclusion follows the earlier
source inspection: FREYA's files are audit material; ProfileOS's files concern
its GitHub profile. Incidental references to other projects do not own these
files. FMDS and unlisted FREYA/ProfileOS files stay outside these proposals.

| Exact source path | Review role | Filename eligibility | In-memory review candidates |
| --- | --- | --- | ---: |
| `ChatGPT Data/FREYA/2026-11-16-project-review.md` | Audit document | Supported | 1 |
| `ChatGPT Data/FREYA/evidence/isolated-tests.txt` | Historical test output | Supported | 73 |
| `ChatGPT Data/FREYA/evidence/reproduce_findings.py` | Supplemental reproducer | Supported source code | 0 |
| `ChatGPT Data/FREYA/evidence/reproductions.json` | Supplemental results | Unsupported generic JSON | 0 |
| `Claude Data/ProfileOS/Claude-GitHub README draft-20261116-1143.md` | Chat export | Supported | 36 |
| `Claude Data/ProfileOS/Improve GitHub Profile.md` | Chat export | Supported | 130 |

All six bounded UTF-8 reads matched their earlier discovery hashes. Current
production resolution remains ambiguous and extraction snapshots remain
unavailable. In the disposable accepted catalog, exact bindings resolve to the
intended owners despite incidental project mentions. Child paths, suffixed
filenames, unlisted neighbors and the FMDS draft receive no binding.

Pure extraction of redacted real source text ran only in memory: **zero facts
and zero relationships** across all six. FREYA candidates retain
`UNVERIFIED_TRANSCRIPT_AUTHORSHIP`; ProfileOS candidates retain
`REGISTERED_CHAT_REQUIRES_SPEAKER_REVIEW`. Provider/folder labels and role headings
are not authenticated speaker evidence. Association kind does not change parser
support: the generic JSON remains `UNSUPPORTED_EXTRACTION_FORMAT`, and the
reproducer was read as text, never executed. Counts describe this local parser
trial, not accepted decisions, current implementation facts or executed tests.

The service accepts absent Markdown canonical targets without creating them.
Separate synthetic fixtures registered these same manifests in a temporary
vault, ingested synthetic prose and clarified one candidate per project. Each
derived APPEND still failed acceptance with
`PROJECT_WRITE_SCOPE_NOT_INTEGRATED`; no relationship or canonical target was
created. Registration does not integrate a new enforcer write scope.

## Acceptance effects inspected privately

Preparation added two requests only to `prepared.sqlite3`; every non-request
table remained unchanged and no decision was recorded there. Both inspections
were fresh against that copied catalog. The draft schema and onboarding request
bind configuration and catalog, **not source bytes**. Source SHA-256 values are
retained separately in the private inspection evidence; a later production
review must recheck them, source paths, targets and manifests. A fresh request
alone does not establish unchanged source content.

A separate `simulation.sqlite3` branch accepted FREYA, refused the now-stale
ProfileOS request, then prepared and accepted a fresh ProfileOS request. Those
are disposable decisions only. Never reuse copied request identifiers in the
production workflow. All 392 historical plan JSON payloads remained byte-for-byte
intact; all 392 failed the current-catalog check after simulated registration.
Existing reviews/approvals must be checked again against the changed catalog.

Read-only context over the two private databases exposed the wider retrieval
consequence, without reading source bytes or reprocessing anything:

| Project | Inventory before → simulated after | Literal project-name search before → after |
| --- | ---: | ---: |
| UsageOS | 18 → 12 | 16 → 0 |
| ResearchOS | 85 → 82 | 2 → 0 |
| StudioOS | 7 → 6 | 3 → 0 |
| FREYA | Not registered → 4 | Not registered → 0 |
| ProfileOS | Not registered → 2 | Not registered → 0 |

The exact associations remove incidental cross-project inventory appearances.
Every simulated inventory row has `CATALOG_CHANGED`: the global catalog digest
also invalidates caches for unaffected projects. Registration alone does not
refresh extracted evidence. Hash verification was not requested in this context
comparison (`NOT_CHECKED`). These counts are a counterfactual snapshot, not a
production result or a promise about a concurrently running watcher. The live
watcher can respond to catalog changes by reprocessing sources, generating new
plans and updating extraction/graph state; registration therefore needs a
coordinated, bounded reprocessing review before production acceptance.

## Preservation and validation

Over the successful copy/inspection/simulation window, before/after hashes
matched production database main/WAL bytes, **106 source files**, **three
canonical notes** and **3117 recovery files**. Both selected targets remained
absent. SQLite SHM coordination metadata is excluded. This is a measured window,
not a global atomic snapshot or a preservation claim beyond that window.

One production SQLite connection used `ReadOnlyStateView` in read-only mode;
mutable stores were confined to private copies. Guards refused writes outside
private evidence, unexpected SQLite connections, network/process access,
canonical-adapter construction and credential loading. No forbidden operation
occurred. No production request, registration, ingestion, cache rewrite,
canonical execution, recovery operation, model call or service activation was
performed. The live daemon remains unchanged.

All **2674 pytest tests and eight standalone suites pass**. The retained
machine-local evidence is outside the checkout and requires this operator's
machine:

- [Preservation result](/Users/yoboxo/freya_backups/source_association_review_20261211/validation.json)
  and [inspection harness](/Users/yoboxo/freya_backups/source_association_review_20261211/association_trial.py).
- [Source hashes and eligibility](/Users/yoboxo/freya_backups/source_association_review_20261211/source-inspection.json)
  and [private preparation result](/Users/yoboxo/freya_backups/source_association_review_20261211/prepared-copy-validation.json).
- [Disposable acceptance simulation](/Users/yoboxo/freya_backups/source_association_review_20261211/simulation.json),
  [context comparison](/Users/yoboxo/freya_backups/source_association_review_20261211/counterfactual-context.json)
  and [synthetic authority result](/Users/yoboxo/freya_backups/source_association_review_20261211/authority-fixture.json).

OpenCode review returned `provider.quota` (HTTP 429) before producing a review.
The roadmap fallback is a recorded local diff review followed by directly
verified Git publication. Local review checks exact paths/scopes against the
independent inspection, distinguishes review-only requests from disposable
acceptances, and verifies authority, catalog invalidation and preservation claims
against the retained evidence. No runtime change is included. Publication and
hosted CI results are recorded separately in the
[final validation record](/Users/yoboxo/freya_backups/source_association_review_20261211/final-validation.json).

An initial harness launch failed before inspection because its `inspect.py`
filename shadowed Python's standard library; it was renamed before the guarded
successful run. The failed launch is retained separately in private evidence.

Next: review the production registration sequence and bounded reprocessing plan,
including global cache/plan invalidation and preparing the second request only
after the first accepted catalog change. Recheck exact source hashes and inspect
fresh production requests before any separate acceptance decision. No production
acceptance is authorized by this report. FMDS provenance/planning review, cache
cleanup, longer maintenance trials and milestone 4 remain open.
