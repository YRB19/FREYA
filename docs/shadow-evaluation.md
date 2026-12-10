# Read-only existing-project evaluation

Plan recorded before the diagnostics change, 10 December 2026.

Observe UsageOS, ResearchOS and StudioOS through the installed read-only context
API for five real minutes, in eleven samples thirty seconds apart. Verify source
hashes for overview and literal project-name search. Retain sanitized observations
and exact database main/WAL, source and three canonical-note fingerprints outside
the vault. Exercise observer guards against disposable fixtures before running.
Do not load credentials, call a model, accept reviews, refresh extraction, edit
source documents, activate services or invoke canonical execution. This is a
shadow baseline, not an unattended project-maintenance trial.

Preflight found that missing extraction snapshots receive `SOURCE_CHANGED` even
though no prior extracted bytes exist for comparison. Correct verification to
report `SNAPSHOT_UNAVAILABLE` for a missing extracted hash, without probing the
source. Keep cached-evidence exclusion, ordinary hash-match/change detection and
all existing byte budgets in force. Test absent snapshots, bounded verification
behavior, independent missing/changed source results and CLI output. Preserve
production data; validate the change in fixtures and a separate read-only probe.
Review the exact diff with OpenCode and use the roadmap's verified Git fallback
if unavailable. Complete appropriate local checks and the ten-job CI matrix.

## Observed baseline

The installed version at `61fb1db` completed eleven samples over **300.304 seconds**:
33 successful project observations, with stable search hashes throughout. Eight
guard checks against disposable fixtures verified refusal of writes, network,
credential loading, mutable-store/canonical-adapter construction and unapproved
database connections. No guard violation occurred during observation.

The database main/WAL bytes, **106 distinct source files** and **three canonical
notes** retained their hashes; source identities and basic modes also matched.
SQLite SHM coordination metadata is excluded from these claims. No production
source/cache/review change, model call, credential use or service activation took
place. Overview-plus-search function timings were p50 19.210 ms, p95 44.493 ms and
maximum 46.801 ms on this local workload; process startup is excluded, and these
are not latency guarantees.

A later audit records file discovery/classification and a reconciliation pass at
09:09:22–23 UTC, after the measured window ended at 09:09:03 UTC. Later database
hashes differ; the 106 source files and three canonical notes still match. Those
post-window observations are retained separately. The live database was not
restored, and this report makes no unchanged-byte claim outside its stated windows.

| Project | Inventory entries | Matching source hashes | Missing snapshots | Oversized sources | Literal project-name hits |
| --- | ---: | ---: | ---: | ---: | ---: |
| UsageOS | 18 | 11 | 7 | 0 | 16 |
| ResearchOS | 85 | 81 | 3 | 1 | 2 |
| StudioOS | 7 | 6 | 1 | 0 | 3 |

The 110 inventory entries include overlapping unresolved mentions: the eleven
missing-snapshot entries represent **seven distinct files**, not eleven observed
disk edits. All seven lack an extracted hash and have unresolved
attribution. Two cached Finder `.DS_Store` records are included in ResearchOS's
inventory and matching-hash count. Its 525360-byte PDF exceeds the unchanged
500000-byte source verification limit. NetOS is not registered in this database
and was not added for the trial. No explicit source associations are accepted for
these three built-in projects.

The three literal queries returned 20 review candidates and one historical-state
fact. These are query observations, not a complete semantic recall audit or proof
of implementation. All 110 inventory entries remain `NEEDS_REVIEW`. Canonical
hash preservation does not approve plans, authenticate export roles or establish
current project facts. This trial passes read-only observation checks while
project readiness remains **NOT_ESTABLISHED**.

## Diagnostic correction

Verified context now emits `SNAPSHOT_UNAVAILABLE` when the extracted hash is null
or empty. It does not open that source or spend the verification byte budget.
Evidence remains excluded; an actual changed hash still emits `SOURCE_CHANGED`.
A separately installed read-only before/after probe across the same projects
confirmed identical evidence-result hashes and search totals, unchanged database
main/WAL bytes, and the expected diagnostic-only transition in all eleven entries.
The baseline observations retain the original label; no history is rewritten.

All **2644 pytest tests** pass, including seven new diagnostic regressions.
The constrained fresh installation, eight standalone suites, seven installed
flows, 20-cycle controller evaluation, processing budgets and isolated release
preparation also pass. Publication and CI results are recorded in the validation
artifact linked below.

The following evidence links refer to this operator's private, machine-local
backup. They require access to that machine and are separate from the checkout.

Evidence: [trial and validation records](/Users/yoboxo/freya_backups/read_only_shadow_20261210/validation.json),
[original trial](/Users/yoboxo/freya_backups/read_only_shadow_20261210/trial.json),
and [installed correction probe](/Users/yoboxo/freya_backups/read_only_shadow_20261210/corrected-probe.json).

The subsequent [source ownership and extraction eligibility
review](source-eligibility-review.md) records all seven files and defines proposed
legacy metadata/PDF presentation. The subsequent [diagnostics
change](source-eligibility-diagnostics.md) implements format eligibility and exact
Finder noise matching. Keep production registration, ingestion and review
decisions unchanged until explicitly reviewed.
Document writes, execution reliability and a longer unattended trial remain open.
