# Bounded goal-to-task selection

Model-backed selection can opt into [shared planning reservations](planning-budgets.md)
with `prepare-goal --ask --budget-dir`. Brief drafting and sequence ordering
support the same option. Execution and old model receipt schemas remain unchanged.

[Bounded task sequences](task-sequences.md) can now compose two or three inspected
prepared tasks in an explicit operator order, preserving their existing contracts.

The goal selector also supports [explicitly scoped GitHub checks](service-selection.md).
That extension uses new receipt/plan versions; the original two-capability
contracts below remain supported.

Implementation plan recorded before code, 2 December 2026.

Add `prepare-goal` to select one existing fixed task: a source-cited brief or a
registered-repository JSON check. The operator supplies the capability allowlist,
literal evidence query and/or explicit JSON paths. A selection cannot invent
arguments, add tools, choose an output path or execute anything during preparation.
An explicit operator choice and a single eligible capability work offline.
Multiple eligible capabilities require an explicit choice or opt-in OpenAI
selection. Missing capabilities and requests for clarification create no task.

The selector sends only the goal and bounded capability metadata, without source
values or excerpts. It accepts exactly a capability ID and a bounded explanation.
A model suggestion remains unverified; local membership, schema and scope checks
precede an immutable task preview. One logical model completion uses the existing
OpenAI token/cost/timeout contract; drafting remains offline, so no second model
request follows selection. Credentials are loaded only after eligible inputs
have been validated. No automatic provider fallback or action loop is added.

Version-2 brief/JSON plans bind the original goal, operator scope, candidate
snapshot hashes, selection method, response and request-budget receipt into the
existing plan hash. Version-1 plans retain their exact contracts. Recheck inputs
after selection and bind the chosen backend's fresh snapshot before persisting.
An explicit run with the inspected expected hash uses the existing action,
independent verification, replay and recovery behavior, without calling a model.

Acceptance covers both choices, offline/single-capability operation, clarification,
invalid/expanded scope, secret-shaped input/output, malformed/duplicate JSON,
source/catalog changes during selection, budget/usage validation, receipt/plan
binding, version-1 compatibility, completed replay and interrupted recovery.
Exercise the actual provider transport with synthetic responses, installed CLI
flows outside the checkout, full regressions, eight standalone suites and the
ten-job Linux/macOS Python matrix. Record whether live selection was validated.
Review the diff, attempt OpenCode review, and record any quota blocker before
normal Git fallback and remote verification. Preserve the production PLAN_ONLY
daemon, canonical notes and recovery history. Service contracts remain separate.

## Operator workflow

A goal can use only the capabilities explicitly named with `--allow`. Evidence
queries and JSON paths are literal operator inputs. JSON paths must be under an
accepted repository association; a brief needs at least one currently verified
retrieval result. Existing [brief](verified-tasks.md) and
[JSON check](terminal-checks.md) limits apply.

A single eligible capability prepares offline, including when `--ask` is present;
it uses the operator's scope without interpreting whether the goal is achievable.
Inspect the preview before running it:

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-goal UsageOS 'Check the selected JSON configuration syntax.' \
  --allow json-check --file Projects/UsageOS/config.json
```

To offer both fixed capabilities, supply inputs for each and choose one locally
with `--select brief` or `--select json-check`. Omitting the choice returns
SELECTION_REQUIRED and creates no task. To explicitly ask OpenAI to suggest a
choice, use the existing [credential/configuration workflow](project-reasoning.md):

```sh
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  prepare-goal UsageOS 'Summarize the recorded database choice.' \
  --allow brief --query PostgreSQL \
  --allow json-check --file Projects/UsageOS/config.json \
  --ask --config /absolute/local/openai.json
python -m freya.task_cli --task-dir /absolute/local/freya-tasks show task-REPLACE
python -m freya.task_cli --task-dir /absolute/local/freya-tasks \
  run task-REPLACE --expected-plan REPLACE_WITH_INSPECTED_PLAN_HASH
python -m freya.task_cli --task-dir /absolute/local/freya-tasks verify task-REPLACE
```

Global `--db-path` and `--vault-root` select state explicitly when needed. A new
private workspace may be created during preparation; pending/clarification
results create no task directory or artifact. `--select` and `--ask` are mutually
exclusive. Invalid or unused query/file scope fails rather than widening the
allowlist or silently changing the requested tool.

NO_CAPABILITY means no allowed capability has eligible inputs. With exactly one
eligible capability, selection is automatic and loads no credential. Multiple
eligible capabilities require an explicit choice or model opt-in. The model may
return NEEDS_CLARIFICATION; its explanation remains unverified. These three
non-PREPARED outcomes exit 2. PREPARED saves one plan and exits 0, without an
artifact, subprocess or canonical operation. A model cannot supply tool
arguments, another action, a different project, output paths or approval.

## Selection receipt and authority

The model receives only the project name, goal, fixed capability descriptions and
evidence-item/file counts. Source excerpts, JSON values, file paths and queries are excluded
from its prompt. Secret-shaped goals and model explanations fail validation.
The response must contain exactly `tool` and `reason`, with the tool drawn from
the eligible allowlist or `clarify`; duplicate keys, extra arguments and invalid
or oversized responses are rejected locally. Membership and scope checks cannot
prove the choice fulfills the goal. Review the immutable preview independently.

The receipt stores the normalized operator request, allowed capabilities,
candidate snapshot hashes/item counts, method, response, authority and model budget/
metrics. Selected brief/JSON schemas are version 2; version 1 still loads under
its original exact contract. A selected snapshot must match the backend's actual
plan inputs, not merely a hash supplied by a model. Fresh candidate snapshots are
compared after selection, and the chosen backend rechecks its snapshot before
persisting. Actions retain the existing current-source checks and fixed output
contracts. Every receipt is covered by the task's expected plan hash.

One logical OpenAI completion uses the existing token count, token/cost reserve,
response bounds and shared transport deadline. Its configured rate-rejection
retries remain bounded; ambiguous failures do not replay or switch providers.
The receipt preserves every configured limit/rate plus validated usage and cost
metrics. The brief is drafted offline from source quotes, so a second model
request cannot follow selection. There is no new SDK or provider API surface.
`model_called` in preparation output includes selection; `draft_model_called` is
false. A brief plan's legacy `model_called` field still refers to drafting; the
separate selection receipt records OpenAI usage and UNVERIFIED_MODEL_SELECTION.

Run, verify, recovery and completed replay call no model. They use the selected
backend's existing lease, ownership checks, journal transitions and recovery
rules. Prepared goals remain in the immutable receipt after interruption or
recovery. Interrupted actions never resume or select another tool automatically.
A failed preparation/model request has no persisted task and may already have
incurred provider cost; another explicit preparation is a new request.

## Validation — 2 December 2026

**904 pytest tests and eight standalone suites pass**, including 60 new selection
cases. Tests exercise both choices through the real OpenAI transport with
synthetic HTTP responses, enum-only schema/no-tools requests, prompt data
minimization, budget gates, malformed/duplicate/expanded responses, secret-shaped
text, invalid metrics, missing evidence, snapshot changes during selection,
backend rechecks before persistence, rehashed receipt tampering, version-1
compatibility, completed replay and interrupted owned recovery.

The installed CLI smoke flow now checks both selected version-2 task kinds,
verification, replay, pending explicit choice and source/database fingerprints
outside the checkout. CI runs that flow in all ten Linux/macOS Intel × Python
3.10–3.14 jobs. The production PLAN_ONLY daemon, canonical notes and recovery
history are preserved. General service contracts, multi-action planning,
cancellation and resumable work remain open.

Live OpenAI selection is **not validated in this batch**: neither OPENAI_API_KEY
nor OPENAI_API_KEY_FILE is configured in this process. Synthetic transport tests
exercise the integration offline without billing or production operations.
The earlier live reasoning/brief demonstrations remain separate evidence.

OpenCode's review found a malformed-plan schema regression: set membership on an
array/object schema raised TypeError rather than the controlled TaskError.
String guards now cover dispatch and both backends, with four regression cases.
Capability counts are labelled as items, so several evidence excerpts from one
file do not imply independent sources. Validation evidence:
[installed flow report](/Users/yoboxo/freya_backups/task_selection_20261202/installed_validation.json)
and [batch report](/Users/yoboxo/freya_backups/task_selection_20261202/validation.json).
