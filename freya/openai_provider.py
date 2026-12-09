"""Read-only OpenAI Responses integration with explicit request budgets."""
import math
import time

from .model_client import ModelConfig, ProviderHTTPClient, ReasoningError


class OpenAIConfig(ModelConfig):
    model_pattern = r"gpt-[a-z0-9.-]{1,100}"
    provider_name = "OpenAI GPT"


class OpenAIClient(ProviderHTTPClient):
    base_url = "https://api.openai.com/v1/responses"
    key_prefix = "OPENAI"
    config_class = OpenAIConfig

    def _headers(self):
        return {"Content-Type": "application/json", "Authorization": "Bearer " + self._key}

    def complete(self, system, message, schema):
        self._reserve_budget()
        start = time.monotonic()
        deadline = start + self.config.timeout_seconds
        payload = {"model": self.config.model, "instructions": system,
            "input": [{"role": "user", "content": message}],
            "text": {"format": {"type": "json_schema", "name": "freya_project_reasoning",
                                "schema": schema, "strict": True}},
            "reasoning": {"effort": "none"}}
        count = self._post("/input_tokens", payload, deadline).get("input_tokens")
        if type(count) is not int or count < 0:
            raise ReasoningError("provider token count is invalid")
        if count > self.config.max_input_tokens:
            raise ReasoningError("input token budget exceeded; narrow the evidence query")
        reserved_input = count + max(1024, math.ceil(count * .1))
        if reserved_input > self.config.max_input_tokens:
            raise ReasoningError("input token budget exceeded; narrow the evidence query")
        reserve = ((reserved_input * self.config.input_usd_per_million +
                    self.config.max_output_tokens * self.config.output_usd_per_million) / 1_000_000
                   * (1 + self.config.retries))
        if reserve > self.config.max_cost_usd:
            raise ReasoningError("estimated request cost exceeds configured ceiling")
        response = self._post("", {**payload, "max_output_tokens": self.config.max_output_tokens,
            "store": False, "service_tier": "default", "truncation": "disabled",
            "prompt_cache_options": {"mode": "explicit"}, "tool_choice": "none"}, deadline)
        if response.get("status") != "completed" or response.get("error") or response.get("incomplete_details"):
            raise ReasoningError("provider response incomplete or refused; no automatic replay")
        output, usage = response.get("output"), response.get("usage")
        # No functions/server tools, thinking, history or provider-authored
        # citations are accepted. FREYA resolves evidence IDs independently.
        if (not isinstance(output, list) or len(output) != 1 or not isinstance(output[0], dict) or
                output[0].get("type") != "message" or output[0].get("role") != "assistant" or
                output[0].get("status") != "completed" or not isinstance(usage, dict)):
            raise ReasoningError("provider returned unsupported content or missing usage")
        blocks = output[0].get("content")
        if (not isinstance(blocks, list) or len(blocks) != 1 or not isinstance(blocks[0], dict) or
                blocks[0].get("type") != "output_text" or not isinstance(blocks[0].get("text"), str) or
                blocks[0].get("annotations")):
            raise ReasoningError("provider returned unsupported text, annotations or refusal")
        for field, ceiling in (("input_tokens", self.config.max_input_tokens),
                               ("output_tokens", self.config.max_output_tokens)):
            if type(usage.get(field)) is not int or not 0 <= usage[field] <= ceiling:
                raise ReasoningError("provider usage exceeds configured token bounds or is invalid")
        details = usage.get("input_tokens_details", {})
        output_details = usage.get("output_tokens_details", {})
        if (not isinstance(details, dict) or not isinstance(output_details, dict) or
                details.get("cache_write_tokens", 0) != 0 or output_details.get("reasoning_tokens", 0) != 0 or
                response.get("service_tier", "default") != "default"):
            raise ReasoningError("unexpected cache writes, reasoning or service tier; verify billing independently")
        # Charge all input at the configured uncached rate. Explicit cache mode
        # without breakpoints prevents implicit billable cache writes.
        cost = (usage["input_tokens"] * self.config.input_usd_per_million +
                usage["output_tokens"] * self.config.output_usd_per_million) / 1_000_000
        if cost > self.config.max_cost_usd:
            raise ReasoningError("reported usage exceeds configured cost ceiling")
        return blocks[0]["text"].replace(self._key, "[REDACTED]"), {
            "provider": "openai", "model": self.config.model,
            "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"],
            "estimated_cost_usd": cost, "reserved_cost_usd": reserve,
            "elapsed_ms": round((time.monotonic() - start) * 1000), "retries_limit": self.config.retries}
