"""Repeated controller trials measure real isolated boundaries, without live billing."""
import json
import urllib.request
import pytest

from freya import controller_evaluation as trial, pipeline
from freya.task_tools import encoded, sha256
from freya.task_runner import TaskRunner


@pytest.fixture(autouse=True)
def offline_tripwires(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('live provider or secret loading is forbidden')
    monkeypatch.setattr(urllib.request.OpenerDirector,'open',forbidden)
    monkeypatch.setattr('freya.model_client.load_api_key',forbidden)


def check_hash(report):
    assert report['report_hash']==sha256(encoded({k:v for k,v in report.items() if k!='report_hash'}))


@pytest.mark.parametrize('cycles',[0,-1,31,True,False,None,'5',1.0,[],{}])
def test_invalid_cycles_refuse_before_temp_state_or_client(monkeypatch,cycles):
    def forbidden(*args,**kwargs):raise AssertionError('invalid workload cannot touch state')
    monkeypatch.setattr(trial.tempfile,'TemporaryDirectory',forbidden)
    monkeypatch.setattr(trial,'OpenAIClient',forbidden)
    with pytest.raises(trial.EvaluationError,match='CYCLES_MUST'):trial.evaluate(cycles=cycles)


@pytest.mark.parametrize('hook',['CANONICAL_READER','CANONICAL_LOOKUP','CANONICAL_RELATIONSHIP_LOOKUP'])
def test_ambient_canonical_hooks_refuse_before_fixture_creation(monkeypatch,hook):
    monkeypatch.setattr(pipeline,hook,lambda *args:'private')
    monkeypatch.setattr(trial.tempfile,'TemporaryDirectory',lambda **kwargs:pytest.fail('state created'))
    with pytest.raises(trial.EvaluationError,match='SEPARATE_PROCESS'):trial.evaluate()


def test_five_scenarios_with_attributable_evidence_no_network_or_credentials():
    report=trial.evaluate(cycles=5)
    assert report['status']=='PASS' and report['checks_passed']
    assert [r['scenario'] for r in report['scenarios']]==list(trial.SCENARIOS)
    assert [r['recorded_stop'] for r in report['scenarios']]==['SUCCEEDED','CANCELLED','BUDGET_EXHAUSTED','RECOVERY_REQUIRED','FAILED']
    assert [r['successful_targets'] for r in report['scenarios']]==[3,3,3,3,2]
    assert sum(r['unreceipted_successes'] for r in report['scenarios'])==1
    assert sum(r['expected_failed_targets'] for r in report['scenarios'])==1
    assert sum(r['explicit_requeued_targets'] for r in report['scenarios'])==8
    assert all(r['source_database_unchanged'] and r['stopped_history_preserved'] and r['prior_cycle_history_preserved'] for r in report['scenarios'])
    assert sum(r['old_result_staleness_checked'] for r in report['scenarios'])==4
    simulation=report['model_simulation']
    assert simulation['generations']==20 and simulation['token_counts']==35
    assert simulation['rejected_pre_generation_cost_probes']==10 and simulation['rejected_pre_generation_token_probes']==5
    assert simulation['input_tokens']==2000 and simulation['output_tokens']==1000
    assert simulation['estimated_cost_usd_at_synthetic_rates']==.004
    assert simulation['reserved_cost_usd_at_synthetic_rates']==.0276
    assert simulation['execution_reporting_verification_replay_model_calls']==0
    assert report['production_operations']==report['canonical_operations']==report['live_requests']==report['live_model_cost_usd']==0
    assert not report['credentials_used'];check_hash(report)
    raw=json.dumps(report)
    assert 'synthetic-evaluation-credential' not in raw and 'Projects/' not in raw and '/tmp/' not in raw
    assert len(encoded(report))<=trial.MAX_REPORT_BYTES


def test_maximum_cycle_workload_is_bounded_and_rotates_projects():
    # Exercise the real upper bound; historical state grows across all cycles.
    report=trial.evaluate(cycles=30)
    assert report['cycles']==30 and len(report['scenarios'])==30
    assert all(sum(r['scenario']==scenario for r in report['scenarios'])==6 for scenario in trial.SCENARIOS)
    for index,row in enumerate(report['scenarios']):
        offset=index%3;projects=trial.PROJECTS[offset:]+trial.PROJECTS[:offset]
        assert row['projects']==list(projects)
        assert [t['project'] for t in row['target_outcomes']]==[projects[1],projects[0],projects[2]]
    assert report['model_simulation']['generations']==120
    assert len(encoded(report))<=trial.MAX_REPORT_BYTES
    assert len(json.dumps(report,indent=2).encode()+b'\n')<=trial.MAX_REPORT_BYTES


@pytest.mark.parametrize('fault',['false_freshness','merged_overlap','wrong_receipt','wrong_scope'])
def test_evaluation_fails_when_reporting_invariants_regress(monkeypatch,fault):
    original=TaskRunner.report_queues
    def report(self,ids):
        result=original(self,ids)
        if fault=='false_freshness':result['result_freshness']='VERIFIED'
        elif fault=='merged_overlap':result['overlapping_targets']=[]
        elif fault=='wrong_receipt':result['receipt_counts']['COMPLETED_RECEIPT']=100
        else:result['projects']=[]
        return result
    monkeypatch.setattr(TaskRunner,'report_queues',report)
    with pytest.raises(trial.EvaluationError):trial.evaluate(cycles=2)


def test_evaluation_detects_old_result_falsely_reported_fresh(monkeypatch):
    original=TaskRunner.verify; seen=set()
    def verify(self,task_id):
        if task_id in seen:return {'status':'SUCCEEDED','verification':[None]*3}
        seen.add(task_id);return original(self,task_id)
    monkeypatch.setattr(TaskRunner,'verify',verify)
    with pytest.raises(trial.EvaluationError,match='OLD_RESULT_WRONGLY_FRESH'):trial.evaluate(cycles=2)


def test_probes_refuse_generation_when_cost_gate_is_removed(monkeypatch):
    original=trial._client
    def client(config,counters):
        return original(trial._config(),counters)
    monkeypatch.setattr(trial,'_client',client)
    with pytest.raises(trial.EvaluationError,match='MODEL_BUDGET_REJECTION_MISSING'):trial.evaluate(cycles=1)


def test_temp_workspace_is_removed_after_failure(monkeypatch):
    original=trial._setup; created=[]
    def setup(base):
        created.append(base);return original(base)
    def fail(*args,**kwargs):raise RuntimeError('private raw failure')
    monkeypatch.setattr(trial,'_setup',setup);monkeypatch.setattr(trial,'_cycle',fail)
    with pytest.raises(RuntimeError):trial.evaluate(cycles=1)
    assert created and all(not p.exists() for p in created)


@pytest.mark.parametrize('error',[RuntimeError('private credential text'),OSError('/private/path'),ValueError('private body')])
def test_cli_withholds_raw_exception_prose(monkeypatch,capsys,error):
    def fail(**kwargs):raise error
    monkeypatch.setattr(trial,'evaluate',fail)
    assert trial.main(['--cycles','1'])==2
    result=json.loads(capsys.readouterr().out)
    assert result['status']=='FAIL' and result['error']=='EVALUATION_UNAVAILABLE'
    assert 'private' not in json.dumps(result)


@pytest.mark.parametrize('kind',['existing','symlink'])
def test_cli_refuses_replacing_existing_or_linked_report(monkeypatch,tmp_path,capsys,kind):
    private=tmp_path/'private';private.write_text('preserve')
    output=tmp_path/'report.json'
    if kind=='existing':output.write_text('old')
    else:output.symlink_to(private)
    monkeypatch.setattr(trial,'evaluate',lambda **kwargs:{'status':'PASS'})
    assert trial.main(['--cycles','1','--output',str(output)])==2
    assert private.read_text()=='preserve' and (output.is_symlink() if kind=='symlink' else output.read_text()=='old')
    assert json.loads(capsys.readouterr().out)['status']=='FAIL'


def test_cli_saves_exact_private_report(monkeypatch,tmp_path,capsys):
    result={'status':'PASS','schema':trial.SCHEMA}
    monkeypatch.setattr(trial,'evaluate',lambda **kwargs:result)
    output=tmp_path/'report.json'
    assert trial.main(['--cycles','1','--output',str(output)])==0
    assert json.loads(output.read_text())==json.loads(capsys.readouterr().out)==result
    assert output.stat().st_mode & 0o077==0


def test_report_byte_limit_fails_closed(monkeypatch):
    monkeypatch.setattr(trial,'MAX_REPORT_BYTES',100)
    with pytest.raises(trial.EvaluationError,match='REPORT_BYTE_LIMIT'):trial.evaluate(cycles=1)


def test_setup_failure_closes_its_database(monkeypatch,tmp_path):
    import sqlite3
    captured=[]; original=trial.FreyaStateStore
    def store(path):
        obj=original(path);captured.append(obj);return obj
    def fail(*args,**kwargs):raise RuntimeError('synthetic registration failure')
    monkeypatch.setattr(trial,'FreyaStateStore',store)
    monkeypatch.setattr(trial.ProjectService,'prepare',fail)
    with pytest.raises(RuntimeError):trial._setup(tmp_path)
    assert captured
    with pytest.raises(sqlite3.ProgrammingError):captured[0]._conn.execute('SELECT 1')


def test_successful_trial_removes_its_temporary_state(monkeypatch):
    captured=[];original=trial._setup
    def setup(base):
        captured.append(base);return original(base)
    monkeypatch.setattr(trial,'_setup',setup)
    result=trial.evaluate(cycles=1)
    assert result['status']=='PASS' and captured and all(not p.exists() for p in captured)


def test_unrelated_verify_errors_do_not_count_as_staleness(monkeypatch):
    original=TaskRunner.verify;seen=set()
    def verify(self,task_id):
        if task_id in seen:raise trial.TaskError('UNRELATED_CORRUPTION')
        seen.add(task_id);return original(self,task_id)
    monkeypatch.setattr(TaskRunner,'verify',verify)
    with pytest.raises(trial.EvaluationError,match='UNEXPECTED_OLD_RESULT_VERIFY_ERROR'):trial.evaluate(cycles=2)


def test_cli_limits_emitted_pretty_body_before_any_output_file(monkeypatch,tmp_path,capsys):
    result={'items':[0]*10}
    limit=len(encoded(result))+1
    assert len(json.dumps(result,indent=2).encode())>limit
    monkeypatch.setattr(trial,'MAX_REPORT_BYTES',limit)
    monkeypatch.setattr(trial,'evaluate',lambda **kwargs:result)
    output=tmp_path/'report.json'
    assert trial.main(['--output',str(output)])==2 and not output.exists()
    assert json.loads(capsys.readouterr().out)['error']=='EVALUATION_REPORT_BYTE_LIMIT'


def test_new_file_in_stopped_history_is_detected_during_explicit_requeue(monkeypatch):
    original=trial._run;stopped=[]
    def run(runner,task):
        result=original(runner,task)
        entries=task.get('plan',{}).get('entries',[])
        if len(entries)==3 and result['status']=='CANCELLED':stopped.append(task['task_id'])
        if len(entries)==2 and stopped:
            (runner.brief.workspace.root/stopped[0]/'unexpected.json').write_text('{}')
        return result
    monkeypatch.setattr(trial,'_run',run)
    with pytest.raises(trial.EvaluationError,match='STOPPED_HISTORY_CHANGED'):trial.evaluate(cycles=2)


def test_new_file_in_prior_cycle_history_is_detected(monkeypatch):
    prepare=TaskRunner.prepare_execution;probes=trial._cost_probes;old=[];calls=[0]
    def execution(self,*args,**kwargs):
        result=prepare(self,*args,**kwargs)
        if not old:old.append(self.brief.workspace.root/result['task_id'])
        return result
    def probe(*args):
        result=probes(*args);calls[0]+=1
        if calls[0]==2:(old[0]/'unexpected.json').write_text('{}')
        return result
    monkeypatch.setattr(TaskRunner,'prepare_execution',execution);monkeypatch.setattr(trial,'_cost_probes',probe)
    with pytest.raises(trial.EvaluationError,match='PRIOR_CYCLE_HISTORY_CHANGED'):trial.evaluate(cycles=2)


@pytest.mark.parametrize('interrupted_only',[False,True])
def test_reporting_cannot_add_history_records(monkeypatch,interrupted_only):
    original=TaskRunner.report_queues
    def report(self,ids):
        result=original(self,ids)
        if not interrupted_only or result['queues'][0]['recorded_state']=='STEP_STARTED':
            (self.brief.workspace.root/ids[0]/'unexpected.json').write_text('{}')
        return result
    monkeypatch.setattr(TaskRunner,'report_queues',report)
    with pytest.raises(trial.EvaluationError,match='OBSERVATION_HISTORY_CHANGED'):
        trial.evaluate(cycles=4 if interrupted_only else 1)
