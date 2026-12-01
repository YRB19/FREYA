# Verified project tasks: first implementation plan

The first milestone-2 task is to create a source-cited project brief in a
separate task workspace. Keep the controller separate from the watcher. The
daemon remains PLAN_ONLY; task outputs do not accept decisions or change facts.

The supported tool contracts are bounded evidence retrieval, creation of one
new Markdown artifact, and independent artifact/evidence verification. A natural
language goal and explicit literal query select the evidence. Deterministic
drafting works offline; explicit OpenAI reasoning can draft an unverified answer
under the existing token/cost/time limits. Model text never supplies paths or
authorizes tool calls. General terminal and service actions remain future work.

Preparation persists an immutable task plan, exact artifact preview, content
hash, evidence packet and source/catalog binding. Running requires that task ID
and expected plan hash. Only the persisted plan is executable. A separate task
workspace must be outside the source vault, with no overlapping roots. Each
task owns a private subdirectory; the only artifact name is fixed by the tool.
Never overwrite an existing artifact, follow task/file symlinks, or write through
hard links. Serialize operations on the same task.

The controller records STARTED before creation and records ownership after a
complete write. Independent verification reads the file again, checks exact
bytes/hash and re-fetches verified evidence, comparing the bound packet. Record
success only after both checks. Changed sources or catalog invalidate a prepared
task. Persist failures without replaying uncertain writes. An interrupted task
has a visible recovery state; completed task replay must not duplicate a write.

Explicit recovery may remove only an artifact whose ownership and exact content
still match the recorded creation. Preserve unexpected or externally changed
files and report that manual inspection is required. This minimal task record
does not implement the milestone-3 general resume/cancellation/preferences model.

Validation will exercise an isolated project/document/chat → brief → read-back
and source verification flow, stale evidence, output changes, collisions,
concurrent runs, path/link attacks, failed and interrupted writes, safe recovery,
completed replay and CLI contracts. Re-run the existing suite, standalone suites,
clean installed-package checks and hosted CI. Keep production state, canonical
notes, recovery history and credentials out of task implementation/tests/commits.
