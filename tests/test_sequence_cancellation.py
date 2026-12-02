"""Control leases serialize requests with admissions while a child may finish."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import threading
import pytest
from freya import task_cli
from freya.task_tools import TaskError, TaskHandle, encoded
from test_task_sequences import runner, env, wire, child, bind, run, folder, rewrite
from test_sequence_ordering import model


def prepare(runner,tasks,**kwargs):
    return runner.prepare_sequence('UsageOS','Run these fixed tasks.',[bind(t) for t in tasks],cancellable=True,**kwargs)


@pytest.mark.parametrize('modeled',[False,True])
def test_cancel_before_run_is_idempotent_and_never_starts_children(runner,wire,modeled):
    tasks=[child(runner,'brief'),child(runner,'github-check')]
    parent=prepare(runner,tasks,**({'client':model(['step2','step1'])} if modeled else {}))
    assert parent['plan']['schema']==('freya.sequence-task.v4' if modeled else 'freya.sequence-task.v3')
    assert runner.cancel(parent['task_id'],parent['plan_hash'])['status']=='CANCEL_REQUESTED'
    assert runner.cancel(parent['task_id'],parent['plan_hash'])['replayed']
    assert runner.inspect(parent['task_id'])['cancellation_requested']
    assert run(runner,parent)['status']=='CANCELLED'
    assert run(runner,parent)['replayed'] and wire[0]==[]
    assert all(runner.inspect(t['task_id'])['status']=='PREPARED' for t in tasks)
    with pytest.raises(TaskError):runner.verify(parent['task_id'])


@pytest.mark.parametrize('index',range(3))
def test_request_during_admitted_child_stops_later_admissions(runner,monkeypatch,index):
    tasks=[child(runner,'json-check') for _ in range(3)]
    parent=prepare(runner,tasks);original=runner.check._run_locked
    def action(handle,task_id,digest):
        if task_id==tasks[index]['task_id']:
            assert runner.cancel(parent['task_id'],parent['plan_hash'])['status']=='CANCEL_REQUESTED'
        return original(handle,task_id,digest)
    monkeypatch.setattr(runner.check,'_run_locked',action)
    result=run(runner,parent)
    assert result['status']==('SUCCEEDED' if index==2 else 'CANCELLED')
    assert [runner.inspect(t['task_id'])['status'] for t in tasks]==['SUCCEEDED']*(index+1)+['PREPARED']*(2-index)


def test_cancel_while_execution_lease_held_from_another_thread(runner,monkeypatch):
    tasks=[child(runner,'brief'),child(runner,'json-check')];parent=prepare(runner,tasks)
    entered,release=threading.Event(),threading.Event();original=runner.brief._run_locked
    def pause(*args):
        entered.set();assert release.wait(10);return original(*args)
    monkeypatch.setattr(runner.brief,'_run_locked',pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(run,runner,parent)
        try:
            assert entered.wait(10)
            assert runner.cancel(parent['task_id'],parent['plan_hash'])['status']=='CANCEL_REQUESTED'
        finally:release.set()
        assert future.result(10)['status']=='CANCELLED'
    assert runner.inspect(tasks[1]['task_id'])['status']=='PREPARED'


@pytest.mark.parametrize('expected',[None,'','b'*64,True,[]])
def test_expected_hash_gates_control_file_creation(runner,expected):
    parent=prepare(runner,[child(runner,'brief'),child(runner,'json-check')])
    with pytest.raises(TaskError):runner.cancel(parent['task_id'],expected)
    assert not (folder(runner,parent)/'cancel.json').exists()


@pytest.mark.parametrize('modeled',[False,True])
def test_legacy_parent_refuses_cancellation_and_keeps_contract(runner,modeled):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    parent=runner.prepare_sequence('UsageOS','Goal.',[bind(t) for t in tasks],**({'client':model(['step1','step2'])} if modeled else {}))
    with pytest.raises(TaskError,match='NOT_CANCELLABLE'):runner.cancel(parent['task_id'],parent['plan_hash'])
    assert run(runner,parent)['status']=='SUCCEEDED'


@pytest.mark.parametrize('content',[b'',b'{}',b'[]',b'not JSON',b'x'*4097,
    encoded({'schema':'freya.sequence-cancel.v1','task_id':'other','plan_hash':'a'*64})])
def test_corrupt_cancel_requests_fail_before_actions(runner,content):
    tasks=[child(runner,'brief'),child(runner,'json-check')];parent=prepare(runner,tasks)
    path=folder(runner,parent)/'cancel.json';path.write_bytes(content);path.chmod(0o600)
    with pytest.raises(TaskError):run(runner,parent)
    with pytest.raises(TaskError):runner.cancel(parent['task_id'],parent['plan_hash'])
    assert all(runner.inspect(t['task_id'])['status']=='PREPARED' for t in tasks)


@pytest.mark.parametrize('kind',['symlink','hardlink','permissions'])
def test_unsafe_control_records_are_refused(runner,tmp_path,kind):
    parent=prepare(runner,[child(runner,'brief'),child(runner,'json-check')]);path=folder(runner,parent)/'cancel.json'
    target=tmp_path/'external';target.write_text('external');target.chmod(0o600)
    if kind=='symlink':path.symlink_to(target)
    elif kind=='hardlink':os.link(target,path)
    else:path.write_text('{}');path.chmod(0o644)
    with pytest.raises((TaskError,OSError)):run(runner,parent)
    assert target.read_text()=='external'


def test_separate_control_lease_blocks_acknowledgement_and_admission(runner):
    parent=prepare(runner,[child(runner,'brief'),child(runner,'json-check')])
    with runner.brief.workspace.task(parent['task_id'],control=True):
        with pytest.raises(TaskError,match='TASK_BUSY'):runner.cancel(parent['task_id'],parent['plan_hash'])
        with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,parent)
    assert runner.inspect(parent['task_id'])['status']=='PREPARED'


def test_admission_holds_control_lease_until_step_start_is_durable(runner,monkeypatch):
    parent=prepare(runner,[child(runner,'brief'),child(runner,'json-check')]);original=TaskHandle.append_event
    def append(handle,event):
        if event['plan_hash']==parent['plan_hash'] and event['state']=='STEP_STARTED':
            with pytest.raises(TaskError,match='TASK_BUSY'):runner.cancel(parent['task_id'],parent['plan_hash'])
        return original(handle,event)
    monkeypatch.setattr(TaskHandle,'append_event',append)
    assert run(runner,parent)['status']=='SUCCEEDED'


def test_cancel_does_not_hide_interrupted_owned_child_or_resume_work(runner,monkeypatch):
    tasks=[child(runner,'brief'),child(runner,'json-check')];parent=prepare(runner,tasks);original=TaskHandle.append_event
    def append(handle,event):
        original(handle,event)
        if event['plan_hash']==tasks[0]['plan_hash'] and event['state']=='CREATED':raise KeyboardInterrupt()
    monkeypatch.setattr(TaskHandle,'append_event',append)
    with pytest.raises(KeyboardInterrupt):run(runner,parent)
    runner.cancel(parent['task_id'],parent['plan_hash'])
    assert run(runner,parent)['status']=='RECOVERY_REQUIRED'
    assert runner.recover(tasks[0]['task_id'],tasks[0]['plan_hash'])['status']=='ROLLED_BACK'
    assert runner.inspect(tasks[1]['task_id'])['status']=='PREPARED'
    assert run(runner,parent)['status']=='RECOVERY_REQUIRED'


def test_late_request_keeps_success_and_network_free_replay(runner,wire):
    parent=prepare(runner,[child(runner,'brief'),child(runner,'github-check')])
    assert run(runner,parent)['status']=='SUCCEEDED';calls=len(wire[0])
    runner.cancel(parent['task_id'],parent['plan_hash'])
    assert run(runner,parent)['status']=='SUCCEEDED' and len(wire[0])==calls


@pytest.mark.parametrize('mutation',[
 lambda p:p.update(schema='freya.sequence-task.v1'),lambda p:p['profile'].update(cancellation='KILL'),
 lambda p:p.update(schema='freya.sequence-task.v4')])
def test_rehashed_cancellation_policy_and_schema_tampering_fail_closed(runner,mutation):
    tasks=[child(runner,'brief'),child(runner,'json-check')];parent=prepare(runner,tasks)
    digest=rewrite(runner,parent,mutation)
    with pytest.raises(TaskError):runner.sequence.run(parent['task_id'],digest)


def test_cli_cancel_and_cancelled_run_exit_codes(runner,env,capsys):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    common=['--db-path',str(env[2].db_path),'--vault-root',str(env[0]),'--task-dir',str(runner.brief.workspace.root)]
    args=['prepare-sequence','UsageOS','Goal.','--cancellable']
    for t in tasks:args+=['--step',t['task_id'],t['plan_hash']]
    assert task_cli.main(common+args)==0;parent=json.loads(capsys.readouterr().out)
    assert task_cli.main(common+['cancel',parent['task_id'],'--expected-plan',parent['plan_hash']])==0
    assert json.loads(capsys.readouterr().out)['status']=='CANCEL_REQUESTED'
    assert task_cli.main(common+['run',parent['task_id'],'--expected-plan',parent['plan_hash']])==2
    assert json.loads(capsys.readouterr().out)['status']=='CANCELLED'
