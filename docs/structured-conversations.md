# Structured conversation ingestion

FREYA preserves speaker, timestamp, reply links, quote/code boundaries and source
locations in an explicit `freya.conversation.v1` JSON format. Every message starts
as review evidence. A directly stated user decision can be confirmed by an
operator and proposed in Decisions, then inspected/accepted separately. Export
roles are source assertions, not authenticated identities or write permissions.

## Format and preview

Use a `.freya-chat.json` filename, such as `UsageOS/design.freya-chat.json`:

```json
{
  "schema": "freya.conversation.v1",
  "id": "usageos-database-design",
  "title": "Database choice",
  "messages": [
    {
      "id": "a1",
      "role": "assistant",
      "speaker": "Claude",
      "timestamp": "2026-12-01T09:00:00+05:30",
      "blocks": [{"type": "text", "text": "Consider PostgreSQL for UsageOS."}]
    },
    {
      "id": "u1",
      "role": "user",
      "speaker": "owner",
      "timestamp": "2026-12-01T09:01:00+05:30",
      "intent": "decision",
      "in_reply_to": "a1",
      "blocks": [{"type": "text", "text": "Use PostgreSQL for the UsageOS database."}]
    }
  ]
}
```

Preview without importing, changing the DB, calling MCP or approving anything:

```sh
/opt/homebrew/bin/python3.14 -m freya.chat_cli UsageOS/design.freya-chat.json --role user --limit 20
```

Preview supports `--message-id`, `--role`, `--limit` (1–200) and `--offset`.
Output is redacted and includes exact JSON pointers, the original input hash and
confirmation eligibility. Preview locations use the supplied file's basename;
pipeline evidence records the actual vault-relative source path.

The schema requires the fields shown except `title`, `intent` and `in_reply_to`.
`intent` defaults to `statement`; its other value is `decision`. Roles are `user`,
`assistant`, `system`, `tool` and `unknown`. `speaker` and `timestamp` may be null
when unavailable; timestamps otherwise require ISO format with a timezone. No
missing speaker or time is invented. Replies must reference an earlier message.
IDs are unique simple identifiers of at most 128 characters. Block types are
`text`, `quote` and `code`; each block contains exactly `type` and `text`.

UTF-8 input is bounded to 500,000 bytes, 500 messages, 32 blocks per message,
2,000 blocks overall, and 20,000 characters per block. Unknown fields, duplicate
JSON keys/IDs, invalid references/timestamps, nonfinite values, invalid Unicode
and malformed native records fail closed. Invalid native files never fall back
to prose extraction and cannot produce an accepted plan. Use explicit quote/code
blocks instead of presenting quoted history as an original statement.

This is FREYA's interchange format, **not** an automatic converter for original
ChatGPT or Claude exports. Existing prose/export files keep their earlier review
restrictions. Do not infer roles from unlabeled prose or put an assistant reply
under a user role merely to make it eligible.

## Ingest and confirm a decision

Place the file in the watched vault under an existing project path or an
explicit [onboarding association](project-onboarding.md). Its body cannot assign
project ownership; registered paths and existing path rules determine ownership.
Unknown/ambiguous ownership still needs review. Normal watcher/reconciliation
processing stores a redacted conversation model and creates grouped candidates,
with no fact/relationship promotion or canonical writes.

Find the source plan and keep the original review ID returned by `show`:

```sh
/opt/homebrew/bin/python3.14 -m freya.review_cli list --project UsageOS
/opt/homebrew/bin/python3.14 -m freya.review_cli show PLAN_ID
/opt/homebrew/bin/python3.14 -m freya.review_cli candidates REVIEW_ID --limit 20
/opt/homebrew/bin/python3.14 -m freya.review_cli confirm REVIEW_ID USER_DECISION_CANDIDATE_ID --reviewer owner --reason "Checked my exact source statement"
/opt/homebrew/bin/python3.14 -m freya.review_cli dismiss REVIEW_ID OTHER_CANDIDATE_ID --reviewer owner --reason "Unverified assistant suggestion"
/opt/homebrew/bin/python3.14 -m freya.review_cli replan REVIEW_ID
/opt/homebrew/bin/python3.14 -m freya.review_cli show DERIVED_PLAN_ID
```

Only a user-role message with a nonempty speaker, explicit `intent: decision`,
and one direct text block can be confirmed. The statement must fit the existing
single-paragraph 1–2000-character decision limit. Quotes, code, multiline text,
redacted statements/speakers, assistant/system/tool/unknown roles and terse
replies such as “yes” or “go ahead” are ineligible. Reply links never transfer an
assistant's text into a user decision. Source roles alone never create intent.

`confirm` checks that the saved candidate matches the current structured source
model, then records the exact statement through the existing append-only CLARIFY
operator-decision mechanism. It grants no plan approval. To express a new decision
about other evidence, use the separate explicit-statement `clarify` workflow.
Address all remaining candidates/blockers before accepting a derived plan.

The derived proposal is a USER_ACCEPTANCE / DECIDED statement in Decisions; it
never becomes an IMPLEMENTED/runtime fact or a graph edge. Provenance retains
conversation/message IDs, role/speaker/time, reply link, block type, source hash,
JSON pointer and the operator's decision. Equal statements create one proposal
with **all** candidate/source links retained. `source_roles_authenticated` remains
false. Revocation and changed-source invalidation follow the
[candidate workflow](candidate-clarification.md). An applied write is not undone
by withdrawing a later decision, nor is an in-flight operation cancelled.

Use normal [separate plan acceptance](review-workflow.md) after inspecting the
entire diff. New projects retain `PROJECT_WRITE_SCOPE_NOT_INTEGRATED`; built-in
projects retain their existing enforcer/integration requirements. The daemon
remains PLAN_ONLY and never makes confirmation/approval decisions automatically.

## Freshness, privacy and efficiency

Source bytes, extraction metadata, the redacted conversation model, parser
version, project catalog, canonical snapshot and candidate decisions participate
in review freshness. Source edits, role metadata changes, revocation or parser
upgrades invalidate old approval. Old native plans missing parser metadata are
STALE before external executor access. Parser versioning is separate from prose
extraction rules, so this rollout does not reprocess unchanged prose sources.

Decoded JSON fields are redacted before persistence, including Unicode-escaped
credentials. Native bodies do not enter content-alias evidence before decoding.
The raw JSON secret scan is skipped to avoid duplicate I/O and missed escaped
values; bounded parsing/redaction handles its fields. Native errors expose fixed
issue codes instead of source bodies. Reprocessing unchanged bytes under the
same parser/catalog reuses extraction with no new plan or canonical reads.

A large-input test also exposed repeated URL-scheme matching in the existing
secret scanner. Matching now starts only at a scheme boundary, preserving basic
credential-URL redaction without retrying at every character of a long token-like
line. A subprocess test bounds scanning/redaction of a 500,000-character line.

## Validation — 1 December 2026

All **609 pytest tests** and eight standalone suites pass. The 58 new cases cover
roles/quotes/references, malformed and bounded JSON, decoded secret redaction,
source/model/parser invalidation, complete pipeline → operator confirmation →
derived plan → separate approval → isolated real-enforcer write, duplicate-text
source retention, CLI behaviour, and large-line scanner performance.

A copied production DB reused all **171** ordinary extracted sources with zero
new plans or canonical reads. A temporary 270-message structured conversation
retained every message candidate, exercised pagination, dismissed 250 records
and explicitly confirmed 20 user statements **only in the copy**. It produced
20 Decisions proposals and checked revocation/timestamp invalidation. Ten
unchanged repeats produced zero plans and zero canonical reads (0.321 seconds
locally; a trial measurement, not a latency promise). All 389 original copied
plans and graph rows remained intact. Production tables, canonical Markdown and
recovery files retained their fingerprints. No production chat or decision was
created/confirmed. Local evidence:
`~/freya_backups/structured_chats_20261201/validation.json`.

Source-linked project retrieval/overview, original-provider export converters
and the Claude controller remain next milestones. This batch does not claim
full conversation import, authenticated identities or autonomous project work.
