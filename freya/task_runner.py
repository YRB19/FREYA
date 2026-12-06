"""Dispatch fixed local/service tasks with operator-scoped goal selection."""
from .task_tools import MAX_PLAN_BYTES, TaskError, decode
from .tasks import TaskService
from .terminal_tasks import JsonCheckService, SCHEMA, SELECTED_SCHEMA, SERVICE_SELECTED_SCHEMA
from .task_selection import prepare_goal
from .service_tasks import GitHubCheckService, SCHEMA as SERVICE_SCHEMA, SELECTED_SCHEMA as SELECTED_SERVICE_SCHEMA
from .task_sequences import SequenceService, SCHEMA as SEQUENCE_SCHEMA, MODEL_SCHEMA, CANCELLABLE_SCHEMAS
from .service_retries import SCHEMA as RETRY_SCHEMA
from .restart_coordination import RestartCoordinator, SCHEMA as RESTART_SCHEMA
from .execution_queue import ExecutionQueue, SCHEMA as EXECUTION_SCHEMA
from .queue_scheduling import ScheduledExecutionQueue, SCHEMA as SCHEDULED_EXECUTION_SCHEMA


class TaskRunner:
    def __init__(self, db_path, vault_root, task_dir, *, create_workspace=True):
        self.brief = TaskService(db_path, vault_root, task_dir, create_workspace=create_workspace)
        self.check = JsonCheckService(self.brief.context, self.brief.workspace)
        self.github = GitHubCheckService(self.brief.context, self.brief.workspace)
        self.sequence = SequenceService(self)
        self.restart = RestartCoordinator(self)
        self.execution = ExecutionQueue(self)
        self.scheduled_execution = ScheduledExecutionQueue(self)

    def prepare(self, *args, **kwargs):
        return self.brief.prepare(*args, **kwargs)

    def prepare_check(self, project, paths):
        return self.check.prepare(project, paths)

    def prepare_goal(self, *args, **kwargs):
        return prepare_goal(self, *args, **kwargs)

    def prepare_github(self, project, repository, run_id, attempt, head_sha):
        return self.github.prepare(project, repository, run_id, attempt, head_sha)

    def prepare_retry(self, source_id, expected_plan, expected_journal):
        return self.github.retries.prepare(source_id, expected_plan, expected_journal)

    def prepare_sequence(self, project, goal, steps, **kwargs):
        return self.sequence.prepare(project, goal, steps, **kwargs)

    def prepare_continuation(self, source_id, expected_plan, expected_journal, *, repeatable=False, replacement_aware=False, continued_replacement=False, claimed=False):
        if any(type(v) is not bool for v in (repeatable, replacement_aware, continued_replacement, claimed)) or sum((repeatable, replacement_aware, continued_replacement, claimed)) > 1:
            raise TaskError("INVALID_CONTINUATION_POLICY")
        service = self.sequence.claimed_continuation if claimed else self.sequence.post_replacement_continuation if continued_replacement else self.sequence.replacement_continuation if replacement_aware else self.sequence.repeated if repeatable else self.sequence.continuation
        return service.prepare(source_id, expected_plan, expected_journal)

    def prepare_replacement(self, source_id, expected_plan, expected_journal, candidate, *, repeatable=False, continued=False):
        if type(repeatable) is not bool or type(continued) is not bool or (repeatable and continued):
            raise TaskError("INVALID_REPLACEMENT_POLICY")
        service = self.sequence.continued_replacement if continued else self.sequence.repeated_replacement if repeatable else self.sequence.replacement
        return service.prepare(source_id, expected_plan, expected_journal, candidate)

    def prepare_restart(self, sources):
        return self.restart.prepare(sources)

    def prepare_execution(self, targets, *, priorities=None, max_seconds=None):
        if priorities is not None or max_seconds is not None:
            return self.scheduled_execution.prepare(targets,priorities=priorities,max_seconds=max_seconds)
        return self.execution.prepare(targets)

    def report_queues(self, queue_ids):
        from .queue_reporting import report
        return report(self, queue_ids)

    def reconcile(self, task_id):
        backend = self._backend(task_id)
        return (backend if backend in (self.restart,self.execution,self.scheduled_execution) else self.sequence).reconcile(task_id)

    def _backend(self, task_id, *, control=False):
        with self.brief.workspace.task(task_id,control=control) as handle:
            raw, _ = handle.read("plan.json", MAX_PLAN_BYTES)
            record = decode(raw) if raw is not None else None
            if not isinstance(record, dict) or not isinstance(record.get("plan"), dict):
                raise TaskError("INVALID_TASK_PLAN")
            schema = record["plan"].get("schema")
        # Routing grants no authority. The backend re-reads and strictly checks
        # the plan under its lease before any operation, including the hash.
        if not isinstance(schema, str):
            raise TaskError("UNSUPPORTED_TASK_PLAN")
        if schema in {"freya.brief-task.v1", "freya.brief-task.v2", "freya.brief-task.v3"}:
            return self.brief
        if schema in {SCHEMA, SELECTED_SCHEMA, SERVICE_SELECTED_SCHEMA}:
            return self.check
        if schema in {SERVICE_SCHEMA, SELECTED_SERVICE_SCHEMA, RETRY_SCHEMA}:
            return self.github
        if schema == RESTART_SCHEMA:
            return self.restart
        if schema == EXECUTION_SCHEMA:
            return self.execution
        if schema == SCHEDULED_EXECUTION_SCHEMA:
            return self.scheduled_execution
        if schema in {SEQUENCE_SCHEMA, MODEL_SCHEMA, *CANCELLABLE_SCHEMAS}:
            return self.sequence
        raise TaskError("UNSUPPORTED_TASK_PLAN")

    def inspect(self, task_id):
        return self._backend(task_id).inspect(task_id)

    def run(self, task_id, expected_plan):
        return self._backend(task_id).run(task_id, expected_plan)

    def verify(self, task_id):
        return self._backend(task_id).verify(task_id)

    def recover(self, task_id, expected_plan):
        return self._backend(task_id).recover(task_id, expected_plan)

    def cancel(self, task_id, expected_plan):
        backend = self._backend(task_id,control=True)
        return (backend if backend in (self.restart,self.execution,self.scheduled_execution) else self.sequence).cancel(task_id, expected_plan)
