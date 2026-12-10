# Source-linked project context

FREYA can retrieve a project's cached document claims, structured chat blocks,
review candidates and recorded operator statements together. This is a
deterministic CLI, with no model or MCP calls. SQLite enforces read-only access;
the commands do not instantiate the migrating state store, import files, record
decisions, or write notes.

Run from the FREYA checkout using the supported Python environment:

```sh
python -m freya.context_cli overview UsageOS
python -m freya.context_cli search UsageOS PostgreSQL
python -m freya.context_cli search UsageOS PostgreSQL --kind operator_statement
python -m freya.context_cli search UsageOS PostgreSQL --kind chat --verify-sources
```

Both commands accept `--limit 1..200` (default 50) and `--offset` (default 0).
Global `--db-path` and `--vault-root` precede the command; defaults match the
existing local service. A missing database fails without creating one. Project
names are case insensitive and must be built-in or explicitly accepted through
[project onboarding](project-onboarding.md). Aliases do not change ownership.

`overview` lists processed source records, their extraction/cache issues,
registered source roots (including roots without processed files), and the latest
plan and its latest recorded review decision. It does not read canonical notes or
infer that a recorded ACCEPT is still valid or that anything was applied.
`total_sources` and status counts cover the entire matching inventory, while
source details and optional hash checks cover the requested page.

`search` performs a literal, case insensitive substring match in cached evidence
text, not SQL patterns, semantic search or arbitrary full-text file search. It
returns the exact total and a stable ordered page, plus excluded source paths and
reasons. Unrecognized prose has no extracted evidence and will not match. Native
chat text is available block by block. Four `--kind` filters are available:

| Kind | Meaning |
| --- | --- |
| `fact` | An extracted source claim, preserving evidence class and temporal status. Independent source observations remain searchable even when the fact ledger deduplicates them. |
| `candidate` | A claim requiring review, not an accepted decision. |
| `chat` | A redacted native conversation block with role, speaker, timestamp, reply link and block type. Export metadata remains unauthenticated. |
| `operator_statement` | The latest CLARIFY action for an original review/candidate, bound to that review's source hash and candidate membership. DISMISS/REVOKE removes it from this search. Confirmation of an eligible direct user statement is labeled separately from a typed clarification. |

Every result has an evidence ID and a citation containing vault-relative
`source_file` and exact extracted `source_hash`. Native chat citations also have a
JSON pointer such as `/messages/1/blocks/0`. Ordinary document citations carry the
cached excerpt; FREYA does not invent line numbers. Matching operates on redacted
text, and secret-shaped queries fail. Returned metadata is redacted too.

## Freshness and authority

Default `source_freshness: NOT_CHECKED` means the evidence reflects the stored
extraction, not a current disk read. Outdated extractor/catalog versions,
unresolved attribution, unavailable/failed/ignored files, inconsistent extraction
hashes, and invalid or old conversation caches are excluded from search and shown
with reasons. A current explicit source association prevents an old extraction
from leaking into its former project's results.

`--verify-sources` additionally reads confined local files and compares their
bytes to the citation hash. Changed, missing, symlinked, oversized or unchecked
sources are excluded with an explicit reason. A match means those bytes matched
when read; this is not an atomic filesystem snapshot or an execution lock. Source
records without an extracted hash report `SNAPSHOT_UNAVAILABLE`, with no disk
probe or verification-byte charge. This means there is no extraction snapshot to
compare; it establishes neither current file availability nor a disk change.
Such records remain excluded from verified evidence search.

Each overview row also reports `extraction_eligibility` from current filename
rules, independently of its cached classification and hash freshness:

| Eligibility | Meaning |
| --- | --- |
| `SUPPORTED_FORMAT` | A supported prose, code or configuration filename, or native `.freya-chat.json`. This does not validate file bytes, speaker metadata, ownership or claims. |
| `SOURCE_METADATA` | Exact `.DS_Store` basename; Finder metadata is excluded from evidence. Lookalike filenames follow their ordinary rules. |
| `SOURCE_IGNORED` | Current classifier rules ignore this path, such as a secret filename or vendor directory. |
| `UNSUPPORTED_EXTRACTION_FORMAT` | No fact parser for this filename, including PDF, generic JSON and ZIP. Native conversation JSON retains its separate cache/schema checks. |

Ineligible rows remain in overview, raw totals and recorded-status counts. Their
eligibility reason appears in `issues` and in search's `excluded_sources`; no
evidence kind can use their legacy cached claims. Historical rows, hashes, plans
and review records are not rewritten. Optional source verification retains its
existing reads and byte charges: a metadata hash can be `SOURCE_MATCH`, and a PDF
can report both `UNSUPPORTED_EXTRACTION_FORMAT` and `SOURCE_TOO_LARGE`. Missing
snapshots still report `SNAPSHOT_UNAVAILABLE` without a source probe. Format
diagnostics alone do not establish availability, change or successful extraction.

Source verification does **not** validate canonical snapshots, approval freshness, graph
state or the continuing applicability of a recorded operator statement. Review
and canonical freshness remain `NOT_CHECKED`. Use [live review status](review-workflow.md)
before any approval or APPLY. New dynamic project write scopes still need their
separate enforcer integration.

There is no automatic promotion: source claims, recorded statements, accepted
plans and committed writes remain distinct. Historical reviews of a different
source hash are not current-source evidence; use the existing review/candidate
history commands to inspect them.

## Bounds and validation

This first retrieval path uses the existing cache instead of creating a second
index that must be kept in sync. Each command permits at most 10,000 inventory
records and 1,000 project sources. Search permits 20,000 evidence items and at most
20,000 latest clarification records per source; exceeding a budget fails clearly
instead of returning an apparently complete partial answer. Only the result page
is retained in memory. Source verification reads at most 500,000 bytes per file
and 5,000,000 bytes across a command, with one probe byte per attempted read to
detect oversize. Exhausted verification has an explicit status, never a match.

Regression tests cover source locations and roles, reviewed statement retrieval
and revocation, separate plan acceptance, stale hashes/versions/catalogs, changed
or unavailable files, symlinks, cross-project isolation, deduplicated supporting
sources, redaction before matching, pagination, budgets, missing databases and
database-enforced write refusal. Retrieval is not yet a conversational project
controller. Provider export conversion, broader indexing/semantic retrieval and
the general project controller remain future work. A separate explicit
[OpenAI-backed question-answering CLI](project-reasoning.md) now uses this
retrieval path without granting model output approval or execution authority.
