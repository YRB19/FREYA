"""Installed three-project reviewed source edits and non-adopting recovery."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from freya.projects import ProjectService
from freya.readonly_db import ReadOnlyStateView
from freya.state_store import FreyaStateStore

CHILD = r'''
import json,socket,sys
from unittest.mock import patch
from freya import document_cli,document_maintenance as dm
args=json.loads(sys.argv[1]);interrupt=sys.argv[2]=='interrupt';record=dm._record
def refuse(*args,**kwargs):raise AssertionError('external operation')
def journal(handle,events,digest,state,**kwargs):
    if interrupt and state=='SUCCEEDED':raise SystemExit(19)
    return record(handle,events,digest,state,**kwargs)
with patch('freya.model_client.load_api_key',refuse),patch.object(socket.socket,'connect',refuse),patch.object(dm,'_record',journal):
    raise SystemExit(document_cli.main(args))
'''


def validate(base):
    root=base/'vault'; root.mkdir(); db=base/'state.sqlite3'; tasks=base/'tasks'
    store=FreyaStateStore(db); sources={}; siblings=[]
    try:
        service=ProjectService(store,root)
        for name in ['Lumen','Prism','Harbor']:
            repo=root/'Projects'/name; repo.mkdir(parents=True)
            source=repo/'README.md'; source.write_text(f'# {name}\n\nStatus: draft\n\nKeep existing text.\n'); source.chmod(0o644)
            sources[name]=source
            sibling=repo/'unchanged.md'; sibling.write_text('Keep this document.\n'); siblings.append(sibling)
            request=service.prepare({'name':name,'canonical_path':f'Notion/{name}/{name}.md','aliases':[],
                'sources':[{'kind':'repository','scope':'tree','path':f'Projects/{name}'}]})
            service.decide(request['request_id'],'ACCEPT',reviewer='fixture',reason='Isolated document maintenance trial')
    finally: store._conn.close()
    with ReadOnlyStateView(db)._conn_ro() as connection: connection.execute('SELECT count(*) FROM projects').fetchone()
    def protected():
        return {str(p.relative_to(base)):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in [*siblings,db,Path(str(db)+'-wal')] if p.exists()}
    protected_before=protected()
    original={name:p.read_bytes() for name,p in sources.items()}
    old=base/'old.txt'; old.write_text('Status: draft')
    new=base/'new.txt'; new.write_text('Status: reviewed')
    common=['--db-path',str(db),'--vault-root',str(root),'--task-dir',str(tasks)]
    def invoke(*args,code=0,interrupt=False):
        result=subprocess.run([sys.executable,'-I','-c',CHILD,json.dumps([*common,*args]),'interrupt' if interrupt else 'normal'],
                              cwd='/',capture_output=True,text=True,timeout=30)
        assert result.returncode==code,result.stdout+result.stderr
        return json.loads(result.stdout) if result.stdout.strip() else None
    def prepare(name):
        return invoke('prepare',name,f'Projects/{name}/README.md','--old-text-file',str(old),'--new-text-file',str(new))
    def apply(task,**kwargs):
        return invoke('apply',task['task_id'],'--expected-plan',task['plan_hash'],'--exclusive-access',**kwargs)
    def journal(task):return (tasks/task['task_id']/'events.jsonl').read_bytes()
    prepared={name:prepare(name) for name in sources}; competing=prepare('Lumen')
    plans={task['task_id']:(tasks/task['task_id']/'plan.json').read_bytes() for task in [*prepared.values(),competing]}
    assert original=={name:p.read_bytes() for name,p in sources.items()}
    lumen=prepared['Lumen']
    assert invoke('apply',lumen['task_id'],'--expected-plan',lumen['plan_hash'],code=2)['error']=='EXCLUSIVE_SOURCE_ACCESS_REQUIRED'
    assert apply(lumen)['status']=='SUCCEEDED'
    assert invoke('verify',lumen['task_id'])['verification']['source_freshness']=='RESULT_MATCH'
    assert sources['Lumen'].read_bytes()==original['Lumen'].replace(b'Status: draft',b'Status: reviewed')
    assert apply(competing,code=2)['error']=='STALE_DOCUMENT_OR_CATALOG'
    prism=prepared['Prism']; apply(prism,code=19,interrupt=True)
    interrupted_journal=journal(prism)
    report=invoke('reconcile',prism['task_id'])
    assert report['observations']['source']=='RESULT_BYTES_MATCH' and not report['observations']['adopted']
    assert report['observations']['stage']=='ABSENT'
    assert apply(prism,code=2)['status']=='RECOVERY_REQUIRED'
    assert invoke('verify',prism['task_id'],code=2)['error']=='DOCUMENT_SUCCESS_RECEIPT_REQUIRED'
    assert journal(prism)==interrupted_journal
    harbor=prepared['Harbor']; sources['Harbor'].write_bytes(original['Harbor']+b'External edit.\n')
    assert apply(harbor,code=2)['error']=='STALE_DOCUMENT_OR_CATALOG'
    fresh=prepare('Harbor'); plans[fresh['task_id']]=(tasks/fresh['task_id']/'plan.json').read_bytes()
    assert apply(fresh)['status']=='SUCCEEDED'
    assert invoke('verify',fresh['task_id'])['verification']['source_freshness']=='RESULT_MATCH'
    assert sources['Harbor'].read_bytes()==original['Harbor'].replace(b'Status: draft',b'Status: reviewed')+b'External edit.\n'
    source_before=sources['Lumen'].read_bytes(); sources['Lumen'].write_bytes(source_before+b'New external change.\n')
    success_journal=journal(lumen)
    replay=apply(lumen)
    assert replay['replayed'] and replay['source_freshness']=='NOT_CHECKED'
    assert invoke('verify',lumen['task_id'],code=2)['error']=='DOCUMENT_RESULT_MISMATCH'
    assert invoke('reconcile',lumen['task_id'])['observations']['source']=='CHANGED'
    assert journal(lumen)==success_journal and sources['Lumen'].read_bytes()==source_before+b'New external change.\n'
    for task_id,body in plans.items():assert (tasks/task_id/'plan.json').read_bytes()==body
    assert protected()==protected_before and not (root/'Notion').exists()
    return {'schema':'freya.installed-document-validation.v1','status':'PASS','projects':3,
        'prepared_edits':5,'durable_success_receipts':2,'independent_result_checks_before_external_change':2,
        'missing_receipt_result_left_unadopted':True,'stale_previews_rejected':2,
        'new_explicit_preview_preserved_external_text':True,'completed_replay_is_historical':True,
        'source_changes_only_at_exact_reviewed_paths':True,'protected_siblings_database_unchanged':True,
        'plan_bytes_unchanged':True,'observation_and_replay_preserved_journals':True,
        'live_requests':0,'credentials_used':False,'canonical_operations':0,'production_operations':0}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path);args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='freya-installed-document-') as temporary:report=validate(Path(temporary))
    body=json.dumps(report,indent=2)+'\n'
    if args.output:
        with args.output.open('x') as stream:stream.write(body)
    print(body)
