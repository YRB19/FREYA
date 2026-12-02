# Verified project brief tasks

[Bounded task sequences](task-sequences.md) can now compose two or three inspected
prepared tasks in an explicit operator order, preserving their existing contracts.

The first milestone-2 controller creates a source-cited Markdown brief, checks
its exact bytes and current evidence independently, and records the result.
It runs separately from the watcher. The daemon remains PLAN_ONLY.

The supported task has three fixed tool contracts: bounded project evidence
retrieval, creation of one new brief, and independent verification. This is the
first working action/verification slice. A separate [bounded JSON terminal
profile](terminal-checks.md) now validates explicitly registered repository files;
[bounded goal selection](task-selection.md) can now choose between these two
fixed tasks. A separate [public GitHub service check](service-checks.md) now
reports one explicitly scoped workflow run attempt. General tool selection and
service writes remain future work.

## Prepare, inspect and run

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare UsageOS 'Summarize the recorded database decision.' --query PostgreSQL
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-REPLACE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  run task-REPLACE --expected-plan REPLACE_WITH_INSPECTED_PLAN_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks verify task-REPLACE
```

Use the returned task ID and full plan hash. `--db-path`, `--vault-root` and
`--task-dir` are global arguments, before the subcommand. Database and vault
paths use the [shared runtime defaults](runtime-setup.md). A task workspace is
explicitly required and must be outside the source vault, with neither root
containing the other. Its parent must already exist. A new workspace is created
with mode 0700; existing workspaces must be private and owned by the current
user. Do not place credentials in task paths or content.

Preparation reads verified, redacted project context, drafts the brief and saves
an immutable plan plus its exact artifact preview. It creates no brief. Each
plan binds the request, vault, evidence packet, tool contracts, artifact content
and hashes. `show` reports the plan, events and current recorded state without
claiming to recheck evidence. The expected hash passed to `run` binds execution
to that inspected plan. Caller-supplied metadata cannot change a saved task.

The default draft quotes source excerpts and labels their original authority.
Add `--ask --config /absolute/local/openai.json` to preparation to explicitly
draft with OpenAI instead, using the [existing credential and budget settings](project-reasoning.md).
No client/key is loaded when there is no verified evidence. The packet sent to
OpenAI is the same bounded, redacted packet used by read-only reasoning.
Preparation may call the model; running, verification and recovery never do.
There is no automatic provider fallback or model-directed tool execution.

A run performs this fixed sequence:

1. Re-fetch verified evidence and compare the complete prepared packet.
2. Create only `<task-dir>/<task-id>/brief.md`, refusing any existing entry.
3. Open it again and check its exact content, SHA-256, size and recorded identity.
4. Re-fetch evidence again and record SUCCEEDED only if it still matches.

The run and verify commands exit unsuccessfully when the recorded task is not
SUCCEEDED, even if a read-only integrity check of an interrupted output passes.

The artifact contains locally resolved file links, source hashes and native chat
JSON pointers where available. Model text never supplies the destination path
or source links. The brief remains QUOTED_SOURCE_EVIDENCE or
UNVERIFIED_MODEL_REASONING. Task success means artifact and packet checks passed;
it does not prove factual entailment, implementation, canonical freshness or
review approval. No canonical executor, MCP tool, shell, source edit or project
fact mutation is available through this controller.

## Limits and task records

The [tool contracts](../freya/task_tools.py) permit at most two evidence retrievals,
one artifact creation and one artifact verification in a new run. Evidence uses
the existing retrieval/verification budgets, with 1..50 selected items (default
20) and a 48,000-byte packet limit. Artifact content is at most 64,000 UTF-8
bytes; the complete saved plan is at most 256,000 bytes. Oversized drafts fail
before a task is persisted. Provider token, cost and timeout limits remain
explicit. Filesystem operations have no process-killing wall-clock timeout.

Task directories are private, with mode-0600 plan, event and artifact files.
Operations use confined directory descriptors, refuse symlinks and nonregular or
multiply linked files, and take an exclusive nonblocking per-task lease.
TASK_BUSY leaves the existing task alone. Plans are hash-bound; events are
appended and flushed durably, with validated sequence/state transitions. Journal
reads are capped at 64,000 bytes, with at most 64 events and 4,000 bytes per event.
Task records contain source excerpts and should stay outside version control.
They do not contain API keys. No changes to the source state database schema are
needed; all source/catalog access uses read-only SQLite connections.

Repeatedly running a successful task checks its artifact and returns the existing
result without another write or model call. It reports current evidence as
NOT_RECHECKED: the original success is historical. `verify` rechecks artifact and
current evidence without changing journal history. Source/catalog changes can
make that check fail without rewriting the earlier success.

## Failures and recovery

| State | Meaning and next action |
| --- | --- |
| PREPARED | Inspect the exact preview; run with its expected plan hash. |
| FAILED | A pre-write check failed. Inspect current evidence and prepare a new task. |
| STARTED / CREATED | A process stopped before completion. The next run records RECOVERY_REQUIRED and does not replay the write. |
| RECOVERY_REQUIRED | A write was attempted, verification failed, or a completed artifact changed. Inspect the task directory and receipt. |
| SUCCEEDED | Exact artifact and evidence checks passed at the recorded time. |
| ROLLED_BACK | Recovery removed only this task's matching artifact, or confirmed it absent. Prepare a new task to try again. |

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  recover task-REPLACE --expected-plan REPLACE_WITH_INSPECTED_PLAN_HASH
```

Recovery removes an artifact only when a durable CREATED event attests its
ownership and its identity/content still exactly match the saved plan. An absent
artifact can be recorded as rolled back. Preexisting files, externally edited or
replaced outputs and writes interrupted before ownership was recorded are
preserved for manual inspection. Successful tasks cannot be undone through
`recover`. Invalid/partial journals fail closed; inspect and preserve those
records rather than rewriting them to force completion.

Keep exclusive control of the private workspace while operating or recovering
it. The lease coordinates FREYA processes, not unrelated programs running as the
same user. Filesystem verification and removal are not an atomic compare-and-swap
against an uncooperative external writer. Recovery does not edit sources or use
the canonical enforcer's recovery history.

## Validation — 1 December 2026

**784 pytest tests and eight standalone suites pass**, including 40 new task
cases: an isolated recorded-decision → brief → source/read-back verification
flow, completed replay, stale sources/catalog, concurrent runs, path/link attacks,
collisions, corrupt tool output/journals, partial and interrupted writes, failed
success recording, recovery ownership, bounded drafts/plans and CLI behavior.
Source/database fingerprints remained unchanged by task execution. Revoking a
recorded decision also invalidates a prepared task, even when source bytes match.

A live GPT-6 Luna trial drafted and created a 2,285-byte brief, independently
verified bytes and source hashes, recorded success, and replayed without another
write. The model request used 840 input / 246 output tokens in 7.248 seconds,
estimated at $0.000207 against a $0.02 command ceiling. The action/verification
sequence took about 8 ms locally. The synthetic source and database were
unchanged, with zero canonical or production operations. Credentials were used
only in that test process.

Evidence: [live trial report](/Users/yoboxo/freya_backups/verified_tasks_20261201/live_validation.json)
and [generated synthetic brief](/Users/yoboxo/freya_backups/verified_tasks_20261201/trial-120727/tasks/task-dbe4b8729b644c93a6adcd4bc8ccc51d/brief.md).
OpenCode review was blocked by `provider.quota` (HTTP 429); local diff review and
verified normal Git push are the fallback. The production service was not
redeployed; canonical notes and recovery records are unchanged.

This slice does not complete the general milestone-2 terminal/service controller
or milestone-3 resume, cancellation and preferences model. Model-directed actions
and broader write scopes require their own explicit tool contracts and trials.
