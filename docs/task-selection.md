# Bounded goal-to-task selection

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
