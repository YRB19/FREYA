"""Credential-free reads of one explicitly scoped public GitHub run attempt."""
import http.client
from pathlib import Path
import re
import ssl
import time
import urllib.error
import urllib.request
from types import SimpleNamespace

from .projects import ProjectCatalog
from .classifier import redact_for_extraction
from .task_tools import TaskError, decode, encoded, sha256


PROFILE = {"provider": "github_public", "api_version": "2026-03-10", "method": "GET",
           "host": "api.github.com", "endpoint": "/repos/{repository}/actions/runs/{run_id}/attempts/{attempt}",
           "max_requests_per_run": 2, "response_bytes": 256000, "timeout_seconds": 20,
           "retries": 0, "credentials": False, "redirects": False, "proxies": False}
CONCLUSIONS = {"success", "failure", "neutral", "cancelled", "skipped", "timed_out",
               "action_required", "stale", "startup_failure"}


def request(repository, run_id, attempt, head_sha):
    if (not isinstance(repository, str) or
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}", repository) or
            redact_for_extraction(repository) != repository or
            repository.split("/")[1] in {".", ".."} or
            type(run_id) is not int or not 1 <= run_id < 2**63 or
            type(attempt) is not int or not 1 <= attempt <= 1000 or
            not isinstance(head_sha, str) or not re.fullmatch(r"[a-fA-F0-9]{40}", head_sha)):
        raise TaskError("INVALID_GITHUB_RUN_SCOPE")
    return {"repository": repository.lower(), "run_id": run_id, "attempt": attempt, "head_sha": head_sha.lower()}


def validate_request(value):
    if (not isinstance(value, dict) or set(value) != {"repository", "run_id", "attempt", "head_sha"} or
            request(**value) != value):
        raise TaskError("INVALID_GITHUB_RUN_SCOPE")
    return value


def catalog_snapshot(context, project):
    if not isinstance(project, str) or not 1 <= len(project) <= 80:
        raise TaskError("INVALID_SERVICE_PROJECT")
    with context.view._conn_ro() as conn:
        conn.execute("BEGIN")
        catalog = ProjectCatalog(SimpleNamespace(_conn=conn), context.root)
    names = [n for n in catalog.targets if n.casefold() == project.casefold()]
    if len(names) != 1:
        raise TaskError("KNOWN_SERVICE_PROJECT_REQUIRED")
    return {"project": names[0], "catalog_hash": sha256(encoded({"registry_hash": catalog.hash, "targets": catalog.targets}))}


def selection_snapshot(context, project, scope):
    """Local eligibility only; never query remote existence or status."""
    validate_request(scope)
    catalog = catalog_snapshot(context, project)
    return {"project": catalog["project"], "catalog": catalog, "request": dict(scope), "profile": dict(PROFILE)}


def endpoint(scope):
    validate_request(scope)
    return "https://api.github.com" + PROFILE["endpoint"].format(**scope)


def normalize(raw, scope):
    """Discard remote prose/URLs; require all identities before accepting enums."""
    validate_request(scope)
    if (not isinstance(raw, dict) or type(raw.get("id")) is not int or raw["id"] != scope["run_id"] or
            type(raw.get("run_attempt")) is not int or raw["run_attempt"] != scope["attempt"] or
            raw.get("head_sha") != scope["head_sha"] or
            not isinstance(raw.get("repository"), dict) or
            not isinstance(raw["repository"].get("full_name"), str) or
            raw["repository"]["full_name"].casefold() != scope["repository"] or
            raw["repository"].get("private") is not False or
            type(raw.get("workflow_id")) is not int or not 1 <= raw["workflow_id"] < 2**63):
        raise TaskError("GITHUB_RUN_IDENTITY_MISMATCH")
    if raw.get("status") != "completed":
        raise TaskError("GITHUB_RUN_NOT_COMPLETED")
    if not isinstance(raw.get("conclusion"), str) or raw["conclusion"] not in CONCLUSIONS:
        raise TaskError("INVALID_GITHUB_RUN_CONCLUSION")
    return {**scope, "workflow_id": raw["workflow_id"], "status": "completed", "conclusion": raw["conclusion"],
            "html_url": f"https://github.com/{scope['repository']}/actions/runs/{scope['run_id']}/attempts/{scope['attempt']}"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise TaskError("GITHUB_REDIRECT_REFUSED")


def _system_tls():
    # SSLContext construction does not enable SSLKEYLOGFILE. Use OpenSSL's
    # compiled system paths, not SSL_CERT_FILE / SSL_CERT_DIR overrides.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True
    context.keylog_filename = None
    paths = ssl.get_default_verify_paths()
    cafile = paths.openssl_cafile if paths.openssl_cafile and Path(paths.openssl_cafile).is_file() else None
    capath = paths.openssl_capath if paths.openssl_capath and Path(paths.openssl_capath).is_dir() else None
    if not cafile and not capath:
        raise TaskError("GITHUB_SYSTEM_CA_STORE_UNAVAILABLE")
    try:
        context.load_verify_locations(cafile=cafile, capath=capath)
    except OSError:
        raise TaskError("GITHUB_SYSTEM_CA_STORE_UNAVAILABLE") from None
    return context


class GitHubAttemptClient:
    def __init__(self, *, max_requests=2):
        if type(max_requests) is not int or max_requests not in {1, 2}:
            raise TaskError("INVALID_SERVICE_REQUEST_BUDGET")
        self.remaining = max_requests
        self.deadline = time.monotonic() + PROFILE["timeout_seconds"]
        # Explicitly ignore proxy and auth environments; no credential loaders.
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect(),
            urllib.request.HTTPSHandler(context=_system_tls()))

    def _time(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TaskError("GITHUB_DEADLINE_EXCEEDED")
        return remaining

    def fetch(self, scope):
        url = endpoint(scope)
        if self.remaining <= 0:
            raise TaskError("GITHUB_REQUEST_BUDGET_EXCEEDED")
        self.remaining -= 1
        req = urllib.request.Request(url, method="GET", headers={"Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": PROFILE["api_version"], "User-Agent": "freya-public-run-check/1",
            "Accept-Encoding": "identity"})
        try:
            with self.http.open(req, timeout=self._time()) as response:
                if response.status != 200 or response.geturl() != url:
                    raise TaskError("UNEXPECTED_GITHUB_RESPONSE")
                if (response.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json" or
                        response.headers.get("Content-Encoding", "identity").lower() != "identity"):
                    raise TaskError("UNSUPPORTED_GITHUB_RESPONSE_ENCODING")
                chunks, size = [], 0
                while True:
                    self._time()
                    chunk = response.read1(min(16384, PROFILE["response_bytes"] + 1 - size))
                    self._time()
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > PROFILE["response_bytes"]:
                        raise TaskError("GITHUB_RESPONSE_BYTE_BUDGET_EXCEEDED")
            raw = decode(b"".join(chunks))
            return normalize(raw, scope)
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            raise TaskError(f"GITHUB_HTTP_{code}_NO_RETRY") from None
        except (OSError, urllib.error.URLError, http.client.HTTPException):
            raise TaskError("GITHUB_UNAVAILABLE_NO_RETRY") from None
