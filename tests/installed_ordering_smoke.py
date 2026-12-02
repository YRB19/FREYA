"""Installed CLI model ordering via synthetic real OpenAI transport, no credentials."""
import argparse
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from freya import task_cli
from freya.openai_provider import OpenAIClient, OpenAIConfig
from freya.projects import ProjectService
from freya.state_store import FreyaStateStore


def validate(base):
    root=base/'vault';repo=root/'Projects/Lumen';repo.mkdir(parents=True)
    source=repo/'config.json';source.write_text('{}')
    db=base/'state.sqlite3';store=FreyaStateStore(db)
    projects=ProjectService(store,root)
    req=projects.prepare({'name':'Lumen','canonical_path':'Notion/Lumen/Lumen.md','aliases':[],
        'sources':[{'kind':'repository','path':'Projects/Lumen','scope':'tree'}]})
    projects.decide(req['request_id'],'ACCEPT',reviewer='fixture',reason='Isolated ordering trial')
    store._conn.close()
    def fingerprints():return [hashlib.sha256(p.read_bytes()).hexdigest() for p in (source,db)]
    before=fingerprints();calls=[];order=[]
    class HTTP:
        def open(self,request,**kwargs):
            calls.append(request.full_url)
            if request.full_url.endswith('/input_tokens'):value={'input_tokens':100}
            else:value={'status':'completed','output':[{'type':'message','role':'assistant','status':'completed',
                'content':[{'type':'output_text','text':json.dumps({'order':order,'reason':'Synthetic order.'}),'annotations':[]}]}],
                'usage':{'input_tokens':100,'output_tokens':50}}
            return io.BytesIO(json.dumps(value).encode())
    def factory(path):
        obj=OpenAIClient(OpenAIConfig(model='gpt-test',input_usd_per_million=1,output_usd_per_million=5,max_cost_usd=.1),api_key='synthetic-credential')
        obj._http=HTTP();return obj
    args=['--db-path',str(db),'--vault-root',str(root),'--task-dir',str(base/'tasks')]
    def invoke(*tail,expected=0):
        out=io.StringIO()
        with redirect_stdout(out):code=task_cli.main(args+list(tail))
        result=json.loads(out.getvalue());assert code==expected,result
        return result
    with patch.object(task_cli,'_client',factory):
        children=[invoke('prepare-check','Lumen','--file','Projects/Lumen/config.json') for _ in range(2)]
        steps=[v for t in children for v in ('--step',t['task_id'],t['plan_hash'])]
        tail=['prepare-sequence','Lumen','Order these two checks.',*steps,'--ask','--config','synthetic-unused.json']
        assert invoke(*tail,expected=2)['status']=='NEEDS_CLARIFICATION'
        order[:]=['step2','step1']
        parent=invoke(*tail);task_id,digest=parent['task_id'],parent['plan_hash']
        plan=invoke('show',task_id)['plan']
        assert plan['schema']=='freya.sequence-task.v2'
        assert [c['task_id'] for c in plan['children']]==[c['task_id'] for c in reversed(children)]
        assert len(calls)==4
        assert invoke('run',task_id,'--expected-plan',digest)['status']=='SUCCEEDED'
        assert len(invoke('verify',task_id)['verification'])==2
        assert invoke('run',task_id,'--expected-plan',digest)['replayed'] and len(calls)==4
    assert fingerprints()==before
    return {'schema':'freya.installed-sequence-ordering.v1','status':'PASS','synthetic_http_requests':4,
        'external_requests':0,'credentials_used':False,'source_and_database_unchanged':True,'canonical_operations':0,'production_operations':0}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='freya-installed-ordering-') as temp:report=validate(Path(temp))
    if args.output:args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
