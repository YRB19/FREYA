# Source ownership and extraction eligibility review

Plan recorded before source inspection, 10 December 2026.

Review the seven distinct missing-snapshot files from the
[read-only shadow evaluation](shadow-evaluation.md), plus its two legacy Finder
metadata records and oversized PDF. Read the production database only through
SQLite read-only access. Inspect bounded, confined source bytes without executing
source code or importing/reprocessing evidence. Retain redacted diagnostics and
database/source/canonical fingerprints in private evidence outside the vault.

Distinguish suggested ownership from accepted registration, parser eligibility
from evidence authority, and absent snapshots from changed files. Explain each
cross-project inventory appearance and define the desired metadata/PDF display.
Record existing implementation gaps without changing production registration,
ingestion, caches, review decisions, services or canonical content. Ownership
recommendations in this report do not accept a source association.

## Findings

All seven files are present, valid UTF-8, below the existing 500000-byte source
limit, and match their recorded discovery hashes. All seven still have
`entity_status: AMBIGUOUS`, no accepted source binding, no extraction version or
snapshot, and no cached facts or review candidates. The current pure resolver
reproduces their cached candidate sets. In `pipeline._handle_file`, ambiguous
resolution returns before `_run_extraction`; retrying extraction under the same
catalog will not resolve ownership. No extraction was attempted by this review.

The four FREYA files concern the November 16 audit, the two ProfileOS files
concern a GitHub profile, and the FMDS file is an insurance-system planning draft.
These are suggested owners based on paths and content. FREYA, ProfileOS and FMDS
are absent from the built-in catalog, and this database contains zero accepted
project configurations. None of the seven establishes ownership by UsageOS,
ResearchOS or StudioOS.

Paths below are relative to the configured source vault,
`/Users/yoboxo/Developer/Developer`. Parser eligibility describes existing code,
not permission to ingest or proof that extraction will produce useful claims.

| Source | Bytes | Trial inventories | Suggested owner and extraction disposition |
| --- | ---: | --- | --- |
| `ChatGPT Data/FREYA/2026-11-16-project-review.md` | 11494 | UsageOS | FREYA audit document. Supported prose parser, but explicitly `source_type: ai_review`, dated November 16 and marked recommendations pending implementation. Review-only historical findings; fixture references do not establish UsageOS state. |
| `ChatGPT Data/FREYA/evidence/isolated-tests.txt` | 19054 | UsageOS, ResearchOS, StudioOS | FREYA historical test transcript. Classified as documentation and readable by the prose parser, but PASS lines and failure traces describe test fixtures. Retain as audit evidence; do not treat them as current implementation claims for the named projects. |
| `ChatGPT Data/FREYA/evidence/reproduce_findings.py` | 3737 | UsageOS | FREYA reproducer. Supported code parser; imports and fixture strings describe the reproducer rather than deployed project behavior. Do not execute it during this review or promote its fixtures into project facts. |
| `ChatGPT Data/FREYA/evidence/reproductions.json` | 1202 | UsageOS | FREYA historical result artifact. Valid JSON, classified `unknown`; no generic JSON fact parser exists. Keep as linked audit evidence. Registration alone would not make it extractable. |
| `Claude Data/ProfileOS/Claude-GitHub README draft-20261116-1143.md` | 88934 | UsageOS, ResearchOS | ProfileOS chat export about a GitHub profile. Supported Markdown prose, with exported User/Assistant headings and embedded drafts/examples. Keep transcript authorship unverified and require speaker/acceptance review. |
| `Claude Data/ProfileOS/Improve GitHub Profile.md` | 283764 | UsageOS, ResearchOS | ProfileOS chat export, despite its Claude-folder location: the text uses You/ChatGPT labels. Portfolio comparisons and repository links explain the project mentions. Supported prose; folder/provider labels do not authenticate authors or prove implementation. |
| `Insurance/FMDS_MVP_Architecture_and_Plan.md` | 80534 | UsageOS | FMDS insurance planning document, version 0.5 dated October 6, explicitly planning only. Supported specification parser. Mentions of `usageos-postgres` concern proposed shared infrastructure, not document ownership. Hold ingestion until ownership and mixed planning/decision provenance are reviewed. |

The inventory overlap is exactly **7 UsageOS + 3 ResearchOS + 1 StudioOS = 11
entries from seven files**. `isolated-tests.txt` supplies the StudioOS appearance;
it and both ProfileOS exports supply the three ResearchOS appearances. Incidental
mentions remain discovery candidates. No broad multi-project association or
content-alias rule change is justified by these observations.

The export-path authorship guard already keeps claims from the six files under
`ChatGPT Data`/`Claude Data` review-only, even after an ownership association.
This also applies to the FREYA code and test artifacts. The FMDS document is
outside those paths: its internal decision log does not independently authenticate
the attributed user decisions, and the existing prose parser is not a general
document-level planning/provenance validator. Ownership acceptance alone would
not settle that evidence issue.

## Legacy Finder metadata and PDF presentation

Both ResearchOS `.DS_Store` files are 6148-byte Finder metadata, with matching
discovery/extracted hashes, extractor version 3 and empty fact/candidate payloads.
The classifier lists `.DS_Store` in `IGNORE_FILE_SUFFIXES`, but
`Path('.DS_Store').suffix` is empty and suffixes are lowercased. The intended noise
rule therefore never matches the actual filename. Current classification is
`unknown`, not ignored. Path ownership resolves to ResearchOS, which explains
the empty snapshots without making them knowledge sources.

`Claude Data/ResearchOS/ResearchOS.pdf` is 525360 bytes. It also has a version-3
snapshot with no facts/candidates and is classified `unknown`. The pipeline skips
reading it above 500000 bytes; the extractor has no PDF text parser. Its cached
hash records processing, not successful PDF text extraction. Verified retrieval
correctly reports `SOURCE_TOO_LARGE`; changing the byte limit would not supply a
parser. This review hashed the PDF for preservation and did not inspect its text
or render its pages.

The following is the proposed implementation contract; these labels and runtime
changes are **not implemented by this documentation-only review**:

| Record | Desired handling | Preservation and authority |
| --- | --- | --- |
| Finder `.DS_Store`, including the two cached records | Match the exact basename as routine noise before scanning/extraction. Show legacy records explicitly as metadata excluded from evidence, with a separate eligibility reason such as `SOURCE_METADATA`. | Retain historical rows, plans and hashes. Keep raw inventory totals explainable; a metadata hash match must not imply usable evidence. Do not delete or rewrite cached history. |
| ResearchOS PDF | Show unsupported text extraction separately from `SOURCE_TOO_LARGE`, with a reason such as `UNSUPPORTED_EXTRACTION_FORMAT`. | Retain current verification bounds and the historical empty cache. A future PDF importer needs its own bounded text conversion, source mapping and review path. |
| Generic `reproductions.json` | Show unsupported fact parsing separately from missing extraction snapshot/ownership diagnostics. | Do not equate arbitrary JSON with the supported native conversation schema or grant authority through a new association. |
| Seven unbound files | Preserve `SNAPSHOT_UNAVAILABLE` and `ATTRIBUTION_UNRESOLVED` while presenting parser eligibility separately. | No disk-change claim, automatic association, cache backfill or evidence promotion. |

Freshness, parser eligibility and authorship are separate dimensions. An unsupported
format can have a matching hash; a supported document can have unresolved ownership
and no extraction snapshot. Preserve all applicable reasons rather than replacing
one with a misleading success or failure status.

## Validation and next work

The bounded inspection used `ReadOnlyStateView` (`mode=ro`, `query_only`) and one
database snapshot. Descriptor-based reads refused links inside the source vault,
required regular files, capped each read at 2000000 bytes and checked size/time
stability. That separate preservation cap did not change retrieval's 500000-byte
limit. Source text was redacted before being retained or passed to the resolver.
An audit hook confined writes to private evidence, rejected other mutation/network
operations and allowed only the exact read-only database URI. The first harness
startup refused its own evidence descriptor before any production inspection;
descriptor handling was corrected before the successful run.

Within the successful inspection window, before/after database main/WAL bytes,
**106 source files** and **three canonical notes** matched. No guard violation
occurred. SQLite SHM coordination metadata is excluded. These observations do not
claim an atomic snapshot or preservation outside that window. No model call,
source/cache/registration/review mutation, canonical execution or service
activation occurred.

Private machine-local evidence, separate from this checkout:
[validation](/Users/yoboxo/freya_backups/source_eligibility_20261210/validation.json),
[redacted source inspection](/Users/yoboxo/freya_backups/source_eligibility_20261210/inspection.json),
and [retained inspection harness](/Users/yoboxo/freya_backups/source_eligibility_20261210/review.py).
They require access to this operator's machine.

The ownership/eligibility review is complete. The subsequent
[eligibility diagnostics change](source-eligibility-diagnostics.md) implements
exact Finder-basename exclusion and separate read-only format diagnostics,
validated in fixtures and an installed read-only comparison. Production history
and source bytes remain intact. Production cache cleanup is still separate work.

The subsequent [association review](source-association-review.md) records exact,
independently inspected drafts for the four FREYA audit files and two ProfileOS
exports, with explicit canonical targets chosen by the operator. Preserve the
distinction between the FREYA audit documents and supplemental code/JSON
artifacts; do not give them broad ownership
of the mentioned projects. Keep FMDS pending provenance and planning review.
Source-association acceptance, any subsequent ingestion/re-extraction and any
evidence decisions remain separate reviewed actions. This report grants none of
them. Longer maintenance trials and milestone 4 remain open.
