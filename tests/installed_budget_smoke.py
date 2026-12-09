"""Installed cross-process budget trial: synthetic model requests, no live state."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from freya import pipeline
from freya.planning_budget import PlanningBudget
from freya.projects import ProjectService
from freya.readonly_db import ReadOnlyStateView
from freya.state_store import FreyaStateStore, hash_file
from freya.task_runner import TaskRunner


CHILD = r'''
import io,json,socket,sys
from unittest.mock import patch
from freya import reasoning_cli
from freya.openai_provider import OpenAIClient
args=json.loads(sys.argv[1]);fail=sys.argv[2]=='timeout';calls=[]
class HTTP:
    def open(self,request,**kwargs):
        calls.append(request.full_url)
        if fail:raise TimeoutError('synthetic private prose')
        value={'input_tokens':100} if request.full_url.endswith('/input_tokens') else {
            'status':'completed','output':[{'type':'message','role':'assistant','status':'completed',
            'content':[{'type':'output_text','text':'{"findings":[],"unknowns":["Implementation unverified."],"suggestions":[]}',
                        'annotations':[]}]}],'usage':{'input_tokens':100,'output_tokens':50}}
        return io.BytesIO(json.dumps(value).encode())
def factory(config,**kwargs):
    client=OpenAIClient(config,api_key='synthetic-credential',**kwargs);client._http=HTTP();return client
def refuse(*args,**kwargs):raise AssertionError('external operation')
with patch.object(reasoning_cli,'OpenAIClient',factory),patch('freya.model_client.load_api_key',refuse),patch.object(socket.socket,'connect',refuse):
    code=reasoning_cli.main(args)
print(json.dumps({'synthetic_http_requests':len(calls)}))
raise SystemExit(code)
'''

CONTENDER = r'''
import sys,time
from freya.planning_budget import PlanningBudget,BudgetError
from freya.openai_provider import OpenAIConfig
for _ in range(200):
    try:
        PlanningBudget(sys.argv[1],sys.argv[2]).reserve(OpenAIConfig('gpt-test',1,5,.1),'OPENAI')
        raise SystemExit(0)
    except BudgetError as exc:
        if str(exc)=='SHARED_PLANNING_BUDGET_EXHAUSTED':raise SystemExit(2)
        if str(exc)!='PLANNING_BUDGET_BUSY':raise
        time.sleep(.02)
raise SystemExit(3)
'''


def validate(base):
    if any(getattr(pipeline, name) is not None for name in ['CANONICAL_READER','CANONICAL_LOOKUP','CANONICAL_RELATIONSHIP_LOOKUP']):
        raise AssertionError('ambient canonical adapter')
    root = base / 'vault'; root.mkdir()
    db = base / 'state.sqlite3'; store = FreyaStateStore(db)
    try:
        projects = ProjectService(store, root)
        sources = []
        for name in ['Lumen','Prism','Harbor']:
            repo = root / 'Projects' / name; repo.mkdir(parents=True)
            config = repo / 'config.json'; config.write_text('{"cycle":1}')
            source = repo / 'design.freya-chat.json'
            source.write_text(json.dumps({'schema':'freya.conversation.v1','id':name,'title':'Database',
                'messages':[{'id':'u1','role':'user','speaker':'Fixture','intent':'decision',
                'timestamp':'2026-12-09T10:00:00+05:30','blocks':[{'type':'text','text':f'Use PostgreSQL for {name}.'}]}]}))
            sources.extend([config, source])
            request = projects.prepare({'name':name,'canonical_path':f'Notion/{name}/{name}.md','aliases':[],
                'sources':[{'kind':'repository','path':f'Projects/{name}','scope':'tree'}]})
            projects.decide(request['request_id'],'ACCEPT',reviewer='fixture',reason='Isolated shared budget trial')
        for source in sources[1::2]:
            relative = str(source.relative_to(root)); store.touch_seen(relative,hash_file(source))
            pipeline.handle_file(source,relative,'changed',store)
    finally:
        store._conn.close()
    # Materialize SQLite's empty read-coordination WAL before the byte baseline.
    with ReadOnlyStateView(db)._conn_ro() as connection:
        connection.execute('SELECT count(*) FROM files').fetchone()
    def fingerprint():
        return {str(p.relative_to(base)):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in [*sources, db, Path(str(db)+'-wal')] if p.exists()}
    before = fingerprint()
    ledger = base / 'budget'
    command = [sys.executable,'-I','-m','freya.budget_cli','--budget-dir',str(ledger),'--vault-root',str(root)]
    def cli(*args, code=0):
        result = subprocess.run([*command,*args],capture_output=True,text=True,cwd='/',timeout=15)
        assert result.returncode == code, result.stdout
        return json.loads(result.stdout)
    initial = cli('init','--max-cost-usd','0.008064','--max-requests','4')
    settings = base / 'model.json'
    settings.write_text(json.dumps({'model':'gpt-test','input_usd_per_million':1,'output_usd_per_million':5,
        'max_cost_usd':.1,'max_input_tokens':2048,'max_output_tokens':128}))
    codes, counts = [], []
    for project, failure in [('Lumen','none'),('Prism','timeout'),('Harbor','none'),('Lumen','none')]:
        args = ['--db-path',str(db),'--vault-root',str(root),project,'What was recorded?','--query','PostgreSQL',
                '--ask','--config',str(settings),'--budget-dir',str(ledger)]
        process = subprocess.run([sys.executable,'-I','-c',CHILD,json.dumps(args),failure],
                                 capture_output=True,text=True,cwd='/',timeout=15)
        codes.append(process.returncode)
        offset = process.stdout.rfind('\n{"synthetic_http_requests":')
        assert offset >= 0, process.stdout + process.stderr
        counts.append(json.loads(process.stdout[offset:])['synthetic_http_requests'])
        if len(codes) == 4: assert json.loads(process.stdout[:offset])['error'] == 'SHARED_PLANNING_BUDGET_EXHAUSTED'
    assert codes == [0,2,0,2] and counts == [2,1,2,0], (codes,counts)
    view = cli('show')
    assert view['reserved_requests'] == 3 and view['remaining_requests'] == 1 and view['remaining_cost_usd'] == '0'
    assert view['head_hash'] != initial['head_hash']
    cli('init','--max-cost-usd','1','--max-requests','4',code=2)
    snapshot = {p.name:p.read_bytes() for p in ledger.iterdir()}
    runner = TaskRunner(db,root,base / 'tasks')
    task = runner.prepare_check('Lumen',['Projects/Lumen/config.json'])
    assert runner.run(task['task_id'],task['plan_hash'])['status'] == 'SUCCEEDED'
    runner.verify(task['task_id']); assert runner.run(task['task_id'],task['plan_hash'])['replayed']
    assert cli('show') == view and snapshot == {p.name:p.read_bytes() for p in ledger.iterdir()}
    contender = PlanningBudget(base / 'contenders',root,create=True,max_cost_usd='1',max_requests=2)
    children = [subprocess.Popen([sys.executable,'-I','-c',CONTENDER,str(contender.workspace.root),str(root)],
                                stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd='/') for _ in range(6)]
    outcomes = []
    try:
        for child in children:
            _, error = child.communicate(timeout=20)
            assert child.returncode in {0,2}, error.decode()
            outcomes.append(child.returncode)
    finally:
        for child in children:
            if child.poll() is None: child.kill(); child.wait(timeout=5)
    assert sorted(outcomes) == [0,0,2,2,2,2]
    assert contender.inspect()['reserved_requests'] == 2
    assert before == fingerprint(), {'before':before,'after':fingerprint()}
    assert not (root / 'Notion').exists()
    return {'schema':'freya.installed-budget-validation.v1','status':'PASS','projects':3,
            'separate_process_asks':4,'successful_answers':2,'ambiguous_failure_kept_reserved':True,
            'exhausted_before_count':True,'synthetic_http_requests':5,'durable_reserved_usd':view['reserved_cost_usd'],
            'concurrent_processes':6,'concurrent_admissions':2,'concurrent_exhaustions':4,
            'execution_verification_replay_inspection_preserved_budget':True,'source_database_unchanged':True,
            'live_requests':0,'live_credentials_used':False,'canonical_operations':0,'production_operations':0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='freya-installed-budget-') as temporary:
        report = validate(Path(temporary))
    body = json.dumps(report,indent=2)+'\n'
    if args.output:
        with args.output.open('x') as stream: stream.write(body)
    print(body)
