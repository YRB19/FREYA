# Operator review workflow

FREYA can now list saved plans, prepare an immutable inspection packet, record
accept/reject decisions, show their history and recheck whether a decision is
still current. The daemon remains PLAN_ONLY. Review commands never create
recovery points, acquire canonical path locks or mutate canonical notes.

Run these commands from the FREYA checkout with the supported Python interpreter:

```sh
/opt/homebrew/bin/python3.14 -m freya.review_cli list --limit 20
/opt/homebrew/bin/python3.14 -m freya.review_cli list --project UsageOS
/opt/homebrew/bin/python3.14 -m freya.review_cli list --undecided
/opt/homebrew/bin/python3.14 -m freya.review_cli show PLAN_ID
/opt/homebrew/bin/python3.14 -m freya.review_cli status REVIEW_ID
/opt/homebrew/bin/python3.14 -m freya.review_cli accept REVIEW_ID --reviewer owner --reason "Checked the sources and intended diff"
/opt/homebrew/bin/python3.14 -m freya.review_cli reject REVIEW_ID --reviewer owner --reason "Needs clarification"
/opt/homebrew/bin/python3.14 -m freya.review_cli history PLAN_ID
```

Use the plan ID from `list` and the review ID from `show`; placeholders above are
not literal IDs. Commands return JSON. `--db-path` and `--vault-root` must go
before the subcommand when using nondefault paths. A missing database returns
an error instead of creating empty state. `list` and `history` make no MCP calls
or credential-config reads. Listing returns only the latest plan per source,
supports pagination and project filtering, and labels decision freshness as
NOT_CHECKED. Empty plans are omitted unless `--include-empty` is given, and
`--undecided` shows plans with no recorded decision. These filters do not infer
whether an older decision is still valid. Use `status` for a live revalidation.
The runner uses the selected vault's MCP configuration for both inspection and
execution. Nonexecuting runner modes do not initialize MCP or read credentials.

`show` includes each affected project, source identity and excerpt, reason,
evidence, confidence/risk, dependencies, unresolved candidates and an intended
Markdown diff. Same-note previews advance in dependency order. Diffs show the
section edit; the executor may normalize newline separators at that section's
boundaries. Secret-shaped content is redacted from previews and decision text.
The inspection packet and subsequent decisions are persisted in additive SQLite
tables; plans, source evidence and earlier decisions remain intact. Rejection
revokes an earlier acceptance. A later explicit acceptance records a new entry.

Acceptance requires a production plan using the current extractor version,
current source bytes matching extracted and recorded hashes, a valid proposal
graph, previewable writes, and unchanged readable canonical snapshots. The
packet binds the exact immutable plan, latest plan for its source, source bytes
and attribution, related supporting graph/source versions, canonical content or
confirmed absence, vault root and state database. A newer plan, changed source,
changed supporting graph, changed canonical state or unavailable read makes the
old review STALE. An unavailable read never counts as an absent note. Rejection
and revocation remain available during outages; old decisions remain in history.

ESCALATE/BLOCKED proposals and requests with unresolved escalation cannot be
accepted for execution. Inspect their candidates, reject with a reason, and
clarify the source before replanning. Acceptance does not turn an assistant
suggestion into a user decision, change a graph claim or rewrite a proposal.
Use [candidate clarification](candidate-clarification.md) to dismiss candidates
or provide explicit operator statements, then derive a new plan for separate
inspection/acceptance. Original claims are not relabeled as implementation
evidence. Directly stated user decisions in the explicit conversation format
can use [structured confirmation](structured-conversations.md), followed by
independent derived-plan approval. General typed-fact adjudication and original
provider export conversion remain future work.

## Execution boundary

The operational runner now requires a current accepted review in addition to
its explicit APPLY flag:

```sh
/opt/homebrew/bin/python3.14 -m freya.phase8_runner --plan-id PLAN_ID --review-id REVIEW_ID --apply
```

This is a command reference, not an instruction to enable production APPLY.
DRY_RUN retains its existing behavior and needs no accepted decision. A decision
command alone never applies anything. The runner revalidates the review before
constructing the executor. Existing origin, provenance, scope, recovery,
dependency, snapshot, quarantine and read-back checks still run. A successful
write changes the canonical snapshot and invalidates the old approval for later
attempts; partially completed batches require replanning and another review.

These are local operator records, not signed identities or a security sandbox
against code that can edit the database. The low-level CanonicalExecutor remains
a trusted integration API; callers must use the reviewed runner for operational
approval enforcement. Source reads, canonical reads and decision commits cannot
be made atomic with the external MCP service. Coordinated writer ownership and
an isolated integration trial remain required before production canonical APPLY.
The daemon never invokes the runner or automatically accepts/rejects anything.

## Validation — 30 November 2026

All **474 pytest tests** and eight standalone legacy suites pass. The 37 new
cases cover decision persistence and revocation, source/plan/canonical/graph
invalidation, absent versus unavailable reads, supporting sources, path and
vault boundaries, batch previews, redaction, queue filtering and CLI behavior.
An accepted plan completed a canonical write through the real enforcer with
temporary state, a fake canonical adapter and confined recovery artifacts. A
second integration case starts with a real pipeline document and verifies its
extraction, generated relationship plan, review and verified isolated write.

A copied production database exercised inspection and rejection/revocation for
all **179 latest plans**, including empty plans. All were blocked from acceptance
by empty plans, unresolved proposals, legacy metadata or stale/missing evidence;
no production decisions were recorded. All eight legacy suites also passed.
Production plans/relationships/transactions/events/locks, canonical Markdown and
recovery files had matching before/after fingerprints. Local evidence:
`~/freya_backups/review_workflow_20261130/validation.json`.
