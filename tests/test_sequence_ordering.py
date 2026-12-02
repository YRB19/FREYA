"""Model ordering is a bound permutation, never a source of task arguments."""
import itertools
import json
import pytest
from freya import task_cli
from freya.task_tools import TaskError, TaskHandle, encoded
from test_task_sequences import runner, env, wire, child, bind, run, folder, rewrite
from test_openai_provider import client, response


def model(order=None, raw=None, **settings):
    reply=response()
    reply['output'][0]['content'][0]['text']=raw if raw is not None else json.dumps({'order':order or [],'reason':'Proposed fixed order.'})
    return client([{'input_tokens':100},reply],**settings)


def prepare(runner, tasks, **kwargs):
    return runner.prepare_sequence('UsageOS','Run the selected fixed tasks.',[bind(t) for t in tasks],**kwargs)


@pytest.mark.parametrize('order',list(itertools.permutations(['step1','step2','step3'])))
def test_real_provider_permutations_bind_preview_and_run_without_more_model_calls(runner,wire,order):
    tasks=[child(runner,k) for k in ['brief','json-check','github-check']]
    m=model(list(order)); parent=prepare(runner,tasks,client=m)
    plan=runner.inspect(parent['task_id'])['plan']
    assert plan['schema']=='freya.sequence-task.v2' and parent['model_called']
    assert [c['task_id'] for c in plan['children']]==[tasks[int(a[4:])-1]['task_id'] for a in order]
    assert len(m._http.calls)==2 and wire[0]==[]
    assert run(runner,parent)['status']=='SUCCEEDED'
    assert len(runner.verify(parent['task_id'])['verification'])==3
    assert run(runner,parent)['replayed'] and len(m._http.calls)==2


def test_prompt_contains_only_aliases_fixed_descriptions_project_and_operator_goal(runner,wire):
    tasks=[child(runner,'json-check'),child(runner,'github-check')]
    m=model(['step2','step1']);prepare(runner,tasks,client=m)
    count,request=[json.loads(req.data) for req,_ in m._http.calls]
    message=json.loads(request['input'][0]['content'])
    assert set(message)=={'project','goal','candidates'}
    assert all(set(c)=={'alias','description'} for c in message['candidates'])
    for value in ['Projects/UsageOS','owner/repo','a'*40,*[t['task_id'] for t in tasks],*[t['plan_hash'] for t in tasks]]:
        assert value not in request['input'][0]['content']
    assert request['tool_choice']=='none' and request['store'] is False and 'tools' not in request
    assert count['input']==request['input'] and wire[0]==[]


def test_clarification_saves_no_parent_or_child_action(runner,wire):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    result=prepare(runner,tasks,client=model())
    assert result['status']=='NEEDS_CLARIFICATION' and result['model_called']
    assert len(list(runner.brief.workspace.root.iterdir()))==2 and wire[0]==[]


@pytest.mark.parametrize('raw',[
 '{}','[]','{"order":["step1"],"reason":"missing"}',
 '{"order":["step1","step1"],"reason":"duplicate"}',
 '{"order":["step1","step4"],"reason":"outside"}',
 '{"order":[1,2],"reason":"types"}',
 '{"order":["step2","step1"],"reason":"ok","arguments":{}}',
 '{"order":[],"reason":"ok","order":["step1","step2"]}',
 '{"order":[],"reason":"sk-proj-'+ 'x'*100 +'"}',
])
def test_invalid_or_expanded_model_output_creates_no_parent(runner,raw):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    with pytest.raises(TaskError):prepare(runner,tasks,client=model(raw=raw))
    assert len(list(runner.brief.workspace.root.iterdir()))==2


@pytest.mark.parametrize('bad', ['scope','hash','state','project'])
def test_candidate_validation_precedes_credentials(runner,bad):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    steps=[bind(t) for t in tasks]
    project='UsageOS'
    if bad=='scope':steps.append(steps[0])
    if bad=='hash':steps[1]['plan_hash']='b'*64
    if bad=='state':run(runner,tasks[1])
    if bad=='project':project='Other'
    with pytest.raises(TaskError):runner.prepare_sequence(project,'Goal.',steps,client_factory=lambda:pytest.fail('credentials loaded'))


@pytest.mark.parametrize('change',['hash','state'])
def test_candidate_records_are_rechecked_after_model(runner,change):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    m=model(['step2','step1']);complete=m.complete
    def mutate(*args):
        result=complete(*args)
        if change=='hash':rewrite(runner,tasks[0],lambda p:p['request'].update(goal='Different goal.'))
        else:
            path=folder(runner,tasks[0])/'events.jsonl'
            events=[json.loads(line) for line in path.read_bytes().splitlines()]
            event={**events[0],'seq':1,'state':'STARTED'}
            with path.open('ab') as stream:stream.write(encoded(event)+b'\n')
        return result
    m.complete=mutate
    with pytest.raises(TaskError):prepare(runner,tasks,client=m)
    assert len(list(runner.brief.workspace.root.iterdir()))==2


def test_candidate_leases_held_during_model_request(runner):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    m=model(['step1','step2']);complete=m.complete
    def guarded(*args):
        for t in tasks:
            with pytest.raises(TaskError,match='TASK_BUSY'):run(runner,t)
        return complete(*args)
    m.complete=guarded
    assert prepare(runner,tasks,client=m)['status']=='PREPARED'


@pytest.mark.parametrize('mutate',[
 lambda p:p['proposal'].update(goal='Other'),
 lambda p:p['proposal'].update(project='Other'),
 lambda p:p['proposal'].update(authority='APPROVED'),
 lambda p:p['proposal'].update(extra='scope'),
 lambda p:p['proposal']['response'].update(order=[]),
 lambda p:p['proposal']['response'].update(order=['step2','step1']),
 lambda p:p['proposal']['candidates'][0].update(plan_hash='f'*64),
 lambda p:p['proposal']['model_budget'].update(max_model_calls=2),
 lambda p:p['proposal']['model_metrics'].update(output_tokens=True),
 lambda p:p.update(schema='freya.sequence-task.v1'),
])
def test_rehashed_proposal_tampering_fails_before_child_actions(runner,mutate):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    parent=prepare(runner,tasks,client=model(['step1','step2']))
    digest=rewrite(runner,parent,mutate)
    with pytest.raises(TaskError):runner.sequence.run(parent['task_id'],digest)
    assert all(runner.inspect(t['task_id'])['status']=='PREPARED' for t in tasks)


def test_invalid_metrics_and_provider_budget_errors_save_no_parent(runner):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    m=model(['step1','step2']);complete=m.complete
    def invalid(*args):
        text,metrics=complete(*args);return text,{**metrics,'estimated_cost_usd':999}
    m.complete=invalid
    with pytest.raises(TaskError):prepare(runner,tasks,client=m)
    from freya.model_client import ReasoningError
    with pytest.raises(ReasoningError):prepare(runner,tasks,client=model(['step1','step2'],max_cost_usd=.000001))
    assert len(list(runner.brief.workspace.root.iterdir()))==2


def test_cli_model_order_and_clarification_exit_codes(runner,env,monkeypatch,capsys):
    tasks=[child(runner,'brief'),child(runner,'json-check')]
    common=['--db-path',str(env[2].db_path),'--vault-root',str(env[0]),'--task-dir',str(runner.brief.workspace.root)]
    args=['prepare-sequence','UsageOS','Goal.','--ask','--config','unused.json']
    for t in tasks:args+=['--step',t['task_id'],t['plan_hash']]
    monkeypatch.setattr(task_cli,'_client',lambda path:model())
    assert task_cli.main(common+args)==2
    assert json.loads(capsys.readouterr().out)['status']=='NEEDS_CLARIFICATION'
    monkeypatch.setattr(task_cli,'_client',lambda path:model(['step2','step1']))
    assert task_cli.main(common+args)==0
    assert json.loads(capsys.readouterr().out)['plan']['schema']=='freya.sequence-task.v2'
