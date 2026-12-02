# Bounded repository JSON checks

Implementation plan recorded before code, 1 December 2026.

The next milestone-2 slice adds one fixed terminal profile, `json-validate`.
An operator selects 1–25 JSON files under an explicitly accepted repository
association and inspects an immutable plan before running it. There is no shell,
arbitrary argv, project code execution, model call or canonical operation.

The plan binds the catalog, repository/file identities and hashes, Python
interpreter and fixed worker, and budgets: 64 KB per file, 256 KB total input,
32 KB combined process output, two CPU seconds and five wall seconds. The child
receives only selected bytes on stdin, a minimal environment and an inherited
exclusive task lease. It runs outside the repository. A parent deadline and
process-group cleanup complement worker resource limits and its own alarm.
This is a fixed parser contract, not a general operating-system sandbox.

FREYA independently parses the selected bytes, compares the structured worker
report, checks source/catalog freshness again and reads back `check.json`.
Invalid JSON yields a retained, verified diagnostic report and a FAILED task.
Completed success and failure replay without launching another process.
Interrupted tasks require explicit recovery; recovery removes only an exactly
owned, unchanged report. Unknown artifacts are preserved. No source is edited.
The existing version-1 brief tool contract remains compatible.

Acceptance covers registration and path boundaries, stale inputs/catalog,
interpreter binding, malformed/forged output, time/output ceilings, environment
isolation, process cleanup, concurrent leases, replay, interruption, report
ownership and installed CLI behavior. Run the full existing suite, standalone
suites and the supported Linux/macOS Python CI matrix. Review the diff, attempt
OpenCode review and record any quota blocker before verified Git fallback.
Leave the production PLAN_ONLY daemon, canonical notes and recovery history
unchanged.

## Prepare and run

[Goal preparation](task-selection.md) can also select this fixed check within an
explicit operator allowlist, preserving its existing action and recovery limits.

First [accept a repository association](project-onboarding.md) in the selected
vault. Only accepted repository trees qualify; built-in project names or indexed
files alone grant no terminal scope. Paths are explicit and vault-relative.

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-check Lumen --file Projects/Lumen/config.json \
  --file Projects/Lumen/package.json
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-REPLACE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  run task-REPLACE --expected-plan REPLACE_WITH_INSPECTED_PLAN_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks verify task-REPLACE
```

Global `--db-path` and `--vault-root` select runtime state explicitly when needed.
The workspace has the same private ownership, disjoint-root and per-task lease
requirements as [brief tasks](verified-tasks.md). `prepare-check` saves file paths,
sizes, hashes, identities and contracts, without saving JSON source values or
starting a subprocess. The exact output is determined during the run; the plan
previews the command profile, files and ceilings. Preparation uses no API key.

The fixed child command uses the running Python's resolved executable with
`-I -S -B -c` and a built-in worker. The plan binds its executable hash, version,
worker hash, flags and limits. Changing those requires a new task. The child
starts in `/`, with only `LANG=C`, `LC_ALL=C`, `TZ=UTC`, selected bytes on stdin,
stdio pipes and its task lease. It inherits no credential environment. It opens
no project file, evaluates no source code and invokes no project test hooks.
The interpreter, standard library, OS and exclusive workspace owner are trusted;
these controls do not provide a kernel filesystem/network sandbox for arbitrary
commands. External repositories outside the vault remain unsupported.

## Limits and outcomes

| Contract | Ceiling |
| --- | --- |
| Files | 1–25, explicit `.json` paths |
| Source bytes | 64,000 per file; 256,000 total per snapshot |
| Stdin envelope | 400,000 bytes including base64 and paths |
| Combined stdout/stderr | 32,000 bytes |
| Child CPU / wall time | 2 seconds / 5 seconds |
| Kill/reap confirmation | Up to 2 additional seconds; uncertain cleanup requires recovery |
| JSON structure | At most 128 nested containers and 1,000 digits per integer |
| Report / saved plan | 64,000 / 256,000 bytes |
| New-run tool calls | At most 3 source snapshots, 1 subprocess, 1 report create, 1 read-back |

Source/SQLite/interpreter hashing and local filesystem operations are bounded by
bytes, without a process-killing timeout. The five-second wall deadline covers
the subprocess phase. Long source paths can also exhaust the output ceiling;
that failure never publishes a success report. Symlinks, multiply linked files,
nonregular files, hidden components, known credential filenames and canonical
paths are refused. Repository path spelling comes from the accepted association,
avoiding a different casefold-matching tree on a case-sensitive filesystem.

The parent independently decodes original bytes with a separate decoder
invocation, comparing every path, source hash and classification with the worker.
It checks catalog, repository and source snapshots before execution, before
publishing and after owned report read-back. Reports contain only paths, hashes,
safe diagnostic codes and process metrics, without JSON values or exception
prose. No source or database is written.

UTF-8 JSON accepts standard numbers, including syntactically valid exponents
that exceed the host float range. Duplicate keys, `NaN`/`Infinity` constants,
invalid UTF-8, a UTF-8 BOM, trailing content, excessive nesting and oversized
integers fail the profile. Success establishes this parser contract only; it does
not validate a JSON schema or project behavior.

Valid files produce SUCCEEDED. Known invalid JSON produces FAILED with an owned,
independently verified `check.json` diagnostic report. Worker/transport failures
produce FAILED without a report when cleanup is confirmed. Both completed states
replay without another process; replay checks stored artifact integrity and
reports current source freshness as NOT_RECHECKED. `verify` independently checks
current sources and the report, without rewriting historical task state. The
CLI exits 2 for FAILED, including a verified diagnostic report, and exits 0 only
for a recorded SUCCEEDED run/verification.

STARTED, PROCESS_STARTED and CREATED interruptions never rerun automatically.
The inherited lease prevents another controller from acting while a worker
still holds it, even after the parent's descriptor closes. The worker has its
own alarm in addition to the parent's deadline. Once the lease is available,
explicit recovery works as for brief tasks:

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  recover task-REPLACE --expected-plan REPLACE_WITH_INSPECTED_PLAN_HASH
```

Recovery requires a recoverable state and removes only a report whose identity,
size and hash match its durable CREATED receipt, or records an absent report.
Changed/unowned reports remain for inspection; a write interrupted before its
ownership receipt is unconfirmed. A failed diagnostic report remains available
and cannot be deleted via recovery of a completed FAILED task. Recovery does not
need current sources or the original interpreter. Keep exclusive control of the
private workspace: the lease coordinates FREYA, not other same-user writers,
and checking a file then unlinking it is not atomic against an outside writer.

## Validation — 1 December 2026

**844 pytest tests and eight standalone suites pass**, including 60 new terminal
regressions. The local suite and fresh installed-package trial exercise real subprocesses,
independent result checks, success/failed replay, source/catalog invalidation,
path/identity boundaries, forged results, pipe limits, worker alarm/lease
behavior, interruption and report ownership. CI now runs the installed CLI
success and failure flows outside the checkout on all ten Linux/macOS × Python
3.10–3.14 jobs. The existing brief regressions remain covered.

Hosted ARM capacity cancelled the initial Python 3.14 macOS job before assigning
a runner; its retry also remained queued while the other nine checks passed.
Moving that entry to Intel passed, but the subsequent run lost its Python 3.10
ARM job to the same capacity failure. The ten-job matrix now uses Linux and
standard `macos-26-intel` across Python 3.10–3.14. No checks were removed.
ARM Python 3.10–3.13 passed in the preceding runs on the same application code,
and the local ARM Python 3.14 fresh-install trial passed. Restore hosted ARM
coverage once its runner pool is available. See
[GitHub's runner labels](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).

The fresh Python 3.14 installation passed dependency checks. Its installed CLI
created and verified both successful and failed diagnostic reports and replayed
both without another action. Source/database fingerprints were unchanged, with
zero model, canonical or production operations. Evidence:
[installed trial report](/Users/yoboxo/freya_backups/terminal_checks_20261201/installed_validation.json).
The eight standalone suites and isolated release preparation also pass.
OpenCode review returned `provider.quota` (HTTP 429); local diff review and normal
Git push with remote verification are the fallback. The live PLAN_ONLY service
was not redeployed. General command/service contracts, model tool selection,
cancellation and resumable work remain later roadmap items.
