import pytest

from freya.classifier import redact_for_extraction, scan_for_secrets


@pytest.mark.parametrize("assignment", [
    'api_key="sk-abcdefghijklmnopqrstuvwx"',
    "api_key=sk-abcdefghijklmnopqrstuvwx",
    "TOKEN: abcdefghijklmnop.abcdefgh",
])
def test_quoted_and_unquoted_credentials_are_detected_and_redacted(tmp_path, assignment):
    path = tmp_path / "snippet.md"
    path.write_text(assignment)
    assert scan_for_secrets(path) == [(1, "generic_api_key")]
    assert redact_for_extraction(assignment) == "[REDACTED:generic_api_key]"


def test_environment_reference_is_preserved():
    text = "api_key=${MY_CONFIGURED_API_TOKEN}"
    assert redact_for_extraction(text) == text


@pytest.mark.parametrize("prefix", ["sk-ant-api03-", "sk-ant-usr-", "sk-proj-"])
def test_bare_provider_keys_are_redacted_without_an_assignment(tmp_path, prefix):
    credential = prefix + "x" * 48
    text = "Use this credential: " + credential
    path = tmp_path / "chat.md"
    path.write_text(text)
    assert scan_for_secrets(path) == [(1, "provider_api_key")]
    assert credential not in redact_for_extraction(text)
