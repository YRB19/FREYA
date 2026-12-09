"""Shared bounded provider transport, local secret loading and request limits."""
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


_BILLING_CODES = {"insufficient_quota", "credit_balance_exhausted", "billing_not_active",
                  "billing_hard_limit_reached", "enforced_spend_limit_reached"}


def _billing_error_code(exc):
    # Read only a bounded error object; never return/log provider-authored prose.
    try:
        raw = exc.read(8001)
        if len(raw) <= 8000:
            code = json.loads(raw).get("error", {}).get("code")
            return code if isinstance(code, str) and code in _BILLING_CODES else None
    except (OSError, http.client.HTTPException, ValueError, AttributeError, TypeError, RecursionError):
        pass
    return None


@dataclass(frozen=True)
class ModelConfig:
    model: str
    input_usd_per_million: float
    output_usd_per_million: float
    max_cost_usd: float
    max_input_tokens: int = 12000
    max_output_tokens: int = 1500
    timeout_seconds: float = 30
    retries: int = 0

    model_pattern = r"[a-z0-9.-]{1,110}"
    provider_name = "model"

    def __post_init__(self):
        if not isinstance(self.model, str) or not re.fullmatch(self.model_pattern, self.model):
            raise ReasoningError(f"configure an explicit {self.provider_name} model ID")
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


def load_api_key(prefix):
    key = os.environ.get(prefix + "_API_KEY")
    if not key and os.environ.get(prefix + "_API_KEY_FILE"):
        # Raw secret file, no shell evaluation or dotenv scanning. No symlinks,
        # group/world access or unbounded reads, including when a path is wrong.
        try:
            fd = os.open(Path(os.environ[prefix + "_API_KEY_FILE"]).expanduser(),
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
        raise ReasoningError(f"configure {prefix}_API_KEY or {prefix}_API_KEY_FILE locally")
    return key


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ReasoningError("provider redirect refused")


class ProviderHTTPClient:
    base_url = ""
    key_prefix = ""
    config_class = ModelConfig

    def _headers(self):
        return {"Content-Type": "application/json"}

    def __init__(self, config, *, api_key=None, budget=None):
        if not isinstance(config, self.config_class):
            raise ReasoningError("configuration does not match the selected provider")
        self.config = config
        if budget is not None:
            from .planning_budget import PlanningBudget
            if not isinstance(budget, PlanningBudget):
                raise ReasoningError('invalid shared planning budget')
        self.budget = budget
        self._key = api_key if api_key is not None else load_api_key(self.key_prefix)
        self._http = urllib.request.build_opener(_NoRedirect())

    def _reserve_budget(self):
        if self.budget is not None:
            self.budget.reserve(self.config, self.key_prefix)

    def _post(self, suffix, payload, deadline):
        body = json.dumps(payload, ensure_ascii=False).encode()
        if len(body) > 64000:
            raise ReasoningError("provider request exceeds byte budget; narrow the evidence query")
        for attempt in range(self.config.retries + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ReasoningError("provider deadline exceeded; no automatic replay")
            request = urllib.request.Request(self.base_url + suffix,
                data=body, headers=self._headers(), method="POST")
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
                billing_code = _billing_error_code(exc)
                exc.close()
                if billing_code:
                    raise ReasoningError(f"provider billing unavailable ({billing_code}, HTTP {code}); no automatic retry") from None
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
