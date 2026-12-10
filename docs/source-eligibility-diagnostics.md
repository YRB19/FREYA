# Source eligibility diagnostics

Plan recorded before implementation, 10 December 2026.

Fix exact `.DS_Store` basename classification so the pipeline refuses Finder
metadata before content scanning, entity resolution or extraction. Keep lookalike
filenames eligible under their ordinary rules. Add deterministic, path-based
extraction-format diagnostics to read-only context overview and search. Use
current filename rules rather than trusting legacy cached classifications.

Keep raw inventory rows, counts, recorded status, cache payloads, plans and review
history intact. Exclude metadata, currently ignored paths and unsupported formats
from all evidence kinds, even if a legacy cache contains claims. Report parser
eligibility independently from freshness, attribution and authority: PDF and
generic JSON have no supported fact parser; `.freya-chat.json` keeps its existing
structured-conversation validation. A supported filename does not validate its
bytes or approve its claims. Preserve missing-snapshot diagnostics, source hash
checks and byte budgets; do not refresh extraction or raise limits.

Cover exact names and lookalikes, pipeline refusal before scanning, legacy cached
claims, forged cached classification, PDF size/hash behavior, generic/native JSON,
missing snapshots, pagination/counts, CLI output and database write refusal.
Run the full existing suite, eight standalone suites, constrained fresh install,
installed flows, controller evaluation, processing budgets and isolated release
preparation. Compare a separately installed version with the installed baseline
against the three existing project inventories under read-only guards. Retain
database main/WAL, source/canonical and recovery fingerprints in private evidence
outside the vault, with bounded observation windows and no unchanged-byte claim
across unrelated later activity. Make no production registration, ingestion,
cache/review change, FREYA model request, canonical operation or service activation.

Use OpenCode to review the final diff, resolve findings, then commit and push only
the validated change. Monitor hosted CI and retain any runner failures separately
from successful retries. Source association proposals, PDF import, general JSON
parsing, cache cleanup and longer unattended trials remain separate work.

## Implemented behavior

The classifier uses exact basename membership for Finder metadata. New pipeline
processing records it as `IGNORED`/`generated_or_binary` and returns before secret
scanning, source-text reading, entity resolution or extraction. The watcher may
still hash it for discovery; this change makes no no-read claim for discovery.
Names such as `.DS_Store.md`, `.ds_store` and `backup.DS_Store` retain their ordinary
classification. Existing production rows are not reprocessed by this rollout.

Context inventory reports `extraction_eligibility` using current path rules,
ignoring a legacy row's cached classification. `SOURCE_METADATA`, `SOURCE_IGNORED`
and `UNSUPPORTED_EXTRACTION_FORMAT` add exclusion reasons; `SUPPORTED_FORMAT`
means only that a parser exists for the filename. Native conversation JSON keeps
its separate parser/schema/cache requirements. Every evidence kind passes through
the same exclusions, including recorded operator statements. Overview still shows
the original row, recorded status, latest plan and review history.

Hash verification is unchanged, including reads and byte charges for excluded
records. Metadata can match its old hash while remaining ineligible. A PDF can
be both unsupported and oversized. An unextracted JSON file can be unsupported,
unattributed and `SNAPSHOT_UNAVAILABLE`; it is not opened for verification. No
extractor version bump, schema migration, cache rewrite, source association or new
parsing capability is introduced. Other ingestion paths retain their existing
unknown-format behavior; these format exclusions apply to context retrieval.

## Validation

All **2674 pytest tests** pass, including 30 new eligibility regressions. The
eight standalone suites, constrained fresh install and dependency check, default
doctor, six installed smoke flows, 20-cycle controller evaluation, processing
budgets and isolated release preparation pass. The installed controller is a
separate seventh flow. Initial fixture failures used an unsupported store context
manager; explicit closure corrected the fixture before the successful full run.

OpenCode review returned `provider.quota` (HTTP 429) before reviewing the diff.
The roadmap's fallback is a recorded local review and directly verified Git
publication. Local review checked exact filename matching, pre-extraction refusal,
current-path classification, all-kind cache exclusion, native conversation gates,
unchanged verification budgets, additive diagnostics and preservation of database
history; no actionable defect remained. Publication/check results are retained in
the private validation evidence below. OpenCode did not complete this review.

### Installed read-only comparison

A constrained fresh installation was compared with the installed baseline across
UsageOS, ResearchOS and StudioOS. All source rows, original issues, cached status,
freshness and exact search-result payloads were preserved. The only overview
changes are the eligibility field and additive exclusion reasons.

| Project | Inventory rows | Literal-query results | Metadata exclusions | Unsupported-format exclusions |
| --- | ---: | ---: | ---: | ---: |
| UsageOS | 18 | 16 | 0 | 1 |
| ResearchOS | 85 | 2 | 2 | 45 |
| StudioOS | 7 | 3 | 0 | 1 |

The broader format rules expose 47 unsupported-format records across these
inventories, not just the oversized PDF singled out by the earlier trial. These
include PDFs, generic JSON and ZIPs. Their previous empty caches did not supply
search hits; excluding them preserves this trial's exact result payloads.
This does not prove that arbitrary historical caches contain no claims: fixture
regressions separately demonstrate exclusion of misleading populated caches.

Before/after checks within this comparison window matched database main/WAL
bytes, **106 sources**, **three canonical notes** and **3117 recovery files**.
Each installed observer used six read-only database connections. Guards refused
filesystem writes, network, unexpected database connections, mutable-store and
canonical-adapter construction, and credential loading. No forbidden operation
occurred. Source and recovery hashing were bounded; SQLite SHM metadata is
excluded. These observations are not a global atomic snapshot or an unchanged
database claim beyond the measured window.

Private machine-local evidence, separate from the checkout:
[installed comparison](/Users/yoboxo/freya_backups/source_eligibility_fix_20261210/installed-probe.json)
and [retained observer](/Users/yoboxo/freya_backups/source_eligibility_fix_20261210/probe.py).
The [final validation record](/Users/yoboxo/freya_backups/source_eligibility_fix_20261210/final-validation.json)
records local checks, publication and hosted CI separately.
These require access to this operator's machine. Production was not ingested,
registered, reprocessed, edited, restored or activated. The live daemon remains
unchanged; the corrected code is available in the checkout and fresh installation.

The subsequent [association review](source-association-review.md) records
independently inspected FREYA/ProfileOS drafts and their catalog effects.
FMDS remains pending provenance and planning review. No production source
association or cache-cleanup decision is made by these diagnostics.
