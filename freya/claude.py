"""Bounded Anthropic Messages client. No tools, execution, or persistent state."""
from dataclasses import dataclass
import http.client
import json
import math
import os
from pathlib import Path
import re
import stat
import time
import urllib.error
import urllib.request


class ReasoningError(ValueError):
    pass


@dataclass(frozen=True)
class ClaudeConfig:
    model: str
    input_usd_per_million: float
    output_usd_per_million: float
    max_cost_usd: float
    max_input_tokens: int = 12000
    max_output_tokens: int = 1500
    timeout_seconds: float = 30
    retries: int = 0

    def __post_init__(self):
        if not isinstance(self.model, str) or not re.fullmatch(r"claude-[a-z0-9.-]{1,100}", self.model):
            raise ReasoningError("configure an explicit Claude model ID")
        for value in (self.input_usd_per_million, self.output_usd_per_million, self.max_cost_usd):
            if type(value) not in (int, float) or not 0 < value <= 1_000_000 or not math.isfinite(value):
                raise ReasoningError("cost ceiling and model token rates must be finite and positive")
        for value, low, high in ((self.max_input_tokens, 1024, 32000),
                                 (self.max_output_tokens, 128, 4096), (self.retries, 0, 2)):
            if type(value) is not int or not low <= value <= high:
                raise ReasoningError("token or retry limit is outside supported bounds")
        if (type(self.timeout_seconds) not in (int, float) or
                not 1 <= self.timeout_seconds <= 60 or not math.isfinite(self.timeout_seconds)):
            raise ReasoningError("timeout_seconds must be 1..60")


def load_api_key():
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key and os.environ.get("ANTHROPIC_API_KEY_FILE"):
        # Raw secret file, no shell evaluation or dotenv scanning. No symlinks,
        # group/world access or unbounded reads, including when a path is wrong.
        try:
            fd = os.open(Path(os.environ["ANTHROPIC_API_KEY_FILE"]).expanduser(),
                         os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
                    raise ValueError()
                raw = stream.read(4097)
                if len(raw) > 4096:
                    raise ValueError()
                key = raw.decode().strip()
        except (OSError, ValueError, UnicodeError):
            raise ReasoningError("API key file must be a readable regular file with mode 0600 or stricter") from None
    if not isinstance(key, str) or not 1 <= len(key) <= 4096 or not key.isascii() or any(c.isspace() for c in key):
        raise ReasoningError("configure ANTHROPIC_API_KEY or ANTHROPIC_API_KEY_FILE locally")
    return key


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ReasoningError("provider redirect refused")


class ClaudeClient:
    def __init__(self, config, *, api_key=None):
        self.config = config
        self._key = api_key if api_key is not None else load_api_key()
        self._http = urllib.request.build_opener(_NoRedirect())

    def _post(self, suffix, payload, deadline):
        body = json.dumps(payload, ensure_ascii=False).encode()
        if len(body) > 64000:
            raise ReasoningError("provider request exceeds byte budget; narrow the evidence query")
        for attempt in range(self.config.retries + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ReasoningError("provider deadline exceeded; no automatic replay")
            request = urllib.request.Request("https://api.anthropic.com/v1/messages" + suffix,
                data=body, headers={"Content-Type": "application/json", "x-api-key": self._key,
                                    "anthropic-version": "2023-06-01"}, method="POST")
            try:
                with self._http.open(request, timeout=remaining) as response:
                    raw = response.read(256001)
                if time.monotonic() > deadline:
                    raise ReasoningError("provider deadline exceeded; no automatic replay")
                if len(raw) > 256000:
                    raise ReasoningError("provider response exceeds byte budget")
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise ValueError()
                return result
            except urllib.error.HTTPError as exc:
                code = exc.code
                exc.close()
                # Retry only explicit rate rejection. Timeouts and ambiguous
                # server failures may already have incurred cost: never replay.
                if code == 429 and attempt < self.config.retries:
                    delay = .5 * (attempt + 1)
                    if deadline - time.monotonic() <= delay:
                        raise ReasoningError("provider retry deadline exceeded") from None
                    time.sleep(delay)
                    continue
                raise ReasoningError(f"provider request failed (HTTP {code}); response body withheld") from None
            except (OSError, urllib.error.URLError, http.client.HTTPException):
                raise ReasoningError("provider unavailable or timed out; no automatic replay") from None
            except ReasoningError:
                raise
            except (ValueError, UnicodeError, RecursionError):
                raise ReasoningError("provider returned invalid JSON") from None

    def complete(self, system, message, schema):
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
