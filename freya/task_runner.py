"""Dispatch only two fixed task schemas; each backend validates its own contract."""
from .task_tools import MAX_PLAN_BYTES, TaskError, decode
from .tasks import TaskService
from .terminal_tasks import JsonCheckService, SCHEMA


class TaskRunner:
    def __init__(self, db_path, vault_root, task_dir, *, create_workspace=True):
        self.brief = TaskService(db_path, vault_root, task_dir, create_workspace=create_workspace)
        self.check = JsonCheckService(self.brief.context, self.brief.workspace)

    def prepare(self, *args, **kwargs):
        return self.brief.prepare(*args, **kwargs)

    def prepare_check(self, project, paths):
        return self.check.prepare(project, paths)

    def _backend(self, task_id):
        with self.brief.workspace.task(task_id) as handle:
            raw, _ = handle.read("plan.json", MAX_PLAN_BYTES)
            record = decode(raw) if raw is not None else None
            if not isinstance(record, dict) or not isinstance(record.get("plan"), dict):
                raise TaskError("INVALID_TASK_PLAN")
            schema = record["plan"].get("schema")
        # Routing grants no authority. The backend re-reads and strictly checks
        # the plan under its lease before any operation, including the hash.
        if schema == "freya.brief-task.v1":
            return self.brief
        if schema == SCHEMA:
            return self.check
        raise TaskError("UNSUPPORTED_TASK_PLAN")

    def inspect(self, task_id):
        return self._backend(task_id).inspect(task_id)

    def run(self, task_id, expected_plan):
        return self._backend(task_id).run(task_id, expected_plan)

    def verify(self, task_id):
        return self._backend(task_id).verify(task_id)

    def recover(self, task_id, expected_plan):
        return self._backend(task_id).recover(task_id, expected_plan)
