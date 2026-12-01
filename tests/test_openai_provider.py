"""OpenAI wire contract, provider isolation and billing failures; no live keys."""
import io
import json
import urllib.error

import pytest

from freya import reasoning_cli
from freya.claude import ClaudeConfig, ClaudeClient
from freya.model_client import ReasoningError, load_api_key
from freya.openai_provider import OpenAIConfig, OpenAIClient
from freya.reasoning import SCHEMA
from test_conversations import env
from test_reasoning import HTTP, Model
from test_project_context import fingerprint


def config(**kwargs):
    return OpenAIConfig(**{"model": "gpt-test", "input_usd_per_million": 1,
        "output_usd_per_million": 5, "max_cost_usd": .1, **kwargs})


def response(**kwargs):
    return {"status": "completed", "output": [{"type": "message", "role": "assistant", "status": "completed",
        "content": [{"type": "output_text", "text": '{"findings":[],"unknowns":[],"suggestions":[]}', "annotations": []}]}],
        "usage": {"input_tokens": 100, "output_tokens": 50,
                  "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                  "output_tokens_details": {"reasoning_tokens": 0}}, **kwargs}


def client(values, **settings):
    obj = OpenAIClient(config(**settings), api_key="synthetic-openai-credential")
    obj._http = HTTP(values)
    return obj


def test_openai_responses_contract_and_metrics():
    obj = client([{"input_tokens": 100}, response()])
    text, metrics = obj.complete("system", "packet", SCHEMA)
    assert json.loads(text)["findings"] == []
    assert metrics["provider"] == "openai" and metrics["model"] == "gpt-test"
    assert metrics["input_tokens"] == 100 and metrics["output_tokens"] == 50
    assert 0 < metrics["estimated_cost_usd"] < metrics["reserved_cost_usd"] <= .1
    calls = obj._http.calls
    assert [r.full_url for r, _ in calls] == ["https://api.openai.com/v1/responses/input_tokens", "https://api.openai.com/v1/responses"]
    count, generate = [json.loads(r.data) for r, _ in calls]
    assert count["instructions"] == "system" and count["input"] == [{"role": "user", "content": "packet"}]
    assert count["text"]["format"] == {"type": "json_schema", "schema": SCHEMA, "name": "freya_project_reasoning", "strict": True}
    assert count["reasoning"] == {"effort": "none"}
    assert "max_output_tokens" not in count and generate["max_output_tokens"] == 1500
    assert generate["store"] is False and generate["tool_choice"] == "none"
    assert generate["truncation"] == "disabled" and generate["prompt_cache_options"] == {"mode": "explicit"}
    assert generate["service_tier"] == "default"
    assert not {"tools", "previous_response_id", "conversation", "background"} & generate.keys()
    assert all(r.get_header("Authorization") == "Bearer synthetic-openai-credential" for r, _ in calls)
    assert all(r.get_header("X-api-key") is None for r, _ in calls)


@pytest.mark.parametrize("count,settings", [
    (32000, {}), (10**400, {}), (-1, {}), (True, {}), (None, {}),
    (100, {"max_cost_usd": .00001}), (100, {"max_input_tokens": 1024}),
])
def test_token_or_cost_failure_prevents_generation(count, settings):
    obj = client([{"input_tokens": count}], **settings)
    with pytest.raises(ReasoningError):
        obj.complete("system", "packet", SCHEMA)
    assert len(obj._http.calls) == 1


@pytest.mark.parametrize("change", [
    {"model": "claude-test"}, {"model": ""}, {"max_cost_usd": float("nan")},
    {"input_usd_per_million": -1}, {"retries": 3}, {"max_input_tokens": True},
])
def test_invalid_configuration_fails_before_client_creation(change):
    with pytest.raises(ReasoningError):
        config(**change)


@pytest.mark.parametrize("error_code", ["insufficient_quota", "credit_balance_exhausted", "billing_not_active"])
def test_billing_failures_never_retry_or_echo_provider_prose(error_code):
    body = json.dumps({"error": {"code": error_code, "message": "synthetic-openai-credential private prose"}}).encode()
    error = urllib.error.HTTPError("private-url", 429, "private reason", {}, io.BytesIO(body))
    obj = client([error], retries=2)
    with pytest.raises(ReasoningError, match=error_code) as exc:
        obj.complete("system", "packet", SCHEMA)
    assert "private" not in str(exc.value) and "credential" not in str(exc.value)
    assert len(obj._http.calls) == 1


def test_rate_rejection_retry_is_bounded_and_uses_same_provider(monkeypatch):
    monkeypatch.setattr("freya.model_client.time.sleep", lambda delay: None)
    error = urllib.error.HTTPError("private", 429, "private", {}, io.BytesIO(b'{"error":{"code":"rate_limit_exceeded"}}'))
    obj = client([error, {"input_tokens": 100}, response()], retries=1)
    obj.complete("system", "packet", SCHEMA)
    assert len(obj._http.calls) == 3
    assert all(request.full_url.startswith("https://api.openai.com/") for request, _ in obj._http.calls)


@pytest.mark.parametrize("value", [
    response(status="incomplete"), response(error={"code": "private"}),
    response(incomplete_details={"reason": "max_output_tokens"}), response(output=[]),
    response(output=[{"type": "function_call", "name": "write_file"}]),
    response(output=[{"type": "message", "role": "assistant", "status": "completed", "content": [{"type": "refusal", "refusal": "private"}]}]),
    response(output=[{"type": "message", "role": "user", "status": "completed", "content": []}]),
    response(usage={"input_tokens": -1, "output_tokens": 3}),
    response(usage={"input_tokens": 1, "output_tokens": 5000}),
    response(usage={"input_tokens": 1, "output_tokens": True}),
    response(usage={"input_tokens": 1, "output_tokens": 2, "input_tokens_details": {"cache_write_tokens": 1}}),
    response(usage={"input_tokens": 1, "output_tokens": 2, "output_tokens_details": {"reasoning_tokens": 1}}),
    response(service_tier="priority"),
    b"not JSON", b"x" * 256001,
])
def test_refusal_tool_output_truncation_and_unsupported_billing_fail_closed(value):
    obj = client([{"input_tokens": 100}, value])
    with pytest.raises(ReasoningError):
        obj.complete("system", "packet", SCHEMA)
    assert len(obj._http.calls) == 2


def test_provider_specific_secrets_and_configuration_never_fall_back(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY_FILE", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic-credential")
    with pytest.raises(ReasoningError, match="OPENAI_API_KEY"):
        OpenAIClient(config())
    key_file = tmp_path / "key"; key_file.write_text("synthetic-openai-credential"); key_file.chmod(0o600)
    monkeypatch.setenv("OPENAI_API_KEY_FILE", str(key_file))
    assert load_api_key("OPENAI") == "synthetic-openai-credential"
    key_file.chmod(0o644)
    with pytest.raises(ReasoningError):
        OpenAIClient(config())
    monkeypatch.setenv("OPENAI_API_KEY", "explicit-openai-credential")
    assert OpenAIClient(config())._key == "explicit-openai-credential"
    with pytest.raises(ReasoningError, match="selected provider"):
        OpenAIClient(ClaudeConfig("claude-test", 1, 5, .1), api_key="synthetic")
    with pytest.raises(ReasoningError, match="selected provider"):
        ClaudeClient(config(), api_key="synthetic")


def test_default_cli_uses_openai_and_retains_read_only_state(env, tmp_path, monkeypatch, capsys):
    path = tmp_path / "model.json"; path.write_text(json.dumps(config().__dict__))
    before = fingerprint(env[2]); seen = []
    model = Model({"findings": [], "unknowns": ["Implementation is unverified."], "suggestions": []})
    def create(settings):
        seen.append(settings)
        return model
    monkeypatch.setattr(reasoning_cli, "OpenAIClient", create)
    monkeypatch.setattr(reasoning_cli, "ClaudeClient", lambda *a, **k: pytest.fail("provider fallback"))
    args = ["--db-path", str(env[2].db_path), "--vault-root", str(env[0]), "UsageOS", "Question?",
            "--query", "PostgreSQL", "--ask", "--config", str(path)]
    assert reasoning_cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "MODEL_RESPONSE"
    assert seen == [config()] and fingerprint(env[2]) == before and env[3].calls == []
    path.write_text(json.dumps({**config().__dict__, "model": "claude-test"}))
    assert reasoning_cli.main(args) == 2
    assert len(seen) == 1


def test_exact_key_redaction_and_transport_failure_no_retry():
    value = response(); value["output"][0]["content"][0]["text"] = "synthetic-openai-credential"
    assert client([{"input_tokens": 100}, value]).complete("system", "packet", SCHEMA)[0] == "[REDACTED]"
    obj = client([TimeoutError("private")], retries=2)
    with pytest.raises(ReasoningError, match="no automatic replay"):
        obj.complete("system", "packet", SCHEMA)
    assert len(obj._http.calls) == 1
