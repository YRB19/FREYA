# Claude-backed project reasoning

The project assistant can prepare a source-linked evidence packet and explicitly
send it to Claude for read-only question answering. It does not run inside the
watcher, choose tools, execute tasks, save model opinions, accept plans, or change
canonical notes. This is an independently testable reasoning slice of milestone
1; the verified task runner remains future work.

## Preview and ask

```sh
python -m freya.reasoning_cli UsageOS 'What database decision was recorded?' --query PostgreSQL
python -m freya.reasoning_cli UsageOS 'What database decision was recorded?' --query PostgreSQL --ask --config /absolute/local/claude.json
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
Anthropic, including relative paths and hashes. Preview the packet to inspect
what will be sent. Evidence is capped at 48,000 UTF-8 bytes; oversized packets
fail clearly instead of silently shortening source excerpts. The returned packet
shows total literal matches, truncation and excluded sources. Its deterministic
ID binds the question, query, catalog and evidence to that request.

Every source is checked against its cached hash using the existing confined,
bounded source verifier. Changed, missing, unsafe or unverified files are
excluded. These checks occur while preparing the packet; a file can change
during a model call. Canonical state and review freshness remain NOT_CHECKED.

## Local credentials and budgets

Set `ANTHROPIC_API_KEY` through local secret configuration, or set
`ANTHROPIC_API_KEY_FILE` to a raw key file **outside the checkout and vault**.
The key file must be a regular file, not a symlink, at most 4096 bytes, and have
mode 0600 or stricter. The environment key takes precedence. No shell or dotenv
file is evaluated. Never send credentials in chat, command arguments or tracked
configuration. Rotate any key exposed in chat before live validation.

The separate JSON config contains no credentials. It requires an explicit model,
input/output token rates and a per-command estimated cost ceiling. Example shape
(model and rates below are illustrative placeholders, not a pricing assertion):

```json
{
  "model": "claude-replace-with-your-model-id",
  "input_usd_per_million": 3,
  "output_usd_per_million": 15,
  "max_cost_usd": 0.10,
  "max_input_tokens": 12000,
  "max_output_tokens": 1500,
  "timeout_seconds": 30,
  "retries": 0
}
```

Use the rates and model ID applicable to your Anthropic account. Input tokens are
counted before generation, including the system prompt and output schema.
FREYA reserves the count plus the greater of 1024 tokens or 10% for count
uncertainty. Generation is rejected if that input reserve exceeds the configured
input ceiling or the reserved cost exceeds the configured cost ceiling. The cost
reserve covers maximum output and all configured attempts. Token counting itself
sends the same packet to Anthropic; it is a separate API request.

Limits: 1024..32000 reserved input tokens, 128..4096 output tokens, 1..60 timeout
seconds and 0..2 retries. Defaults above apply when those four optional limit
fields are omitted. Retries apply only to explicit HTTP 429 rejections, with
bounded backoff and deadline checks. Timeouts, connection errors, ambiguous 5xx
failures, malformed responses and validation failures are never replayed
automatically. The timeout applies to socket operations, with a shared deadline
checked around each request/backoff; it is not a process-killing wall-clock timer.
Requests go only to the fixed HTTPS Anthropic Messages endpoint, with redirects
refused, API version `2023-06-01` and no tools, MCP servers, prompt cache or
extended thinking. Provider responses are capped at 256,000 bytes. Server bodies
and transport exception details are withheld from CLI errors.

Returned metrics report token usage, latency, configured retry limit, reserved
cost and estimated actual cost using the supplied rates. Counts and rates are
estimates; local validation cannot undo charges, enforce an account-wide monthly
budget or guarantee a provider invoice. Configure an Anthropic account spend cap
for a billing ceiling. Unexpected/missing/out-of-bounds usage fails validation.
There is no persistent response cache or task journal in this slice; each explicit
ask is a new bounded request. Unchanged watcher inputs still never invoke it.

The request shape follows Anthropic's [Messages API](https://platform.claude.com/docs/en/api/messages/create),
[token counting](https://platform.claude.com/docs/en/api/messages/count_tokens),
and [structured output](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
contracts. No new SDK dependency is needed for this limited HTTP surface.

## Output and authority

Claude returns `findings`, `unknowns` and `suggestions`. Every finding must cite at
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

**679 pytest tests pass**, including 52 new isolated cases covering the provider
request contract, token/cost gates before generation, bounded rate retries,
timeouts and redirects, credential-file permissions, body/secret withholding,
refusal/truncation/tool output, schema/citation checks, source changes and a
structured chat → recorded statement → read-only reasoning flow. Database
fingerprints and source bytes were unchanged by reasoning. No real Anthropic
request was made: live validation requires a rotated key in local configuration
and an explicit model/rate configuration. This does not enable model actions or
close the general G5 performance evaluation and task-controller milestones.
