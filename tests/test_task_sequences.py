"""Ordered exact child plans, exclusive actions, fail-stop and no automatic resume."""
from concurrent.futures import ThreadPoolExecutor
import itertools
import json
import os
import threading

import pytest

from freya import task_cli
from freya.task_tools import TaskError, TaskHandle, encoded, sha256
from freya.task_sequences import PROFILE
from test_task_selection import runner, env, folder, settings
from test_service_tasks import wire, SCOPE
from test_project_context import fingerprint


def child(runner, kind, *, selected=False):
    if selected:
        return runner.prepare_goal('UsageOS', 'Use this fixed capability.', ['brief', 'json-check', 'github-check'],
                                   **settings(), github=dict(SCOPE), select=kind)
    if kind == 'brief':
        return runner.prepare('UsageOS', 'Quote the database evidence.', 'PostgreSQL')
    if kind == 'json-check':
        return runner.prepare_check('UsageOS', settings()['paths'])
    return runner.prepare_github('UsageOS', **SCOPE)


def bind(task):
    return {k: task[k] for k in ('task_id', 'plan_hash')}


def sequence(runner, tasks):
    return runner.prepare_sequence('usageos', 'Run these inspected fixed project tasks in order.', [bind(t) for t in tasks])


def run(runner, task):
    return runner.run(task['task_id'], task['plan_hash'])


def rewrite(runner, task, mutate):
    path = folder(runner, task) / 'plan.json'
    record = json.loads(path.read_bytes())
    mutate(record['plan'])
    digest = sha256(encoded(record['plan']))
    record['plan_hash'] = digest
    path.write_bytes(encoded(record))
    journal = path.with_name('events.jsonl')
    events = [json.loads(line) for line in journal.read_bytes().splitlines()]
    for event in events:
        event['plan_hash'] = digest
    journal.write_bytes(b''.join(encoded(e) + b'\n' for e in events))
    return digest


@pytest.mark.parametrize('order', list(itertools.permutations(['brief', 'json-check', 'github-check'])))
@pytest.mark.parametrize('selected', [False, True])
def test_mixed_sequence_exact_order_verification_and_network_free_replay(runner, env, wire, order, selected):
    before, source = fingerprint(env[2]), env[1].read_bytes()
    tasks = [child(runner, kind, selected=selected) for kind in order]
    parent = sequence(runner, tasks)
    preview = runner.inspect(parent['task_id'])
    assert parent['plan']['schema'] == 'freya.sequence-task.v1'
    assert preview['plan']['profile'] == PROFILE and wire[0] == []
    assert [c['task_id'] for c in preview['plan']['children']] == [t['task_id'] for t in tasks]
    assert all(runner.inspect(t['task_id'])['status'] == 'PREPARED' for t in tasks)
    assert run(runner, parent)['status'] == 'SUCCEEDED' and len(wire[0]) == 2
    events = runner.inspect(parent['task_id'])['events']
    assert [e['detail']['task_id'] for e in events if e['state'] == 'STEP_STARTED'] == [t['task_id'] for t in tasks]
    assert [e['state'] for e in events] == ['PREPARED', 'STARTED', *['STEP_STARTED', 'STEP_SUCCEEDED'] * 3, 'SUCCEEDED']
    assert len(runner.verify(parent['task_id'])['verification']) == 3 and len(wire[0]) == 3
    replay = run(runner, parent)
    assert replay['replayed'] and replay['status'] == 'SUCCEEDED' and len(wire[0]) == 3
    assert replay['child_freshness'] == 'NOT_RECHECKED'
    assert runner.inspect(parent['task_id'])['events'] == events
    assert fingerprint(env[2]) == before and env[1].read_bytes() == source


@pytest.mark.parametrize('kind', ['brief', 'json-check'])
def test_legacy_selected_v2_children_still_compose(runner, kind):
    selected = runner.prepare_goal('UsageOS', 'Choose one task.', ['brief', 'json-check'], **settings(), select=kind)
    assert runner.inspect(selected['task_id'])['plan']['schema'].endswith('.v2')
    parent = sequence(runner, [selected, child(runner, kind)])
    assert run(runner, parent)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('index', range(3))
def test_failure_at_each_step_preserves_prior_results_and_never_runs_later_tasks(runner, env, index):
    invalid = env[0] / 'Projects/UsageOS/invalid.json'
    invalid.write_text('{unfinished:}')
    tasks = [runner.prepare_check('UsageOS', ['Projects/UsageOS/invalid.json'] if n == index else settings()['paths']) for n in range(3)]
    parent = sequence(runner, tasks)
    assert run(runner, parent)['status'] == 'FAILED'
    assert [runner.inspect(t['task_id'])['status'] for t in tasks] == ['SUCCEEDED'] * index + ['FAILED'] + ['PREPARED'] * (2-index)
    assert run(runner, parent)['replayed']
    assert [bool((folder(runner, t) / 'check.json').exists()) for t in tasks] == [True] * (index+1) + [False] * (2-index)
    with pytest.raises(TaskError, match='SEQUENCE_NOT_SUCCEEDED'):
        runner.verify(parent['task_id'])


@pytest.mark.parametrize('index', range(3))
def test_uncertain_child_stops_sequence_and_changed_output_is_preserved(runner, monkeypatch, index):
    tasks = [child(runner, 'json-check') for _ in range(3)]
    parent = sequence(runner, tasks)
    target = folder(runner, tasks[index]).stat().st_ino
    original = TaskHandle.create
    def create(handle, name, data):
        return original(handle, name, b'External changed output' if name == 'check.json' and os.fstat(handle.fd).st_ino == target else data)
    monkeypatch.setattr(TaskHandle, 'create', create)
    assert run(runner, parent)['status'] == 'RECOVERY_REQUIRED'
    assert [runner.inspect(t['task_id'])['status'] for t in tasks] == ['SUCCEEDED'] * index + ['RECOVERY_REQUIRED'] + ['PREPARED'] * (2-index)
    with pytest.raises(TaskError):
        runner.recover(tasks[index]['task_id'], tasks[index]['plan_hash'])
    assert (folder(runner, tasks[index]) / 'check.json').read_bytes() == b'External changed output'
    assert run(runner, parent)['status'] == 'RECOVERY_REQUIRED'


@pytest.mark.parametrize('state,index', [('STEP_STARTED', 0), ('STEP_SUCCEEDED', 0), ('STEP_STARTED', 1), ('SUCCEEDED', None)])
def test_interruption_at_parent_receipt_never_resumes_or_duplicates_actions(runner, monkeypatch, state, index):
    tasks = [child(runner, 'json-check') for _ in range(2)]
    parent = sequence(runner, tasks)
    original = TaskHandle.append_event
    def append(handle, event):
        if event['plan_hash'] == parent['plan_hash'] and event['state'] == state and event['detail'].get('index') == index:
            raise KeyboardInterrupt('synthetic process loss')
        return original(handle, event)
    monkeypatch.setattr(TaskHandle, 'append_event', append)
    with pytest.raises(KeyboardInterrupt):
        run(runner, parent)
    before = [runner.inspect(t['task_id'])['events'] for t in tasks]
    assert run(runner, parent)['status'] == 'RECOVERY_REQUIRED'
    assert [runner.inspect(t['task_id'])['events'] for t in tasks] == before
    with pytest.raises(TaskError, match='RECOVER_CHILDREN_INDIVIDUALLY'):
        runner.recover(parent['task_id'], parent['plan_hash'])


def test_interrupted_owned_child_can_be_recovered_individually_without_advancing_parent(runner, monkeypatch):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    parent = sequence(runner, tasks)
    original = TaskHandle.append_event
    def append(handle, event):
        original(handle, event)
        if event['plan_hash'] == tasks[0]['plan_hash'] and event['state'] == 'CREATED':
            raise KeyboardInterrupt('synthetic process loss')
    monkeypatch.setattr(TaskHandle, 'append_event', append)
    with pytest.raises(KeyboardInterrupt):
        run(runner, parent)
    assert run(runner, parent)['status'] == 'RECOVERY_REQUIRED'
    assert runner.recover(tasks[0]['task_id'], tasks[0]['plan_hash'])['status'] == 'ROLLED_BACK'
    assert not (folder(runner, tasks[0]) / 'brief.md').exists()
    assert runner.inspect(tasks[1]['task_id'])['status'] == 'PREPARED'
    assert run(runner, parent)['status'] == 'RECOVERY_REQUIRED'


def test_all_child_leases_are_held_before_first_action_and_conflicting_sequence_cannot_start(runner, monkeypatch):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    parent, other = sequence(runner, tasks), sequence(runner, list(reversed(tasks)))
    entered, release = threading.Event(), threading.Event()
    original = runner.brief._run_locked
    def pause(*args):
        entered.set()
        assert release.wait(10)
        return original(*args)
    monkeypatch.setattr(runner.brief, '_run_locked', pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run, runner, parent)
        try:
            assert entered.wait(10)
            for t in [parent, *tasks, other]:
                with pytest.raises(TaskError, match='TASK_BUSY'):
                    run(runner, t)
            assert runner.inspect(other['task_id'])['status'] == 'PREPARED'
        finally:
            release.set()
        assert future.result(10)['status'] == 'SUCCEEDED'


@pytest.mark.parametrize('bad', ['hash', 'state', 'missing', 'schema', 'journal'])
def test_every_child_preflight_finishes_before_any_action(runner, bad):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    parent = sequence(runner, tasks)
    if bad == 'hash':
        rewrite(runner, tasks[1], lambda p: p['manifest'].update(catalog_hash='b'*64))
    elif bad == 'state':
        run(runner, tasks[1])
    elif bad == 'missing':
        (folder(runner, tasks[1]) / 'plan.json').unlink()
    elif bad == 'schema':
        rewrite(runner, tasks[1], lambda p: p.update(schema='unknown'))
    else:
        (folder(runner, tasks[1]) / 'events.jsonl').write_bytes(b'{}\n')
    with pytest.raises(TaskError):
        run(runner, parent)
    assert runner.inspect(parent['task_id'])['status'] == 'PREPARED'
    assert runner.inspect(tasks[0]['task_id'])['status'] == 'PREPARED'
    assert not (folder(runner, tasks[0]) / 'brief.md').exists()


@pytest.mark.parametrize('expected', [None, '', 'a'*64, [], True])
def test_parent_expected_hash_gates_every_child_action(runner, expected):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    parent = sequence(runner, tasks)
    with pytest.raises(TaskError):
        runner.run(parent['task_id'], expected)
    assert all(runner.inspect(t['task_id'])['status'] == 'PREPARED' for t in tasks)


@pytest.mark.parametrize('steps', [None, [], [{}], [{}, {}, {}, {}], [{'task_id':'../escape','plan_hash':'a'*64}]*2,
    [{'task_id':'task-'+'a'*32,'plan_hash':True}]*2])
def test_invalid_member_shapes_are_rejected_before_persistence(runner, steps):
    with pytest.raises(TaskError):
        runner.prepare_sequence('UsageOS', 'Fixed goal.', steps)
    assert list(runner.brief.workspace.root.iterdir()) == []


@pytest.mark.parametrize('goal', ['', [], 'x'*2001, 'sk-proj-'+'x'*100])
def test_invalid_or_secret_goal_is_not_saved(runner, goal):
    with pytest.raises(TaskError):
        runner.prepare_sequence('UsageOS', goal, [])
    assert list(runner.brief.workspace.root.iterdir()) == []


def test_duplicate_nested_cross_project_and_completed_children_are_refused(runner):
    a, b = child(runner, 'brief'), child(runner, 'json-check')
    with pytest.raises(TaskError, match='DUPLICATE'):
        sequence(runner, [a, a])
    with pytest.raises(TaskError, match='PROJECT_MISMATCH'):
        runner.prepare_sequence('Other', 'Goal.', [bind(a), bind(b)])
    parent = sequence(runner, [a, b])
    with pytest.raises(TaskError, match='SCHEMA_REFUSED'):
        sequence(runner, [parent, a])
    run(runner, a)
    with pytest.raises(TaskError, match='PREPARED_CHILDREN'):
        sequence(runner, [a, b])


@pytest.mark.parametrize('mutation', [
    lambda p:p.update(schema='freya.sequence-task.v2'),
    lambda p:p.update(vault_root='/other'),
    lambda p:p.update(extra='tool'),
    lambda p:p['profile'].update(max_steps=9),
    lambda p:p['profile'].update(max_model_calls=True),
    lambda p:p['children'][1].update(task_id=p['children'][0]['task_id']),
    lambda p:p['children'][1].update(task_id=p['task_id']),
    lambda p:p['children'][1].update(schema='freya.sequence-task.v1'),
    lambda p:p['children'][1].update(project='Other'),
    lambda p:p['children'][1].update(plan_hash='b'*64),
    lambda p:p['children'][1].update(schema='freya.brief-task.v1'),
])
def test_rehashed_parent_scope_and_profile_tampering_cannot_run_children(runner, mutation):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    parent = sequence(runner, tasks)
    digest = rewrite(runner, parent, mutation)
    with pytest.raises(TaskError):
        runner.sequence.run(parent['task_id'], digest)
    assert all(runner.inspect(t['task_id'])['status'] == 'PREPARED' for t in tasks)


@pytest.mark.parametrize('mutation', [
    lambda e:e[2]['detail'].update(index=1),
    lambda e:e[2]['detail'].update(index=False),
    lambda e:e[3]['detail'].update(child_plan_hash='f'*64),
    lambda e:e[3]['detail'].update(extra='authority'),
    lambda e:e[-1]['detail'].update(child_status='SUCCEEDED'),
    lambda e:e.__delitem__(slice(4,6)),
])
def test_journal_steps_are_bound_to_order_and_exact_child_receipts(runner, mutation):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    parent = sequence(runner, tasks)
    run(runner, parent)
    path = folder(runner, parent) / 'events.jsonl'
    events = [json.loads(line) for line in path.read_bytes().splitlines()]
    mutation(events)
    for i,event in enumerate(events): event['seq'] = i
    path.write_bytes(b''.join(encoded(e)+b'\n' for e in events))
    with pytest.raises(TaskError):
        run(runner, parent)


@pytest.mark.parametrize('change', ['artifact', 'child_state', 'child_hash'])
def test_completed_replay_never_reexecutes_a_changed_or_reset_child(runner, wire, change):
    tasks = [child(runner, 'github-check'), child(runner, 'json-check')]
    parent = sequence(runner, tasks)
    assert run(runner, parent)['status'] == 'SUCCEEDED'
    calls = len(wire[0])
    if change == 'artifact':
        (folder(runner, tasks[0]) / 'service.json').write_bytes(b'Changed')
    elif change == 'child_state':
        path = folder(runner, tasks[0]) / 'events.jsonl'
        path.write_bytes(path.read_bytes().splitlines()[0]+b'\n')
    else:
        rewrite(runner, tasks[0], lambda p:p['request'].update(head_sha='b'*40))
    assert run(runner, parent)['status'] == 'RECOVERY_REQUIRED'
    assert len(wire[0]) == calls


def test_explicit_verification_detects_stale_sources_without_rewriting_parent_history(runner, env):
    parent = sequence(runner, [child(runner, 'brief'), child(runner, 'json-check')])
    assert run(runner, parent)['status'] == 'SUCCEEDED'
    before = runner.inspect(parent['task_id'])['events']
    env[1].write_text(env[1].read_text()+' Changed source.')
    with pytest.raises(TaskError):
        runner.verify(parent['task_id'])
    assert runner.inspect(parent['task_id'])['events'] == before
    assert run(runner, parent)['status'] == 'SUCCEEDED'  # Historical integrity only.


def test_cli_prepares_shows_runs_verifies_and_refuses_parent_recovery(runner, env, capsys):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    common = ['--db-path', str(env[2].db_path), '--vault-root', str(runner.brief.context.root),
              '--task-dir', str(runner.brief.workspace.root)]
    args = ['prepare-sequence', 'UsageOS', 'Run both inspected tasks.']
    for t in tasks:args += ['--step',t['task_id'],t['plan_hash']]
    assert task_cli.main(common+args) == 0
    parent = json.loads(capsys.readouterr().out)
    for args in [['show',parent['task_id']], ['run',parent['task_id'],'--expected-plan',parent['plan_hash']], ['verify',parent['task_id']]]:
        assert task_cli.main(common+args) == 0
        capsys.readouterr()
    assert task_cli.main(common+['recover',parent['task_id'],'--expected-plan',parent['plan_hash']]) == 2
    assert 'RECOVER_CHILDREN_INDIVIDUALLY' in capsys.readouterr().out


def test_completed_busy_child_does_not_reclassify_historical_sequence_success(runner):
    tasks = [child(runner, 'brief'), child(runner, 'json-check')]
    parent = sequence(runner, tasks)
    run(runner, parent)
    with runner.brief.workspace.task(tasks[1]['task_id']):
        with pytest.raises(TaskError, match='TASK_BUSY'):
            run(runner, parent)
    assert runner.inspect(parent['task_id'])['status'] == 'SUCCEEDED'


def test_mixed_projects_are_rejected_even_when_requested_project_matches_first_child(runner, env):
    from freya.projects import ProjectService
    first = child(runner, 'brief')
    projects = ProjectService(env[2], env[0])
    packet = projects.prepare({'name':'Lumen','canonical_path':'Notion/Lumen/Lumen.md','aliases':[],
                              'sources':[{'kind':'repository','path':'Projects/Lumen','scope':'tree'}]})
    projects.decide(packet['request_id'],'ACCEPT',reviewer='fixture',reason='Second isolated project')
    repo = env[0] / 'Projects/Lumen'
    repo.mkdir(parents=True)
    (repo/'config.json').write_text('{}')
    second = runner.prepare_check('Lumen',['Projects/Lumen/config.json'])
    with pytest.raises(TaskError, match='PROJECT_MISMATCH'):
        sequence(runner,[first,second])
    assert len(list(runner.brief.workspace.root.iterdir())) == 2


@pytest.mark.parametrize('field,value', [('seq',True),('state',[]),('detail',[]),('time',None)])
def test_malformed_parent_journal_fields_fail_closed(runner, field, value):
    parent = sequence(runner,[child(runner,'brief'),child(runner,'json-check')])
    path = folder(runner,parent)/'events.jsonl'
    event = json.loads(path.read_bytes())
    event[field] = value
    path.write_bytes(encoded(event)+b'\n')
    with pytest.raises(TaskError):
        run(runner,parent)


def test_verification_result_must_still_match_the_pinned_child_hash(runner, monkeypatch):
    parent = sequence(runner,[child(runner,'brief'),child(runner,'json-check')])
    assert run(runner,parent)['status'] == 'SUCCEEDED'
    original = runner.check._verify_locked
    def changed(*args):
        result = original(*args)
        return {**result,'plan_hash':'f'*64}
    monkeypatch.setattr(runner.check,'_verify_locked',changed)
    with pytest.raises(TaskError,match='CHILD_NOT_SUCCEEDED'):
        runner.verify(parent['task_id'])


def test_uncooperative_child_journal_change_cannot_turn_historical_replay_into_new_step_success(runner, monkeypatch):
    tasks = [child(runner,'brief'),child(runner,'json-check'),child(runner,'brief')]
    parent = sequence(runner,tasks)
    journal = folder(runner,tasks[1])/'events.jsonl'
    prepared = journal.read_bytes()
    run(runner,tasks[1])
    completed = journal.read_bytes()
    journal.write_bytes(prepared)
    original = runner.brief._run_locked
    def changed(handle, task_id, digest):
        result = original(handle,task_id,digest)
        if task_id == tasks[0]['task_id']:
            journal.write_bytes(completed)
        return result
    monkeypatch.setattr(runner.brief,'_run_locked',changed)
    assert run(runner,parent)['status'] == 'RECOVERY_REQUIRED'
    assert runner.inspect(tasks[2]['task_id'])['status'] == 'PREPARED'
