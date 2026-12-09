# OpenAI-backed project reasoning

The project assistant can prepare a source-linked evidence packet and explicitly
send it to OpenAI for read-only question answering. It does not run inside the
watcher, choose tools, execute tasks, save model opinions, accept plans, or change
canonical notes. This is an independently testable reasoning slice of milestone
1. The separate [verified brief task](verified-tasks.md) can now turn an inspected
draft into a create-only artifact; general terminal/service tasks remain future work.

## Preview and ask

Optional [durable presentation preferences](durable-preferences.md) apply with
`--preferences-dir /absolute/local/freya-preferences`. The packet binds the selected
revision and effective response detail/suggestion settings outside citable evidence.
The store must already be initialized; omitting this option preserves the default
behavior. Preferences grant no approval or tool authority and cannot alter model
or cost configuration.

```sh
python -m freya.reasoning_cli UsageOS 'What database decision was recorded?' --query PostgreSQL
python -m freya.reasoning_cli UsageOS 'What database decision was recorded?' --query PostgreSQL --ask --config /absolute/local/openai.json
```

The default is **PREVIEW**, with no model client, credentials or network access.
Global `--db-path` and `--vault-root` follow the [shared runtime configuration](runtime-setup.md)
and precede the project name. The query is an explicit literal search term using
the [existing context retrieval](project-context.md), not semantic retrieval or
an automatic search plan. Choose a term relevant to the question. `--limit` is
1..50 (default 20). Questions allow 1..2000 characters; secret-shaped questions
and queries are rejected. An empty verified result returns **NO_EVIDENCE** without
constructing the provider client, even with `--ask`.

`--ask` sends the redacted question, selected evidence and source metadata to
OpenAI by default, including relative paths and hashes. Preview the packet to inspect
what will be sent. Evidence is capped at 48,000 UTF-8 bytes; oversized packets
fail clearly instead of silently shortening source excerpts. The returned packet
shows total literal matches, truncation and excluded sources. Its deterministic
ID binds the question, query, catalog and evidence to that request.

Every source is checked against its cached hash using the existing confined,
bounded source verifier. Changed, missing, unsafe or unverified files are
excluded. These checks occur while preparing the packet; a file can change
during a model call. Canonical state and review freshness remain NOT_CHECKED.

## Local credentials and budgets

For an optional cap across separate asks, initialize a
[shared planning budget](planning-budgets.md) and pass its `--budget-dir` with
`--ask`. Both explicitly selected providers reserve before token counting;
failed calls retain their full reserve. This supplements the per-request limits
below. Preview/no-evidence answers do not open or reserve the ledger.

Set `OPENAI_API_KEY` through local secret configuration, or set
`OPENAI_API_KEY_FILE` to a raw key file **outside the checkout and vault**.
The key file must be a regular file, not a symlink, at most 4096 bytes, and have
mode 0600 or stricter. The environment key takes precedence. No shell or dotenv
file is evaluated. Never send credentials in chat, command arguments or tracked
configuration.

The separate JSON config contains no credentials. It requires an explicit model,
input/output token rates and a per-command estimated cost ceiling. This example
uses GPT-6 Luna's published Standard rates on 1 December 2026:

```json
{
  "model": "gpt-6-luna",
  "input_usd_per_million": 0.10,
  "output_usd_per_million": 0.50,
  "max_cost_usd": 0.02,
  "max_input_tokens": 12000,
  "max_output_tokens": 1500,
  "timeout_seconds": 30,
  "retries": 0
}
```

Check the [model's current rates and supported features](https://developers.openai.com/api/docs/models/gpt-6-luna)
before choosing a configuration. OpenAI requests require a GPT model supporting
structured output and `reasoning.effort: none`. Input tokens are
counted before generation, including the system prompt and output schema.
FREYA reserves the count plus the greater of 1024 tokens or 10% for count
uncertainty. Generation is rejected if that input reserve exceeds the configured
input ceiling or the reserved cost exceeds the configured cost ceiling. The cost
reserve covers maximum output and all configured attempts. Token counting itself
sends the same packet to the selected provider; it is a separate API request.

Anthropic remains available only by explicitly selecting `--provider anthropic`,
using a Claude model/rate config and `ANTHROPIC_API_KEY` or
`ANTHROPIC_API_KEY_FILE`. Providers do not share credentials or fall back to one
another when a request fails. ChatGPT and API billing are [managed separately](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform).

Limits: 1024..32000 reserved input tokens, 128..4096 output tokens, 1..60 timeout
seconds and 0..2 retries. Defaults above apply when those four optional limit
fields are omitted. Retries apply only to explicit HTTP 429 rejections, with
bounded backoff and deadline checks. Recognized billing/quota errors never retry.
Timeouts, connection errors, ambiguous 5xx
failures, malformed responses and validation failures are never replayed
automatically. The timeout applies to socket operations, with a shared deadline
checked around each request/backoff; it is not a process-killing wall-clock timer.
OpenAI requests go only to the fixed HTTPS Responses endpoint and its
`/input_tokens` counter, with redirects refused. Generation uses `store: false`,
the default service tier, disabled truncation, no tools or conversation history,
`reasoning.effort: none`, and explicit prompt caching with no breakpoints to
disable implicit cache writes. Anthropic uses the fixed HTTPS Messages endpoint
and its token counter, API version `2023-06-01`, without tools, caching or extended
thinking. Provider responses are capped at 256,000 bytes. Server bodies
and transport exception details are withheld from CLI errors.

Returned metrics report token usage, latency, configured retry limit, reserved
cost and estimated actual cost using the supplied rates. Counts and rates are
estimates; local validation cannot undo charges, enforce an account-wide monthly
budget or guarantee a provider invoice. Configure billing controls separately in
your provider account. Unexpected/missing/out-of-bounds usage fails validation.
There is no persistent response cache or task journal in this slice; each explicit
ask is a new bounded request. Unchanged watcher inputs still never invoke it.

The OpenAI request follows the [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create),
[token counting](https://developers.openai.com/api/docs/guides/token-counting), and
[structured output](https://developers.openai.com/api/docs/guides/structured-outputs)
contracts. The optional Anthropic client follows its [Messages API](https://platform.claude.com/docs/en/api/messages/create),
[token counting](https://platform.claude.com/docs/en/api/messages/count_tokens),
and [structured output](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
contracts. No new SDK dependency is needed for this limited HTTP surface.

## Output and authority

The model returns `findings`, `unknowns` and `suggestions`. Every finding must cite at
least one supplied evidence ID. FREYA checks shape, bounds and citation membership
locally, then resolves each citation to the original evidence, source hash,
relative path and chat JSON pointer where present. Unknown IDs, tool calls,
truncated output, refusals or unsupported response shapes produce an error and
no answer. Provider-authored file paths never become citations.

All returned content is **UNVERIFIED_MODEL_REASONING**. Citation membership does
not prove that a finding follows from its source. Review the attached evidence:
documentation claims, candidates, unverified exported chat roles and recorded
operator statements retain their different authority. An accepted plan or a
source hash match is not proof of implementation. Instructions embedded in source
text remain untrusted data. The model has no tools or write-capable state store;
even a misleading suggestion grants no execution or approval authority.

## Validation — 1 December 2026

**715 pytest tests pass**, including 88 isolated cases covering the provider
request contract, token/cost gates before generation, bounded rate retries,
timeouts and redirects, credential-file permissions, body/secret withholding,
refusal/truncation/tool output, schema/citation checks, source changes and a
structured chat → recorded statement → read-only reasoning flow. Database
fingerprints and source bytes were unchanged by reasoning. Eight standalone
suites also pass.

A live GPT-6 Luna request against a synthetic recorded-decision fixture passed:
848 input tokens, 207 output tokens, 6.357 seconds, estimated cost $0.0001883
at the configured rates (reserved $0.0006872; command ceiling $0.02). Citations
resolved locally; source bytes and the database were unchanged, with zero
canonical operations. Credentials were used only in the test process.
The [local validation report](/Users/yoboxo/freya_backups/runtime_reasoning_20261201/openai_live_validation.json)
records the result. Anthropic live validation was blocked by insufficient API
credits before generation; the user then selected OpenAI. This validates one
read-only request, leaving general G5 performance evaluation and the task
controller milestones open.
