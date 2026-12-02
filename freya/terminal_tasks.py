"""Durable create-only reports for the fixed registered-repository JSON check."""
import os
import re
import time
import uuid

from . import json_check, terminal
from .review import _redact
from .task_tools import TaskError, MAX_ARTIFACT_BYTES, MAX_PLAN_BYTES, decode, encoded, sha256
from .tasks import _events, _record
from .task_selection import validate_selection


SCHEMA = "freya.json-check-task.v1"
SELECTED_SCHEMA = "freya.json-check-task.v2"
SERVICE_SELECTED_SCHEMA = "freya.json-check-task.v3"
ARTIFACT = "check.json"
TOOLS = [
    {"name": "repository_json", "effect": "read_only", "max_calls_per_run": 3,
     "input_schema": {"type": "object", "additionalProperties": False,
         "properties": {"project": {"type": "string", "minLength": 1, "maxLength": 80},
                        "paths": {"type": "array", "minItems": 1, "maxItems": 25, "uniqueItems": True,
                                  "items": {"type": "string", "minLength": 1, "maxLength": 400}}},
         "required": ["project", "paths"]}},
    {"name": "json_validate", "effect": "fixed_subprocess", "max_calls_per_run": 1,
     "input_schema": {"type": "array", "minItems": 1, "maxItems": 25,
         "items": {"type": "object", "additionalProperties": False,
             "properties": {"path": {"type": "string", "maxLength": 400},
                            "data": {"type": "string", "contentEncoding": "base64", "maxLength": 85336}},
             "required": ["path", "data"]}}},
    {"name": "create_check_report", "effect": "create_one_file", "max_calls_per_run": 1,
     "input_schema": {"type": "object", "additionalProperties": False,
         "properties": {"filename": {"type": "string", "enum": [ARTIFACT]},
                        "content": {"type": "string", "maxLength": MAX_ARTIFACT_BYTES}},
         "required": ["filename", "content"]}},
    {"name": "verify_check_report", "effect": "read_only", "max_calls_per_run": 1,
     "input_schema": {"type": "object", "additionalProperties": False,
         "properties": {"filename": {"type": "string", "enum": [ARTIFACT]},
                        "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"}},
         "required": ["filename", "sha256"]}},
]
TRANSITIONS = {
    "PREPARED": {"STARTED"},
    "STARTED": {"PROCESS_STARTED", "FAILED", "RECOVERY_REQUIRED", "ROLLED_BACK"},
    "PROCESS_STARTED": {"CREATED", "FAILED", "RECOVERY_REQUIRED", "ROLLED_BACK"},
    "CREATED": {"SUCCEEDED", "FAILED", "RECOVERY_REQUIRED", "ROLLED_BACK"},
    "SUCCEEDED": {"RECOVERY_REQUIRED"}, "FAILED": {"RECOVERY_REQUIRED"},
    "RECOVERY_REQUIRED": {"ROLLED_BACK"}, "ROLLED_BACK": set(),
}


def _record_check(handle, events, digest, state, **detail):
    _record(handle, events, digest, state, transitions=TRANSITIONS, **detail)


def _created(events):
    return next((e["detail"] for e in reversed(events) if e["state"] == "CREATED"), None)


def _integrity(handle, events):
    created = _created(events)
    if created is None:
        raise TaskError("NO_RECORDED_ARTIFACT_OWNERSHIP")
    data, identity = handle.read(ARTIFACT, MAX_ARTIFACT_BYTES)
    if (data is None or identity != created.get("ownership") or len(data) != created.get("bytes") or
            sha256(data) != created.get("sha256")):
        raise TaskError("ARTIFACT_VERIFICATION_FAILED")
    return decode(data), {"sha256": sha256(data), "bytes": len(data), "read_back": "MATCH"}


class JsonCheckService:
    def __init__(self, context, workspace):
        self.context, self.workspace = context, workspace

    def prepare(self, project, paths, *, selection=None):
        manifest, _ = json_check.snapshot(self.context, project, paths)
        if selection is not None:
            validate_selection(selection, tool="json-check", snapshot=sha256(encoded(manifest)), binding={
                "project": manifest["project"], "paths": [f["path"] for f in manifest["files"]]})
        task_id = "task-" + uuid.uuid4().hex
        plan = {"schema": SCHEMA, "task_id": task_id, "vault_root": str(self.context.root),
                "manifest": manifest, "profile": terminal.profile(), "tools": TOOLS,
                "artifact": {"filename": ARTIFACT, "max_bytes": MAX_ARTIFACT_BYTES}}
        if selection is not None:
            plan.update(schema=SELECTED_SCHEMA if selection["schema"] == "freya.task-selection.v1" else SERVICE_SELECTED_SCHEMA,
                        selection=selection)
        digest = sha256(encoded(plan))
        raw = encoded({"plan": plan, "plan_hash": digest})
        if len(raw) > MAX_PLAN_BYTES:
            raise TaskError("TASK_PLAN_BYTE_BUDGET_EXCEEDED")
        self.workspace.new(task_id)
        with self.workspace.task(task_id) as handle:
            handle.create("plan.json", raw)
            _record_check(handle, [], digest, "PREPARED")
        return _redact({"task_id": task_id, "plan_hash": digest, "status": "PREPARED", "plan": plan,
                        "model_called": False, "canonical_operations": 0,
                        "effect": "Prepared fixed JSON check; no subprocess or report created."})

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
        selected = plan["schema"] in {SELECTED_SCHEMA, SERVICE_SELECTED_SCHEMA}
        fields = {"schema", "task_id", "vault_root", "manifest", "profile", "tools", "artifact"} | ({"selection"} if selected else set())
        if (set(plan) != fields or plan["schema"] not in {SCHEMA, SELECTED_SCHEMA, SERVICE_SELECTED_SCHEMA} or plan["task_id"] != task_id or plan["tools"] != TOOLS or
                plan["artifact"] != {"filename": ARTIFACT, "max_bytes": MAX_ARTIFACT_BYTES}):
            raise TaskError("UNSUPPORTED_TASK_PLAN")
        if plan["vault_root"] != str(self.context.root):
            raise TaskError("TASK_VAULT_MISMATCH")
        manifest = plan["manifest"]
        if (not isinstance(manifest, dict) or set(manifest) != {"project", "catalog_hash", "files"} or
                not isinstance(manifest["files"], list) or not 1 <= len(manifest["files"]) <= terminal.LIMITS["files"] or
                any(not isinstance(f, dict) or set(f) != {"path", "repository", "repository_identity", "identity", "bytes", "sha256"}
                    for f in manifest["files"])):
            raise TaskError("INVALID_JSON_CHECK_MANIFEST")
        if selected:
            validate_selection(plan["selection"], tool="json-check", snapshot=sha256(encoded(manifest)), binding={
                "project": manifest["project"], "paths": [f["path"] for f in manifest["files"]]},
                schema="freya.task-selection.v2" if plan["schema"] == SERVICE_SELECTED_SCHEMA else "freya.task-selection.v1")
        return plan, digest, _events(handle, digest, TRANSITIONS)

    def _current(self, plan):
        manifest = plan["manifest"]
        current, bodies = json_check.snapshot(self.context, manifest["project"], [f["path"] for f in manifest["files"]])
        if encoded(current) != encoded(manifest):
            raise TaskError("STALE_SOURCE_OR_CATALOG")
        return bodies

    def _result(self, task_id, digest, journal, **extra):
        return {"task_id": task_id, "plan_hash": digest, "status": journal[-1]["state"],
                "artifact_path": str(self.workspace.root / task_id / ARTIFACT), "canonical_operations": 0,
                "authority": "LOCAL_JSON_CHECK_ONLY", "model_called": False, **extra}

    def inspect(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id)
            return self._result(task_id, digest, events, plan=plan, events=events,
                                current_source_freshness="NOT_CHECKED")

    def run(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id, expected_plan)
            state = events[-1]["state"]
            if state in {"SUCCEEDED", "FAILED"}:
                try:
                    integrity = _integrity(handle, events)[1] if _created(events) is not None else None
                    # A failed launch owns no report. Unknown files still require inspection.
                    if integrity is None and handle.read(ARTIFACT, MAX_ARTIFACT_BYTES)[0] is not None:
                        raise TaskError("UNOWNED_ARTIFACT")
                except Exception:
                    _record_check(handle, events, digest, "RECOVERY_REQUIRED", code="COMPLETED_ARTIFACT_CHANGED")
                    return self._result(task_id, digest, events)
                return self._result(task_id, digest, events, replayed=True, verification=integrity,
                                    current_source_freshness="NOT_RECHECKED")
            if state in {"STARTED", "PROCESS_STARTED", "CREATED"}:
                _record_check(handle, events, digest, "RECOVERY_REQUIRED", code="INTERRUPTED_NO_AUTOMATIC_REPLAY")
                return self._result(task_id, digest, events)
            if state == "RECOVERY_REQUIRED":
                return self._result(task_id, digest, events)
            if state != "PREPARED":
                raise TaskError("TASK_TERMINAL_PREPARE_NEW_TASK")
            started, write_attempted = time.monotonic(), False
            _record_check(handle, events, digest, "STARTED")
            try:
                if plan["profile"] != terminal.profile():
                    raise TaskError("TERMINAL_PROFILE_OR_INTERPRETER_CHANGED")
                bodies = self._current(plan)
                stdout, process = terminal.execute(json_check.payload(plan["manifest"], bodies), handle.lease_fd,
                    lambda pid: _record_check(handle, events, digest, "PROCESS_STARTED", pid=pid))
                expected = json_check.expected_report(plan["manifest"], bodies)
                valid = all(f["code"] == "VALID" for f in expected["files"])
                if encoded(decode(stdout)) != encoded(expected) or process["exit_code"] != (0 if valid else 1):
                    raise TaskError("TERMINAL_RESULT_VERIFICATION_FAILED")
                self._current(plan)
                report = {"schema": "freya.json-check-artifact.v1", "task_id": task_id, "plan_hash": digest,
                          "project": plan["manifest"]["project"], "result": expected, "process": process,
                          "authority": "LOCAL_JSON_CHECK_ONLY"}
                data = encoded(report)
                write_attempted = True
                ownership = handle.create(ARTIFACT, data)
                _record_check(handle, events, digest, "CREATED", ownership=ownership, sha256=sha256(data), bytes=len(data))
                saved, integrity = _integrity(handle, events)
                if encoded(saved) != data:
                    raise TaskError("ARTIFACT_VERIFICATION_FAILED")
                self._current(plan)
                _record_check(handle, events, digest, "SUCCEEDED" if valid else "FAILED",
                              code="ALL_JSON_VALID" if valid else "JSON_VALIDATION_FAILED", verification=integrity,
                              source_freshness="SOURCE_MATCH", independent_result="MATCH",
                              elapsed_ms=round((time.monotonic() - started) * 1000),
                              tool_calls={t["name"]: (3 if t["name"] == "repository_json" else 1) for t in TOOLS})
            except Exception as exc:
                code = ("ARTIFACT_ALREADY_EXISTS" if isinstance(exc, FileExistsError) else
                        str(exc) if isinstance(exc, TaskError) else "TASK_TOOL_FAILED_DETAILS_WITHHELD")
                uncertain = write_attempted or isinstance(exc, terminal.TerminalCleanupError)
                _record_check(handle, events, digest, "RECOVERY_REQUIRED" if uncertain else "FAILED", code=code)
            return self._result(task_id, digest, events, receipt=events[-1]["detail"], replayed=False)

    def verify(self, task_id):
        with self.workspace.task(task_id) as handle:
            plan, digest, events = self._load(handle, task_id)
            report, integrity = _integrity(handle, events)
            expected = json_check.expected_report(plan["manifest"], self._current(plan))
            if (report.get("result") != expected or report.get("task_id") != task_id or report.get("plan_hash") != digest):
                raise TaskError("TERMINAL_RESULT_VERIFICATION_FAILED")
            return self._result(task_id, digest, events, verification={**integrity, "source_freshness": "SOURCE_MATCH",
                                "independent_result": "MATCH"}, effect="Read-only verification; journal unchanged.")

    def recover(self, task_id, expected_plan):
        if expected_plan is None:
            raise TaskError("EXPECTED_PLAN_HASH_REQUIRED")
        with self.workspace.task(task_id) as handle:
            _, digest, events = self._load(handle, task_id, expected_plan)
            if events[-1]["state"] not in {"RECOVERY_REQUIRED", "STARTED", "PROCESS_STARTED", "CREATED"}:
                raise TaskError("TASK_NOT_RECOVERABLE")
            data, _ = handle.read(ARTIFACT, MAX_ARTIFACT_BYTES)
            if data is not None:
                if _created(events) is None:
                    raise TaskError("OWNERSHIP_UNCONFIRMED_MANUAL_INSPECTION_REQUIRED")
                _integrity(handle, events)
                # Private workspace requires cooperative exclusive ownership, as
                # with brief recovery; this is not an OS atomic compare/unlink.
                os.unlink(ARTIFACT, dir_fd=handle.fd)
                os.fsync(handle.fd)
            _record_check(handle, events, digest, "ROLLED_BACK", artifact="REMOVED" if data is not None else "ABSENT")
            return self._result(task_id, digest, events)
