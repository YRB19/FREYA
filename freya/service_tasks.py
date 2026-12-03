"""Fixed public GitHub attempt reports with local ownership and fresh read-back."""
import os
import re
import time
import uuid

from . import github_check
from .review import _redact
from .task_tools import TaskError, MAX_ARTIFACT_BYTES, MAX_PLAN_BYTES, decode, encoded, sha256
from .tasks import _events, _record
from .task_selection import validate_selection
from .service_retries import GitHubRetries, SCHEMA as RETRY_SCHEMA


SCHEMA = "freya.github-check-task.v1"
SELECTED_SCHEMA = "freya.github-check-task.v2"
ARTIFACT = "service.json"
AUTHORITY = "REMOTE_GITHUB_METADATA_ONLY"
TOOLS = [
    {"name": "github_public_attempt", "effect": "read_only_https", "max_calls_per_run": 2,
     "input_schema": {"type": "object", "additionalProperties": False,
         "properties": {"repository": {"type": "string", "maxLength": 140},
                        "run_id": {"type": "integer", "minimum": 1},
                        "attempt": {"type": "integer", "minimum": 1, "maximum": 1000},
                        "head_sha": {"type": "string", "pattern": "^[a-f0-9]{40}$"}},
         "required": ["repository", "run_id", "attempt", "head_sha"]}},
    {"name": "create_service_report", "effect": "create_one_file", "max_calls_per_run": 1,
     "input_schema": {"type": "object", "additionalProperties": False,
         "properties": {"filename": {"type": "string", "enum": [ARTIFACT]},
                        "content": {"type": "string", "maxLength": MAX_ARTIFACT_BYTES}},
         "required": ["filename", "content"]}},
    {"name": "verify_service_report", "effect": "read_only", "max_calls_per_run": 1,
     "input_schema": {"type": "object", "additionalProperties": False,
         "properties": {"filename": {"type": "string", "enum": [ARTIFACT]},
                        "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"}},
         "required": ["filename", "sha256"]}},
]
TRANSITIONS = {"PREPARED": {"STARTED"}, "STARTED": {"CREATED", "FAILED", "RECOVERY_REQUIRED", "ROLLED_BACK"},
               "CREATED": {"SUCCEEDED", "FAILED", "RECOVERY_REQUIRED", "ROLLED_BACK"},
               "SUCCEEDED": {"RECOVERY_REQUIRED"}, "FAILED": {"RECOVERY_REQUIRED"},
               "RECOVERY_REQUIRED": {"ROLLED_BACK"}, "ROLLED_BACK": set()}


def _record_service(handle, events, digest, state, **detail):
    _record(handle, events, digest, state, transitions=TRANSITIONS, **detail)


def _created(events):
    return next((e["detail"] for e in reversed(events) if e["state"] == "CREATED"), None)


def _integrity(handle, events, plan, digest):
    created = _created(events)
    if created is None:
        raise TaskError("NO_RECORDED_ARTIFACT_OWNERSHIP")
    raw, identity = handle.read(ARTIFACT, MAX_ARTIFACT_BYTES)
    if (raw is None or identity != created.get("ownership") or len(raw) != created.get("bytes") or
            sha256(raw) != created.get("sha256")):
        raise TaskError("ARTIFACT_VERIFICATION_FAILED")
    report = decode(raw)
    fields = {"schema", "task_id", "plan_hash", "project", "result", "authority"}
    if (not isinstance(report, dict) or set(report) != fields or
            report["schema"] != "freya.github-check-artifact.v1" or report["task_id"] != plan["task_id"] or
            report["plan_hash"] != digest or report["project"] != plan["catalog"]["project"] or
            report["authority"] != AUTHORITY):
        raise TaskError("SERVICE_RESULT_VERIFICATION_FAILED")
    result = report["result"]
    if (not isinstance(result, dict) or set(result) != set(plan["request"]) | {"workflow_id", "status", "conclusion", "html_url"}):
        raise TaskError("SERVICE_RESULT_VERIFICATION_FAILED")
    reconstructed = github_check.normalize({"id": result.get("run_id"), "run_attempt": result.get("attempt"),
        "head_sha": result.get("head_sha"), "repository": {"full_name": result.get("repository"), "private": False},
        "workflow_id": result.get("workflow_id"), "status": result.get("status"), "conclusion": result.get("conclusion")}, plan["request"])
    if result != reconstructed:
        raise TaskError("SERVICE_RESULT_VERIFICATION_FAILED")
    return report, {"sha256": sha256(raw), "bytes": len(raw), "read_back": "MATCH"}


class GitHubCheckService:
    def __init__(self, context, workspace):
        self.context, self.workspace = context, workspace
        self.retries = GitHubRetries(self)

    def prepare(self, project, repository, run_id, attempt, head_sha, *, selection=None):
        scope = github_check.request(repository, run_id, attempt, head_sha)
        catalog = github_check.catalog_snapshot(self.context, project)
        profile = dict(github_check.PROFILE)
        if selection is not None:
            snapshot = {"project": catalog["project"], "catalog": catalog, "request": scope, "profile": profile}
            validate_selection(selection, tool="github-check", snapshot=sha256(encoded(snapshot)),
                               binding={"project": catalog["project"], "github": scope}, schema="freya.task-selection.v2")
        task_id = "task-" + uuid.uuid4().hex
        plan = {"schema": SCHEMA, "task_id": task_id, "vault_root": str(self.context.root),
                "catalog": catalog, "request": scope, "profile": profile, "tools": TOOLS,
                "artifact": {"filename": ARTIFACT, "max_bytes": MAX_ARTIFACT_BYTES},
                "expectation": "success", "scope_authority": "OPERATOR_SUPPLIED_REMOTE_SCOPE"}
        if selection is not None:
            plan.update(schema=SELECTED_SCHEMA, selection=selection)
        digest = sha256(encoded(plan))
        raw = encoded({"plan": plan, "plan_hash": digest})
        if len(raw) > MAX_PLAN_BYTES:
            raise TaskError("TASK_PLAN_BYTE_BUDGET_EXCEEDED")
        self.workspace.new(task_id)
        with self.workspace.task(task_id) as handle:
            handle.create("plan.json", raw)
            _record_service(handle, [], digest, "PREPARED")
        return self._result(task_id, digest, [{"state": "PREPARED"}], plan=plan,
                            effect="Offline service preview; no network request or report created.")

    def _load(self, handle, task_id, expected=None):
        if expected is not None and (not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected)):
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        raw, _ = handle.read("plan.json", MAX_PLAN_BYTES)
        record = decode(raw) if raw is not None else None
        if not isinstance(record, dict) or set(record) != {"plan", "plan_hash"}:
            raise TaskError("INVALID_TASK_PLAN")
        plan, digest = record["plan"], record["plan_hash"]
        if not isinstance(plan, dict) or sha256(encoded(plan)) != digest or (expected is not None and expected != digest):
            raise TaskError("TASK_PLAN_HASH_MISMATCH")
        if not isinstance(plan.get("schema"), str):
            raise TaskError("UNSUPPORTED_TASK_PLAN")
        selected = plan["schema"] == SELECTED_SCHEMA
        retried = plan["schema"] == RETRY_SCHEMA
        fields = {"schema", "task_id", "vault_root", "catalog", "request", "profile", "tools", "artifact", "expectation", "scope_authority"} | ({"selection"} if selected else set()) | ({"retry"} if retried else set())
        if (set(plan) != fields or plan["schema"] not in {SCHEMA, SELECTED_SCHEMA, RETRY_SCHEMA} or plan["task_id"] != task_id or
                plan["tools"] != TOOLS or plan["profile"] != github_check.PROFILE or
                plan["artifact"] != {"filename": ARTIFACT, "max_bytes": MAX_ARTIFACT_BYTES} or
                plan["expectation"] != "success" or plan["scope_authority"] != "OPERATOR_SUPPLIED_REMOTE_SCOPE"):
            raise TaskError("UNSUPPORTED_TASK_PLAN")
        if plan["vault_root"] != str(self.context.root):
            raise TaskError("TASK_VAULT_MISMATCH")
        catalog = plan["catalog"]
        if (not isinstance(catalog, dict) or set(catalog) != {"project", "catalog_hash"} or
                not isinstance(catalog["project"], str) or not 1 <= len(catalog["project"]) <= 80 or
                not isinstance(catalog["catalog_hash"], str) or not re.fullmatch(r"[a-f0-9]{64}", catalog["catalog_hash"])):
            raise TaskError("INVALID_SERVICE_CATALOG")
        github_check.validate_request(plan["request"])
        if selected:
            snapshot = {"project": catalog["project"], "catalog": catalog, "request": plan["request"], "profile": plan["profile"]}
            validate_selection(plan["selection"], tool="github-check", snapshot=sha256(encoded(snapshot)),
                               binding={"project": catalog["project"], "github": plan["request"]}, schema="freya.task-selection.v2")
        if retried:
            self.retries.validate(plan)
        return plan, digest, _events(handle, digest, TRANSITIONS)

    def _current(self, plan):
        if github_check.catalog_snapshot(self.context, plan["catalog"]["project"]) != plan["catalog"]:
            raise TaskError("STALE_SERVICE_CATALOG")

    def _result(self, task_id, digest, journal, **extra):
        return _redact({"task_id": task_id, "plan_hash": digest, "status": journal[-1]["state"],
                "artifact_path": str(self.workspace.root / task_id / ARTIFACT), "canonical_operations": 0,
                "remote_writes": 0, "authority": AUTHORITY, "model_called": False, **extra})

    def inspect(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id)
            journal_hash = sha256(encoded(events))
            with self.workspace.task(task_id, control=True) as control:
                successor = self.retries.claim(control, {'task_id': task_id, 'plan_hash': digest, 'journal_hash': journal_hash})
            return self._result(task_id, digest, events, plan=plan, events=events, remote_freshness="NOT_CHECKED",
                                journal_hash=journal_hash, retry_successor=successor)

    def run(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id) as handle:
            return self._run_locked(handle, task_id, expected_plan)

    def _run_locked(self, handle, task_id, expected_plan):
        plan, digest, events = self._load(handle, task_id, expected_plan)
        state = events[-1]["state"]
        if state in {"SUCCEEDED", "FAILED"}:
            try:
                integrity = _integrity(handle, events, plan, digest)[1] if _created(events) else None
                if integrity is None and handle.read(ARTIFACT, MAX_ARTIFACT_BYTES)[0] is not None:
                    raise TaskError("UNOWNED_ARTIFACT")
            except Exception:
                _record_service(handle, events, digest, "RECOVERY_REQUIRED", code="COMPLETED_ARTIFACT_CHANGED")
                return self._result(task_id, digest, events)
            return self._result(task_id, digest, events, replayed=True, verification=integrity, remote_freshness="NOT_RECHECKED")
        if state in {"STARTED", "CREATED"}:
            _record_service(handle, events, digest, "RECOVERY_REQUIRED", code="INTERRUPTED_NO_AUTOMATIC_REPLAY")
            return self._result(task_id, digest, events)
        if state == "RECOVERY_REQUIRED":
            return self._result(task_id, digest, events)
        if state != "PREPARED":
            raise TaskError("TASK_TERMINAL_PREPARE_NEW_TASK")
        if plan["schema"] == RETRY_SCHEMA:
            with self.retries.guard(plan, digest):
                return self._execute_locked(handle, plan, digest, events)
        return self._execute_locked(handle, plan, digest, events)

    def _execute_locked(self, handle, plan, digest, events):
        task_id = plan["task_id"]
        started, write_attempted = time.monotonic(), False
        _record_service(handle, events, digest, "STARTED")
        try:
            self._current(plan)
            client = github_check.GitHubAttemptClient()
            result = client.fetch(plan["request"])
            report = {"schema": "freya.github-check-artifact.v1", "task_id": task_id, "plan_hash": digest,
                      "project": plan["catalog"]["project"], "result": result, "authority": AUTHORITY}
            data = encoded(report)
            write_attempted = True
            ownership = handle.create(ARTIFACT, data)
            _record_service(handle, events, digest, "CREATED", ownership=ownership, sha256=sha256(data), bytes=len(data))
            saved, integrity = _integrity(handle, events, plan, digest)
            if encoded(saved) != data or saved["result"] != client.fetch(plan["request"]):
                raise TaskError("REMOTE_GITHUB_RESULT_CHANGED")
            self._current(plan)
            passed = result["conclusion"] == plan["expectation"]
            _record_service(handle, events, digest, "SUCCEEDED" if passed else "FAILED",
                code="EXPECTED_CONCLUSION_MATCH" if passed else "GITHUB_CONCLUSION_NOT_SUCCESS", verification=integrity,
                remote_freshness="MATCH", independent_fetch="MATCH", remote_requests=2,
                elapsed_ms=round((time.monotonic() - started) * 1000), tool_calls={t["name"]: t["max_calls_per_run"] for t in TOOLS})
        except Exception as exc:
            code = ("ARTIFACT_ALREADY_EXISTS" if isinstance(exc, FileExistsError) else str(exc)
                    if isinstance(exc, TaskError) else "SERVICE_TOOL_FAILED_DETAILS_WITHHELD")
            _record_service(handle, events, digest, "RECOVERY_REQUIRED" if write_attempted else "FAILED", code=code)
        return self._result(task_id, digest, events, receipt=events[-1]["detail"], replayed=False)

    def verify(self, task_id):
        with self.workspace.task(task_id) as handle:
            return self._verify_locked(handle, task_id)

    def _verify_locked(self, handle, task_id):
        plan, digest, events = self._load(handle, task_id)
        if plan["schema"] == RETRY_SCHEMA:
            with self.retries.guard(plan, digest):
                return self._verify_plan(handle, plan, digest, events)
        return self._verify_plan(handle, plan, digest, events)

    def _verify_plan(self, handle, plan, digest, events):
        task_id = plan["task_id"]
        report, integrity = _integrity(handle, events, plan, digest)
        self._current(plan)
        current = github_check.GitHubAttemptClient(max_requests=1).fetch(plan["request"])
        if report["result"] != current:
            raise TaskError("REMOTE_GITHUB_RESULT_CHANGED")
        self._current(plan)
        return self._result(task_id, digest, events, verification={**integrity, "remote_freshness": "MATCH", "independent_fetch": "MATCH"},
                            effect="Read-only local/remote verification; journal unchanged.")

    def recover(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id, expected_plan)
            if events[-1]["state"] not in {"STARTED", "CREATED", "RECOVERY_REQUIRED"}:
                raise TaskError("TASK_NOT_RECOVERABLE")
            data, _ = handle.read(ARTIFACT, MAX_ARTIFACT_BYTES)
            if data is not None:
                if not _created(events):
                    raise TaskError("OWNERSHIP_UNCONFIRMED_MANUAL_INSPECTION_REQUIRED")
                _integrity(handle, events, plan, digest)
                os.unlink(ARTIFACT, dir_fd=handle.fd)
                os.fsync(handle.fd)
            _record_service(handle, events, digest, "ROLLED_BACK", artifact="REMOVED" if data is not None else "ABSENT")
            return self._result(task_id, digest, events)
