"""Inspected replacement preserves history and cannot retry completed or uncertain work."""
import json
import pytest
from freya.task_tools import TaskError, TaskHandle, encoded
from test_task_sequences import runner, env, wire, child, bind, run, folder, rewrite, settings
from test_sequence_ordering import model


def failed(runner, env, index=1, *, modeled=False, cancellable=False, selected=False, fix=True):
    path = env[0] / 'Projects/UsageOS/repair.json'
    path.write_text('{unfinished:}')
    def check(paths):
        if selected:
            return runner.prepare_goal('UsageOS', 'Check these exact inputs.', ['brief', 'json-check'],
                **settings(paths=paths), select='json-check')
        return runner.prepare_check('UsageOS', paths)
    tasks = [check(['Projects/UsageOS/repair.json'] if n == index else settings()['paths']) for n in range(3)]
    source = runner.prepare_sequence('UsageOS', 'Complete the inspected work.', [bind(t) for t in tasks],
        cancellable=cancellable, **({'client': model(['step1', 'step2', 'step3'])} if modeled else {}))
    assert run(runner, source)['status'] == 'FAILED'
    if fix:
        path.write_text('{}')
    candidate = check(['Projects/UsageOS/repair.json'])
    return source, tasks, candidate


def prepare(runner, source, candidate):
    return runner.prepare_replacement(source['task_id'], source['plan_hash'],
        runner.inspect(source['task_id'])['journal_hash'], bind(candidate))


def files(runner, task):
    return {p.name: p.read_bytes() for p in folder(runner, task).iterdir() if p.name not in ('.lock', '.control.lock', 'replacement.json')}


@pytest.mark.parametrize('index', range(3))
@pytest.mark.parametrize('modeled,cancellable', [(False, False), (True, False), (False, True), (True, True)])
def test_exact_failed_boundary_reuses_prefix_preserves_report_and_runs_only_new_work(runner, env, index, modeled, cancellable):
    source, tasks, candidate = failed(runner, env, index, modeled=modeled, cancellable=cancellable)
    prior = [files(runner, t) for t in [source, *tasks[:index+1]]]
    replacement = prepare(runner, source, candidate)
    plan = replacement['plan']
    assert plan['schema'] == 'freya.sequence-task.v7'
    assert plan['goal'] == source['plan']['goal'] and plan['project'] == source['plan']['project']
    assert [c['task_id'] for c in plan['children']] == [candidate['task_id'], *[t['task_id'] for t in tasks[index+1:]]]
    assert len(plan['replacement']['prefix']) == index
    claim = runner.inspect(source['task_id'])['replacement_successor']
    assert claim['task_id'] == replacement['task_id']
    assert prepare(runner, source, candidate)['task_id'] == replacement['task_id']
    assert run(runner, replacement)['status'] == 'SUCCEEDED'
    assert len(runner.verify(replacement['task_id'])['verification']) == 3
    assert run(runner, replacement)['replayed']
    assert prepare(runner, source, candidate)['status'] == 'SUCCEEDED'
    assert prior == [files(runner, t) for t in [source, *tasks[:index+1]]]


def test_selected_request_and_snapshot_refresh_are_preserved(runner, env):
    source, tasks, candidate = failed(runner, env, selected=True)
    old, new = tasks[1]['plan'], candidate['plan']
    assert old['selection']['request'] == new['selection']['request']
    assert old['manifest'] != new['manifest']
    replacement = prepare(runner, source, candidate)
    assert run(runner, replacement)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('kind', ['brief', 'json-check'])
@pytest.mark.parametrize('after_created', [False, True])
def test_interrupted_child_requires_confirmed_recovery_before_replacement(runner, env, monkeypatch, kind, after_created):
    tasks = [child(runner, kind), child(runner, 'json-check')]
    source = runner.prepare_sequence('UsageOS', 'Finish the same work.', [bind(t) for t in tasks])
    original = TaskHandle.append_event
    def append(handle, event):
        if event['plan_hash'] == tasks[0]['plan_hash'] and event['state'] == ('SUCCEEDED' if after_created else 'CREATED'):
            raise KeyboardInterrupt()
        return original(handle, event)
    # Before CREATED leaves an unowned output, so interrupt before the action instead.
    if not after_created:
        def append(handle, event):
            if event['plan_hash'] == tasks[0]['plan_hash'] and event['state'] == 'STARTED':
                original(handle, event)
                raise KeyboardInterrupt()
            return original(handle, event)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle, 'append_event', append)
        with pytest.raises(KeyboardInterrupt):
            run(runner, source)
    assert run(runner, source)['status'] == 'RECOVERY_REQUIRED'
    candidate = child(runner, kind)
    with pytest.raises(TaskError, match='FAILED_OR_RECOVERED'):
        prepare(runner, source, candidate)
    assert runner.recover(tasks[0]['task_id'], tasks[0]['plan_hash'])['status'] == 'ROLLED_BACK'
    replacement = prepare(runner, source, candidate)
    assert replacement['plan']['replacement']['failed']['state'] == 'ROLLED_BACK'
    assert run(runner, replacement)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('change', ['capability', 'paths', 'selection_presence', 'selection_goal', 'catalog', 'repository', 'profile', 'stale', 'ran', 'output'])
def test_candidate_scope_freshness_and_state_are_checked_before_publication(runner, env, change):
    source, tasks, candidate = failed(runner, env, selected=change == 'selection_goal')
    if change == 'capability': candidate = child(runner, 'brief')
    elif change == 'paths': candidate = child(runner, 'json-check')
    elif change == 'selection_presence':
        candidate = runner.prepare_goal('UsageOS', 'Same files.', ['json-check'], paths=['Projects/UsageOS/repair.json'], select='json-check')
    elif change == 'selection_goal':
        candidate = runner.prepare_goal('UsageOS', 'Different goal.', ['brief', 'json-check'], **settings(paths=['Projects/UsageOS/repair.json']), select='json-check')
    elif change in ('catalog', 'repository', 'profile'):
        def mutate(p):
            if change == 'catalog': p['manifest']['catalog_hash'] = '0'*64
            elif change == 'repository': p['manifest']['files'][0]['repository'] = 'Projects/Other'
            else: p['profile']['timeout_seconds'] = 999
        candidate['plan_hash'] = rewrite(runner, candidate, mutate)
    elif change == 'stale': (env[0]/'Projects/UsageOS/repair.json').write_text('{"changed":true}')
    elif change == 'ran': assert run(runner, candidate)['status'] == 'SUCCEEDED'
    else:
        path = folder(runner, candidate)/'check.json'; path.write_text('unknown'); path.chmod(0o600)
    before = files(runner, source)
    with pytest.raises(TaskError): prepare(runner, source, candidate)
    assert files(runner, source) == before and not (folder(runner, source)/'replacement.json').exists()


@pytest.mark.parametrize('change', ['source_journal', 'source_cancel', 'old_journal', 'old_report', 'missing_report', 'prefix_artifact', 'prefix_source', 'suffix_state', 'suffix_output', 'candidate_source', 'claim_missing', 'claim_changed'])
def test_pinned_history_and_fresh_inputs_block_execution_without_new_actions(runner, env, change):
    source, tasks, candidate = failed(runner, env, cancellable=True)
    replacement = prepare(runner, source, candidate)
    if change in ('source_journal', 'old_journal'):
        path = folder(runner, source if change == 'source_journal' else tasks[1])/'events.jsonl'
        events = [json.loads(line) for line in path.read_bytes().splitlines()]; events[-1]['time'] = 'changed'
        path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    elif change == 'source_cancel': runner.cancel(source['task_id'], source['plan_hash'])
    elif change == 'old_report': (folder(runner, tasks[1])/'check.json').write_text('{}')
    elif change == 'missing_report': (folder(runner, tasks[1])/'check.json').unlink()
    elif change == 'prefix_artifact': (folder(runner, tasks[0])/'check.json').write_text('{}')
    elif change == 'prefix_source': (env[0]/settings()['paths'][0]).write_text('{"changed":true}')
    elif change == 'suffix_state': run(runner, tasks[2])
    elif change == 'suffix_output':
        path = folder(runner, tasks[2])/'check.json'; path.write_text('unknown'); path.chmod(0o600)
    elif change == 'candidate_source': (env[0]/'Projects/UsageOS/repair.json').write_text('{"changed":true}')
    elif change == 'claim_missing': (folder(runner, source)/'replacement.json').unlink()
    else:
        path = folder(runner, source)/'replacement.json'; claim=json.loads(path.read_bytes()); claim['plan_hash']='0'*64;path.write_bytes(encoded(claim))
    before = [files(runner, t) for t in [replacement, candidate, tasks[2]]]
    with pytest.raises(TaskError): run(runner, replacement)
    assert before == [files(runner, t) for t in [replacement, candidate, tasks[2]]]


@pytest.mark.parametrize('lease', ['source', 'control', 'prefix', 'failed', 'suffix', 'candidate'])
def test_all_leases_are_required_for_prepare_and_run(runner, env, lease):
    source, tasks, candidate = failed(runner, env)
    task = {'source':source, 'control':source, 'prefix':tasks[0], 'failed':tasks[1], 'suffix':tasks[2], 'candidate':candidate}[lease]
    with runner.brief.workspace.task(task['task_id'], control=lease == 'control'):
        with pytest.raises(TaskError, match='TASK_BUSY'): prepare(runner, source, candidate)
    replacement = prepare(runner, source, candidate)
    with runner.brief.workspace.task(task['task_id'], control=lease == 'control'):
        with pytest.raises(TaskError, match='TASK_BUSY'): run(runner, replacement)
    assert runner.inspect(replacement['task_id'])['status'] == 'PREPARED'


def test_one_successor_and_crash_before_publication_leaves_inert_orphan(runner, env, monkeypatch):
    source, tasks, candidate = failed(runner, env)
    original = TaskHandle.create
    def create(handle, name, data):
        if name == 'replacement.json': raise OSError('crash before publication')
        return original(handle, name, data)
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle, 'create', create)
        with pytest.raises(OSError): prepare(runner, source, candidate)
    known = {t['task_id'] for t in [source, candidate, *tasks]}
    orphan_id = next(p.name for p in runner.brief.workspace.root.iterdir() if p.name not in known)
    orphan = runner.inspect(orphan_id)
    with pytest.raises(TaskError, match='CLAIM_CHANGED'): run(runner, orphan)
    replacement = prepare(runner, source, candidate)
    other = runner.prepare_check('UsageOS', ['Projects/UsageOS/repair.json'])
    with pytest.raises(TaskError, match='ALREADY_CLAIMED'): prepare(runner, source, other)
    with pytest.raises(TaskError, match='CLAIM_CHANGED'): run(runner, orphan)
    assert run(runner, replacement)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('when', ['before', 'after_candidate'])
def test_cancellation_remains_scoped_to_new_parent(runner, env, monkeypatch, when):
    source, tasks, candidate = failed(runner, env)
    replacement = prepare(runner, source, candidate)
    original = runner.check._run_locked
    def action(handle, task_id, digest):
        result = original(handle, task_id, digest)
        if task_id == candidate['task_id']: runner.cancel(replacement['task_id'], replacement['plan_hash'])
        return result
    if when == 'before': runner.cancel(replacement['task_id'], replacement['plan_hash'])
    with monkeypatch.context() as patch:
        patch.setattr(runner.check, '_run_locked', action)
        assert run(runner, replacement)['status'] == 'CANCELLED'
    assert runner.inspect(candidate['task_id'])['status'] == ('PREPARED' if when == 'before' else 'SUCCEEDED')
    assert runner.inspect(tasks[2]['task_id'])['status'] == 'PREPARED'
    assert runner.reconcile(replacement['task_id'])['next_step'] == 'REPLACEMENT_REVIEW_REQUIRED'
    for repeatable in [False, True]:
        with pytest.raises(TaskError): runner.prepare_continuation(replacement['task_id'], replacement['plan_hash'], runner.inspect(replacement['task_id'])['journal_hash'], repeatable=repeatable)
    with pytest.raises(TaskError, match='ORIGINAL_SEQUENCE'): prepare(runner, replacement, child(runner, 'json-check'))


def test_replacement_failure_stops_before_suffix(runner, env):
    source, tasks, candidate = failed(runner, env, fix=False)
    replacement = prepare(runner, source, candidate)
    assert run(runner, replacement)['status'] == 'FAILED'
    assert runner.inspect(tasks[2]['task_id'])['status'] == 'PREPARED'
    assert runner.reconcile(replacement['task_id'])['next_step'] == 'REPLACEMENT_REVIEW_REQUIRED'


def test_completed_replay_needs_no_ancestor_but_explicit_verify_does(runner, env):
    source, tasks, candidate = failed(runner, env)
    replacement = prepare(runner, source, candidate)
    assert run(runner, replacement)['status'] == 'SUCCEEDED'
    with runner.brief.workspace.task(source['task_id']):
        assert run(runner, replacement)['replayed']
        with pytest.raises(TaskError, match='TASK_BUSY'): runner.verify(replacement['task_id'])
    original = folder(runner, source); hidden=original.with_name('hidden-'+source['task_id']);original.rename(hidden)
    assert run(runner, replacement)['status'] == 'SUCCEEDED'
    with pytest.raises((OSError, TaskError)): runner.verify(replacement['task_id'])


def test_byte_budget_checked_before_creating_parent_or_claim(runner, env, monkeypatch):
    source, tasks, candidate = failed(runner, env)
    before = set(runner.brief.workspace.root.iterdir())
    monkeypatch.setattr('freya.child_replacement.MAX_PLAN_BYTES', 1)
    with pytest.raises(TaskError, match='BYTE_BUDGET'): prepare(runner, source, candidate)
    assert before == set(runner.brief.workspace.root.iterdir())
    assert not (folder(runner, source)/'replacement.json').exists()


def test_completed_child_is_never_replaced_even_after_recovery(runner, env):
    source, tasks, candidate = failed(runner, env)
    from freya.terminal_tasks import _record_check
    path = folder(runner, tasks[1])/'events.jsonl'
    events = [json.loads(line) for line in path.read_bytes().splitlines()]
    events[-1]['state'] = 'SUCCEEDED'
    path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    with runner.brief.workspace.task(tasks[1]['task_id']) as handle:
        _record_check(handle, events, tasks[1]['plan_hash'], 'RECOVERY_REQUIRED', code='fixture')
    runner.recover(tasks[1]['task_id'], tasks[1]['plan_hash'])
    with pytest.raises(TaskError, match='FAILED_OR_RECOVERED'): prepare(runner, source, candidate)


def test_known_failed_child_under_uncertain_parent_can_be_explicitly_replaced(runner, env, monkeypatch):
    path = env[0]/'Projects/UsageOS/repair.json';path.write_text('{broken:}')
    tasks = [runner.prepare_check('UsageOS', ['Projects/UsageOS/repair.json']), child(runner, 'brief')]
    source = runner.prepare_sequence('UsageOS', 'Complete the same work.', [bind(t) for t in tasks])
    original = runner.check._run_locked
    def action(handle, task_id, digest):
        original(handle, task_id, digest)
        raise RuntimeError('interrupted result delivery')
    with monkeypatch.context() as patch:
        patch.setattr(runner.check, '_run_locked', action)
        assert run(runner, source)['status'] == 'RECOVERY_REQUIRED'
    assert runner.inspect(source['task_id'])['events'][-1]['detail']['code'] == 'CHILD_ACTION_UNCERTAIN'
    path.write_text('{}')
    candidate = runner.prepare_check('UsageOS', ['Projects/UsageOS/repair.json'])
    assert run(runner, prepare(runner, source, candidate))['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('kind', ['brief', 'json-check'])
def test_failed_without_output_is_eligible_after_explicit_input_refresh(runner, env, monkeypatch, kind):
    tasks = [child(runner, kind), child(runner, 'json-check')]
    source = runner.prepare_sequence('UsageOS', 'Do the fixed work.', [bind(t) for t in tasks])
    backend = runner._backend(tasks[0]['task_id'])
    if kind == 'brief': target='freya.tasks.verify_evidence'
    else: target='freya.terminal.execute'
    def fail(*args, **kwargs): raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr(target, fail)
        assert run(runner, source)['status'] == 'FAILED'
    replacement = prepare(runner, source, child(runner, kind))
    assert replacement['plan']['replacement']['failed']['artifact_sha256'] is None
    assert run(runner, replacement)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('change', ['goal', 'query', 'limit'])
def test_brief_request_must_remain_exact(runner, env, monkeypatch, change):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    source = runner.prepare_sequence('UsageOS', 'Do the same work.', [bind(t) for t in tasks])
    def fail(*args): raise TaskError('FIXTURE_PREWRITE_FAILURE')
    with monkeypatch.context() as patch:
        patch.setattr('freya.tasks.verify_evidence', fail)
        assert run(runner, source)['status'] == 'FAILED'
    request = dict(runner.inspect(tasks[0]['task_id'])['plan']['request']);request[change] = 1 if change == 'limit' else 'database' if change == 'query' else 'Different request'
    candidate = runner.prepare(**request)
    with pytest.raises(TaskError, match='INTENT_OR_SCOPE'): prepare(runner, source, candidate)


@pytest.mark.parametrize('change', ['no_admitted_child', 'completed_receipt', 'hash', 'journal', 'prepared', 'cancelled', 'service'])
def test_source_must_identify_exact_original_failed_boundary(runner, env, wire, change):
    source, tasks, candidate = failed(runner, env)
    if change in ('no_admitted_child', 'completed_receipt'):
        path=folder(runner, source)/'events.jsonl'
        events=[json.loads(line) for line in path.read_bytes().splitlines()]
        if change == 'no_admitted_child': events=events[:2]
        else: events=events[:4]
        from freya.task_sequences import _record_sequence
        path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
        with runner.brief.workspace.task(source['task_id']) as handle:
            _record_sequence(handle, events, source['plan_hash'], 'RECOVERY_REQUIRED', code='INTERRUPTED_NO_AUTOMATIC_RESUME')
    elif change in ('prepared', 'cancelled'):
        source=runner.prepare_sequence('UsageOS', 'Same work.', [bind(child(runner, 'brief')), bind(child(runner, 'json-check'))], cancellable=True)
        if change == 'cancelled': runner.cancel(source['task_id'], source['plan_hash']);run(runner, source)
    elif change == 'service':
        tasks=[child(runner, 'github-check'), child(runner, 'brief')]
        source=runner.prepare_sequence('UsageOS', 'Inspect exact service.', [bind(t) for t in tasks])
        wire[1].append((503, b'{}'))
        assert run(runner, source)['status'] == 'FAILED'
        candidate=child(runner, 'github-check')
    snapshot=runner.inspect(source['task_id'])
    with pytest.raises(TaskError):
        runner.prepare_replacement(source['task_id'], '0'*64 if change == 'hash' else source['plan_hash'],
            '0'*64 if change == 'journal' else snapshot['journal_hash'], bind(candidate))


@pytest.mark.parametrize('change', ['goal', 'failed', 'prefix', 'suffix', 'source', 'profile'])
def test_forged_replacement_cannot_change_provenance_or_profile(runner, env, change):
    source, tasks, candidate = failed(runner, env)
    replacement = prepare(runner, source, candidate)
    def mutate(p):
        if change == 'goal': p['goal']='New goal'
        elif change == 'failed': p['replacement']['failed']['journal_hash']='0'*64
        elif change == 'prefix': p['replacement']['prefix'][0]['verification_sha256']='0'*64
        elif change == 'suffix': p['children'].pop()
        elif change == 'source': p['replacement']['source']['cancel_sha256']='0'*64
        else: p['profile']['max_replacements']=2
    replacement['plan_hash']=rewrite(runner, replacement, mutate)
    before=files(runner, candidate)
    with pytest.raises(TaskError): run(runner, replacement)
    assert files(runner, candidate)==before


def test_held_all_leases_during_claim_publication(runner, env, monkeypatch):
    source, tasks, candidate=failed(runner, env)
    original=TaskHandle.create
    def create(handle, name, data):
        if name == 'replacement.json':
            for task in [source, *tasks, candidate]:
                with pytest.raises(TaskError, match='TASK_BUSY'):
                    with runner.brief.workspace.task(task['task_id']): pass
            with pytest.raises(TaskError, match='TASK_BUSY'):
                with runner.brief.workspace.task(source['task_id'], control=True): pass
        return original(handle, name, data)
    monkeypatch.setattr(TaskHandle, 'create', create)
    assert prepare(runner, source, candidate)['status']=='PREPARED'


def test_service_prefix_is_verified_and_replay_has_zero_gets(runner, env, wire):
    path=env[0]/'Projects/UsageOS/repair.json';path.write_text('{broken:}')
    tasks=[child(runner, 'github-check'), runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json']), child(runner,'brief')]
    source=runner.prepare_sequence('UsageOS','Finish exact mixed work.',[bind(t) for t in tasks])
    assert run(runner,source)['status']=='FAILED'
    path.write_text('{}')
    candidate=runner.prepare_check('UsageOS',['Projects/UsageOS/repair.json'])
    replacement=prepare(runner,source,candidate)
    calls=len(wire[0])
    assert run(runner,replacement)['status']=='SUCCEEDED' and len(wire[0])==calls+1
    calls=len(wire[0]);assert run(runner,replacement)['replayed'] and len(wire[0])==calls
    assert len(runner.verify(replacement['task_id'])['verification'])==3 and len(wire[0])==calls+1


@pytest.mark.parametrize('repeatable', [False, True])
def test_continuation_sources_are_refused(runner, env, repeatable):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    source=runner.prepare_sequence('UsageOS','Same work.',[bind(t) for t in tasks],cancellable=True)
    runner.cancel(source['task_id'],source['plan_hash']);run(runner,source)
    continuation=runner.prepare_continuation(source['task_id'],source['plan_hash'],runner.inspect(source['task_id'])['journal_hash'],repeatable=repeatable)
    runner.cancel(continuation['task_id'],continuation['plan_hash']);run(runner,continuation)
    with pytest.raises(TaskError,match='ORIGINAL_SEQUENCE'):prepare(runner,continuation,child(runner,'brief'))


def test_claim_candidate_binding_is_checked_on_repeated_preparation(runner, env):
    source, tasks, candidate = failed(runner, env)
    replacement = prepare(runner, source, candidate)
    path = folder(runner, source)/'replacement.json'
    claim = json.loads(path.read_bytes());claim['candidate']['schema']='freya.brief-task.v1';path.write_bytes(encoded(claim))
    with pytest.raises(TaskError, match='CLAIM_BINDING_CHANGED'):prepare(runner, source, candidate)
    with pytest.raises(TaskError, match='CLAIM_BINDING_CHANGED'):run(runner, replacement)


def test_crash_after_publication_returns_same_durable_successor(runner, env, monkeypatch):
    source, tasks, candidate = failed(runner, env)
    original = TaskHandle.create
    def create(handle, name, data):
        result = original(handle, name, data)
        if name == 'replacement.json': raise OSError('lost reply after publication')
        return result
    with monkeypatch.context() as patch:
        patch.setattr(TaskHandle, 'create', create)
        with pytest.raises(OSError):prepare(runner, source, candidate)
    claim = runner.inspect(source['task_id'])['replacement_successor']
    replacement = prepare(runner, source, candidate)
    assert replacement['task_id'] == claim['task_id'] and replacement['replayed']
    assert run(runner, replacement)['status']=='SUCCEEDED'
