"""Credential URL scanning must remain bounded on long non-URL text."""

def test_long_token_like_lines_are_scanned_and_redacted_within_a_bounded_runtime(tmp_path):
    import subprocess
    import sys
    source = tmp_path / "large.txt"
    source.write_text("a-" * 250000 + "\nhttps://owner:password@example.invalid/path\n")
    code = ("from pathlib import Path; import sys; from freya.classifier import scan_for_secrets,redact_for_extraction; "
            "p=Path(sys.argv[1]); hits=scan_for_secrets(p); assert hits==[(2,'basic_auth_url')]; "
            "clean=redact_for_extraction(p.read_text()); assert 'password' not in clean")
    result = subprocess.run([sys.executable, "-c", code, str(source)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr

