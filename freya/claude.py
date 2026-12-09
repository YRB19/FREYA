"""Bounded Anthropic Messages client; optional explicit legacy provider."""
import math
import json
import time

from .model_client import (ModelConfig, ProviderHTTPClient, ReasoningError,
                           load_api_key as _load_api_key, _NoRedirect)


class ClaudeConfig(ModelConfig):
    model_pattern = r"claude-[a-z0-9.-]{1,100}"
    provider_name = "Claude"


def load_api_key():
    return _load_api_key("ANTHROPIC")


class ClaudeClient(ProviderHTTPClient):
    base_url = "https://api.anthropic.com/v1/messages"
    key_prefix = "ANTHROPIC"
    config_class = ClaudeConfig

    def _headers(self):
        return {"Content-Type": "application/json", "x-api-key": self._key,
                "anthropic-version": "2023-06-01"}

    def complete(self, system, message, schema):
        self._reserve_budget()
        start = time.monotonic()
        deadline = start + self.config.timeout_seconds
        payload = {"model": self.config.model, "system": system,
                   "messages": [{"role": "user", "content": message}],
                   "output_config": {"format": {"type": "json_schema", "schema": schema}}}
        count = self._post("/count_tokens", payload, deadline).get("input_tokens")
        if type(count) is not int or count < 0:
            raise ReasoningError("provider token count is invalid")
        if count > self.config.max_input_tokens:
            raise ReasoningError("input token budget exceeded; narrow the evidence query")
        # Token counting is an estimate. Reserve additional overhead and require
        # a provider/account spend cap for a strict billing ceiling.
        reserved_input = count + max(1024, math.ceil(count * .1))
        if reserved_input > self.config.max_input_tokens:
            raise ReasoningError("input token budget exceeded; narrow the evidence query")
        reserve = ((reserved_input * self.config.input_usd_per_million +
                    self.config.max_output_tokens * self.config.output_usd_per_million) / 1_000_000
                   * (1 + self.config.retries))
        if reserve > self.config.max_cost_usd:
            raise ReasoningError("estimated request cost exceeds configured ceiling")
        response = self._post("", {**payload, "max_tokens": self.config.max_output_tokens}, deadline)
        if response.get("stop_reason") != "end_turn":
            raise ReasoningError("provider response incomplete or refused; no automatic replay")
        blocks, usage = response.get("content"), response.get("usage")
        if (not isinstance(blocks, list) or len(blocks) != 1 or not isinstance(blocks[0], dict) or
                blocks[0].get("type") != "text" or not isinstance(blocks[0].get("text"), str) or
                not isinstance(usage, dict)):
            raise ReasoningError("provider returned unsupported content or missing usage")
        for field, ceiling in (("input_tokens", self.config.max_input_tokens),
                               ("output_tokens", self.config.max_output_tokens)):
            if type(usage.get(field)) is not int or not 0 <= usage[field] <= ceiling:
                raise ReasoningError("provider usage exceeds configured token bounds or is invalid")
        # No prompt cache is requested, so any billable cache variant is unexpected.
        if any(usage.get(k, 0) != 0 for k in ("cache_creation_input_tokens", "cache_read_input_tokens")):
            raise ReasoningError("unexpected cache usage; verify billing independently")
        cost = (usage["input_tokens"] * self.config.input_usd_per_million +
                usage["output_tokens"] * self.config.output_usd_per_million) / 1_000_000
        if cost > self.config.max_cost_usd:
            raise ReasoningError("reported usage exceeds configured cost ceiling")
        return blocks[0]["text"].replace(self._key, "[REDACTED]"), {"model": self.config.model,
            "input_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"],
            "estimated_cost_usd": cost, "reserved_cost_usd": reserve,
            "elapsed_ms": round((time.monotonic() - start) * 1000), "retries_limit": self.config.retries}
