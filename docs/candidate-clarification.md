# Candidate clarification and derived plans

Unresolved extraction is evidence to inspect, not a statement of user intent.
For a directly stated decision in the explicit conversation format, use
[structured confirmation](structured-conversations.md); it still requires a
separate operator decision and independent derived-plan approval.
This workflow records an explicit operator response to an individual candidate:

- **DISMISS** excludes it from a derived plan. It does not delete source text,
  graph history or canonical content.
- **CLARIFY** records a new operator statement. Replanning proposes it in the
  project's **Decisions** section with USER_ACCEPTANCE / DECIDED provenance. It
  does not relabel the original chat claim as implementation evidence or infer
  runtime relationships.
- **REVOKE** withdraws a candidate decision for future planning/review checks.
  It restores that candidate to unresolved status when replanning. It does not
  undo an already applied write or cancel an action already in progress.

The source file, extracted facts, original plan, graph and earlier decisions
stay intact. All commands remain plan/decision operations. The daemon stays
PLAN_ONLY, and derived plans require a separate inspection and acceptance before
the operational runner can APPLY them. Unresolved or unpreviewable proposals
still block acceptance. Dismissing every candidate can produce an empty plan;
there is then nothing to approve or write.

## Commands

Start with an original source plan from `list`, then keep the review ID returned
by `show`. Use actual IDs in place of the placeholders below.

```sh
/opt/homebrew/bin/python3.14 -m freya.review_cli show PLAN_ID
/opt/homebrew/bin/python3.14 -m freya.review_cli candidates REVIEW_ID --undecided --limit 20
/opt/homebrew/bin/python3.14 -m freya.review_cli clarify REVIEW_ID CANDIDATE_ID --statement-file decision.txt --reviewer owner --reason "Confirmed my intended project decision"
/opt/homebrew/bin/python3.14 -m freya.review_cli dismiss REVIEW_ID CANDIDATE_ID --reviewer owner --reason "Incidental or unsupported claim"
/opt/homebrew/bin/python3.14 -m freya.review_cli candidate-history REVIEW_ID
/opt/homebrew/bin/python3.14 -m freya.review_cli replan REVIEW_ID
/opt/homebrew/bin/python3.14 -m freya.review_cli show DERIVED_PLAN_ID
```

`decision.txt` contains one explicit paragraph of 1–2000 characters; UTF-8 input
is bounded to 8192 bytes. Statement files avoid putting the operator's full text
in shell arguments. Empty, multiline/control-character and secret-shaped
statements are rejected. Reviewer and reason are required. Candidate IDs are
bound to the original saved candidate and project; the command cannot choose a
different project. Listing/history make no MCP calls and label freshness as
NOT_CHECKED. Listing supports `--limit`, `--offset` and `--undecided`.

After reviewing the entire derived diff, use the normal `accept` command with
the **new review ID**, as documented in [operator review](review-workflow.md).
Clarifying a candidate does not accept any plan. Any remaining unresolved group
must also be addressed before the plan can be accepted. Unrelated BLOCKED or
ESCALATE proposals may require correcting/replanning their source separately.

To change a response, use the original REVIEW_ID again. Clarification can be
replaced with another explicit statement or changed to DISMISS. To withdraw it:

```sh
/opt/homebrew/bin/python3.14 -m freya.review_cli candidate-revoke REVIEW_ID CANDIDATE_ID --reviewer owner --reason "Withdraw this decision"
/opt/homebrew/bin/python3.14 -m freya.review_cli replan REVIEW_ID
```

Use the original candidate review for further candidate operations; a derived
inspection packet shows its `candidate_resolution.review_id` link. History is
append-only. Repeating the exact latest candidate decision is idempotent, and
replanning unchanged decisions reuses an immutable plan ID. Equal statements
produce one proposal with all candidate decision links retained. Concurrent
identical replanning reuses the winning saved plan.

## Snapshot and authority rules

Clarification/replanning require current source bytes and extraction metadata,
source attribution, plan identity, registered canonical targets and available,
unchanged canonical reads. Only a workflow's own derived plans may supersede
its root while keeping that same original inspection context. A newer unrelated
source plan requires inspecting the new evidence instead. Revocation/dismissal
history can still be recorded while stale or offline; stale choices cannot
produce an executable derived plan.

Each derived plan records the original review and a digest of the effective
candidate decisions. Its inspection dynamically revalidates those decisions and
the original context. Changing/revoking a decision invalidates earlier derived
approvals, including a freshly prepared packet for the old derived content.
Source, canonical and metadata changes also invalidate approval. Candidate-group
dependencies are refused rather than silently treating a dismissed prerequisite
as successful. A failed/unavailable read never means a note is absent.

These local operator records are not signed identities or a sandbox against
trusted code that can edit the database. The reviewed runner enforces the gate;
the low-level executor remains a trusted integration API. External reads,
decisions and writes are not atomic with MCP, so coordinated writer ownership
and the isolated integration gate remain necessary for production APPLY.

This adds explicit operator decisions about ambiguous candidates. General
typed-fact adjudication, original-provider conversation conversion, automatic
project onboarding and the Claude controller remain separate roadmap work.

## Validation — 30 November 2026

All **507 pytest tests** and eight standalone legacy suites pass. The 33 new
cases cover the full document → candidate → explicit statement → derived plan
→ separate approval → isolated real-enforcer write path; dismissal/revocation,
stale snapshots, secret rejection, CLI input limits, dependency failures,
idempotence, concurrent saves and an intervening unrelated source plan.

An isolated copy of production state contained 179 latest plans. The trial
exercised **810 candidates in 72 candidate groups**: dismissal, derived planning,
idempotent retries, approval-context invalidation on revocation and restoring
revoked candidates to unresolved status. All original copied plans and graph
rows were preserved. The trial did not make production decisions or canonical
writes. Production plan/graph/transaction/event/lock/review tables, canonical
Markdown and recovery files retained their fingerprints. Local evidence:
`~/freya_backups/candidate_clarification_20261130/validation.json`.
