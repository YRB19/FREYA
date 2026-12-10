"""Exact reviewed source replacement with durable interruption boundaries."""
from contextlib import contextmanager
import fcntl
import json
import os
import socket
import stat

import pytest

from freya import document_cli, document_maintenance as dm
from freya.document_maintenance import DocumentMaintenance
from freya.projects import ProjectService
from freya.task_tools import TaskError, encoded, sha256
from test_task_selection import runner, env
from test_project_context import fingerprint

REL = 'Projects/UsageOS/README.md'
BEFORE = '# UsageOS\r\n\r\nStatus: draft\r\n\r\nKeep café.\r\n'
AFTER = BEFORE.replace('Status: draft', 'Status: reviewed')


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(socket.socket, 'connect', lambda *a: pytest.fail('live network'))
    monkeypatch.setattr('freya.model_client.load_api_key', lambda *a: pytest.fail('secret loading'))


@pytest.fixture
def doc(runner, env, tmp_path):
    path = env[0] / REL; path.write_bytes(BEFORE.encode()); path.chmod(0o644)
    return DocumentMaintenance(env[2].db_path, env[0], tmp_path / 'document-tasks', create_workspace=True), path


def prepare(doc, **kwargs):
    service, _ = doc
    return service.prepare(kwargs.get('project','UsageOS'), kwargs.get('path',REL),
                           kwargs.get('old','Status: draft'), kwargs.get('new','Status: reviewed'))


def apply(doc, task):
    return doc[0].apply(task['task_id'], task['plan_hash'], exclusive_access=True)


def folder(doc, task): return doc[0].workspace.root / task['task_id']


def history(doc, task): return (folder(doc,task) / 'events.jsonl').read_bytes()


def rewrite(doc, task, change):
    path = folder(doc,task) / 'plan.json'; record = json.loads(path.read_bytes())
    change(record['plan']); record['plan_hash'] = sha256(encoded(record['plan'])); path.write_bytes(encoded(record))


def test_exact_preview_apply_independent_verify_preserves_source_bytes_modes_and_db(doc, env):
    before = fingerprint(env[2]); task = prepare(doc)
    assert doc[1].read_bytes() == BEFORE.encode() and task['status'] == 'PREPARED'
    assert task['plan']['before'] == BEFORE and task['plan']['after'] == AFTER
    assert '-Status: draft' in task['plan']['diff'] and '+Status: reviewed' in task['plan']['diff']
    result = apply(doc,task)
    assert result['status'] == 'SUCCEEDED' and result['verification']['source_freshness'] == 'RESULT_MATCH'
    assert doc[1].read_bytes() == AFTER.encode() and stat.S_IMODE(doc[1].stat().st_mode) == 0o644
    assert doc[0].verify(task['task_id'])['verification']['sha256'] == sha256(AFTER.encode())
    assert fingerprint(env[2]) == before and not (folder(doc,task) / dm.STAGE).exists()
    assert json.loads((folder(doc,task) / 'plan.json').read_bytes())['plan'] == task['plan']


def test_completed_replay_and_show_are_local_even_after_external_change(doc, monkeypatch):
    task = prepare(doc); apply(doc,task); before = history(doc,task)
    doc[1].write_text('External edit.')
    with pytest.raises(TaskError): doc[0].verify(task['task_id'])
    monkeypatch.setattr(dm,'_source',lambda *a,**k:pytest.fail('source opened during replay'))
    monkeypatch.setattr(doc[0].context.view,'_conn_ro',lambda:pytest.fail('database opened during replay'))
    result = apply(doc,task)
    assert result['replayed'] and result['source_freshness'] == 'NOT_CHECKED'
    assert doc[0].inspect(task['task_id'])['recorded_state'] == 'SUCCEEDED' and history(doc,task) == before


@pytest.mark.parametrize('expected,exclusive', [(None,True),('x',True),('0'*64,True),('',True),('valid',False),('valid',1)])
def test_review_hash_and_exclusive_access_are_required(doc, expected, exclusive):
    task = prepare(doc); before = history(doc,task)
    with pytest.raises(TaskError): doc[0].apply(task['task_id'],task['plan_hash'] if expected == 'valid' else expected,exclusive_access=exclusive)
    assert doc[1].read_bytes() == BEFORE.encode() and history(doc,task) == before


@pytest.mark.parametrize('path',['Notion/UsageOS/UsageOS.md','../README.md','Projects/UsageOS/.hidden.md',
    '/tmp/readme.md','Projects/UsageOS/config.json','Projects/UsageOS/secrets.md','Other/README.md'])
def test_source_scope_rejections_create_no_task(doc,path):
    with pytest.raises((TaskError,ValueError)): prepare(doc,path=path)
    assert list(doc[0].workspace.root.iterdir()) == [] and doc[1].read_bytes() == BEFORE.encode()


@pytest.mark.parametrize('old,new',[('missing','replacement'),('Status: draft','Status: draft'),('', 'x'),
    ('Status: draft','x'*8001),('Status: draft','bad\x00text'),('Status: draft','sk-proj-'+'x'*100)])
def test_invalid_or_secret_replacement_is_not_persisted(doc,old,new):
    with pytest.raises(TaskError): prepare(doc,old=old,new=new)
    assert list(doc[0].workspace.root.iterdir()) == []


def test_duplicate_match_empty_result_and_oversized_source_are_refused(doc):
    doc[1].write_text('same same')
    with pytest.raises(TaskError): prepare(doc,old='same',new='other')
    doc[1].write_text('same')
    with pytest.raises(TaskError): prepare(doc,old='same',new='')
    doc[1].write_bytes(b'x'*(dm.LIMITS['document_bytes']+1))
    with pytest.raises(TaskError): prepare(doc,old='x',new='y')


@pytest.mark.parametrize('fault',['bytes','inode','mode','directory','catalog'])
def test_stale_previews_never_start_or_overwrite_external_state(doc, env, fault):
    task = prepare(doc); journal = history(doc,task)
    if fault == 'bytes': doc[1].write_text('External content.')
    elif fault == 'inode':
        other = doc[1].with_suffix('.new'); other.write_bytes(BEFORE.encode()); other.chmod(0o644); other.replace(doc[1])
    elif fault == 'mode': doc[1].chmod(0o600)
    elif fault == 'directory':
        parent = doc[1].parent; parent.rename(parent.with_name('old-repository')); parent.mkdir()
        doc[1].write_bytes(BEFORE.encode()); doc[1].chmod(0o644)
    else:
        projects = ProjectService(env[2],env[0])
        req = projects.prepare({'name':'Prism','canonical_path':'Notion/Prism/Prism.md','aliases':[],
            'sources':[{'kind':'repository','scope':'tree','path':'Projects/Prism'}]})
        projects.decide(req['request_id'],'ACCEPT',reviewer='fixture',reason='Catalog invalidation')
    external = doc[1].read_bytes()
    with pytest.raises(TaskError): apply(doc,task)
    assert doc[1].read_bytes() == external and history(doc,task) == journal


def test_competing_previews_cannot_apply_second_edit(doc):
    first = prepare(doc); second = prepare(doc,new='Status: other')
    apply(doc,first)
    with pytest.raises(TaskError): apply(doc,second)
    assert doc[1].read_bytes() == AFTER.encode()


@pytest.mark.parametrize('fault',['symlink','hardlink','fifo','directory','executable','world_writable','readonly','bad_utf8','unsafe_parent','repo_symlink'])
def test_unsafe_files_and_walks_are_refused(doc,fault):
    if fault in {'symlink','fifo','directory'}:
        doc[1].unlink()
        if fault == 'symlink': doc[1].symlink_to('/private/missing')
        elif fault == 'fifo': os.mkfifo(doc[1])
        else: doc[1].mkdir()
    elif fault == 'hardlink': os.link(doc[1],doc[1].with_suffix('.copy'))
    elif fault in {'executable','world_writable','readonly'}: doc[1].chmod({'executable':0o755,'world_writable':0o666,'readonly':0o444}[fault])
    elif fault == 'bad_utf8': doc[1].write_bytes(b'\xff')
    elif fault == 'unsafe_parent': doc[1].parent.chmod(0o777)
    else:
        parent=doc[1].parent; parent.rename(parent.with_name('actual')); parent.symlink_to(parent.with_name('actual'))
    with pytest.raises(TaskError): prepare(doc)
    assert list(doc[0].workspace.root.iterdir()) == []


@pytest.mark.parametrize('entry',['source','directory','task'])
def test_cooperating_leases_block_before_effects(doc,entry):
    task = prepare(doc); before = history(doc,task)
    target = doc[1] if entry == 'source' else doc[1].parent if entry == 'directory' else folder(doc,task) / '.lock'
    fd = os.open(target,os.O_RDONLY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with pytest.raises(TaskError): apply(doc,task)
    finally: os.close(fd)
    assert history(doc,task) == before and doc[1].read_bytes() == BEFORE.encode()


@pytest.mark.parametrize('field',['after','diff','limits','extra','schema','task_id','request'])
def test_rehashed_forged_contracts_are_rejected(doc,field):
    task = prepare(doc)
    def change(plan):
        if field == 'limits': plan['limits']['source_replacements']=2
        elif field == 'extra': plan['shell']='unavailable'
        elif field == 'request': plan['request']['new']='Other.'
        else: plan[field]='forged'
    rewrite(doc,task,change)
    with pytest.raises(TaskError,match='INVALID_DOCUMENT_PLAN_OR_JOURNAL'): doc[0].inspect(task['task_id'])
    assert doc[1].read_bytes() == BEFORE.encode()


@pytest.mark.parametrize('fault',['seq_bool','time','detail','state','partial','stage_identity','mode'])
def test_forged_or_partial_journals_are_rejected(doc,fault):
    task = prepare(doc); apply(doc,task)
    path=folder(doc,task)/'events.jsonl'; events=[json.loads(line) for line in path.read_bytes().splitlines()]
    if fault == 'seq_bool': events[0]['seq']=False
    elif fault == 'time': events[0]['time']='no time'
    elif fault == 'detail': events[0]['detail']={'approved':True}
    elif fault == 'state': del events[-2]
    elif fault == 'partial': path.write_bytes(path.read_bytes()[:-1]); events=None
    elif fault == 'stage_identity': events[-1]['detail']['identity']['inode']+=1
    else: events[-1]['detail']['mode']=True
    if events is not None: path.write_bytes(b'\n'.join(encoded(e) for e in events)+b'\n')
    with pytest.raises(TaskError): doc[0].verify(task['task_id'])


def test_private_partial_stage_failure_never_changes_source(doc,monkeypatch):
    task=prepare(doc); original=os.write
    monkeypatch.setattr(os,'write',lambda fd,body:original(fd,body[:5]))
    result=apply(doc,task)
    assert result['status']=='FAILED' and doc[1].read_bytes()==BEFORE.encode()
    assert (folder(doc,task)/dm.STAGE).read_bytes()==AFTER.encode()[:5]
    before=history(doc,task); apply(doc,task); assert history(doc,task)==before


@pytest.mark.parametrize('point',['STAGED','WRITE_STARTED','SUCCEEDED'])
def test_process_interruption_preserves_uncertainty_and_never_replays(doc,monkeypatch,point):
    task=prepare(doc); original=dm._record
    class Interrupted(BaseException): pass
    def stop(handle,events,digest,state,**kwargs):
        if state==point: raise Interrupted()
        return original(handle,events,digest,state,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(dm,'_record',stop)
        with pytest.raises(Interrupted): apply(doc,task)
    expected=AFTER if point=='SUCCEEDED' else BEFORE
    assert doc[1].read_bytes()==expected.encode()
    before=history(doc,task)
    monkeypatch.setattr(os,'replace',lambda *a,**k:pytest.fail('uncertain source replayed'))
    assert apply(doc,task)['status']=='RECOVERY_REQUIRED'
    observed=doc[0].reconcile(task['task_id'])
    assert observed['observations']['source']==('RESULT_BYTES_MATCH' if point=='SUCCEEDED' else 'BEFORE_MATCH')
    assert observed['observations']['adopted'] is False and observed['observations']['actions_replayed']==0
    with pytest.raises(TaskError): doc[0].verify(task['task_id'])
    assert history(doc,task)==before


@pytest.mark.parametrize('fault',['replace','directory_fsync','receipt','stage_fsync'])
def test_caught_io_failures_have_visible_nonreplaying_outcomes(doc,monkeypatch,fault):
    task=prepare(doc); original_fsync=os.fsync; original_record=dm._record
    def fsync(fd):
        info=os.fstat(fd)
        if fault=='directory_fsync' and dm._identity(info)==dm._identity(doc[1].parent.stat()): raise OSError('private')
        if fault=='stage_fsync' and stat.S_ISREG(info.st_mode) and info.st_size==len(AFTER.encode()): raise OSError('private')
        return original_fsync(fd)
    def record(handle,events,digest,state,**kwargs):
        if fault=='receipt' and state=='SUCCEEDED': raise OSError('private')
        return original_record(handle,events,digest,state,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(os,'fsync',fsync); patch.setattr(dm,'_record',record)
        if fault=='replace': patch.setattr(os,'replace',lambda *a,**k:(_ for _ in ()).throw(OSError('private')))
        result=apply(doc,task)
    assert result['status']==('FAILED' if fault=='stage_fsync' else 'RECOVERY_REQUIRED')
    assert doc[1].read_bytes()==(AFTER if fault in {'directory_fsync','receipt'} else BEFORE).encode()
    before=history(doc,task); apply(doc,task); doc[0].reconcile(task['task_id']); assert history(doc,task)==before


def test_external_edit_detected_at_final_precheck_is_preserved(doc,monkeypatch):
    task=prepare(doc); fresh=doc[0]._fresh
    def changed(plan): doc[1].write_text('External content.'); fresh(plan)
    monkeypatch.setattr(doc[0],'_fresh',changed)
    assert apply(doc,task)['status']=='FAILED' and doc[1].read_text()=='External content.'


def test_no_newline_diff_and_changed_result_after_verify(doc):
    doc[1].write_text('old'); task=prepare(doc,old='old',new='new')
    assert '\\ No newline at end of file' in task['plan']['diff']
    apply(doc,task); before=history(doc,task)
    doc[1].chmod(0o600)
    with pytest.raises(TaskError): doc[0].verify(task['task_id'])
    assert doc[0].reconcile(task['task_id'])['observations']['source']=='RESULT_BYTES_MATCH'
    assert history(doc,task)==before


def test_cli_full_flow_and_required_explicit_application(doc,env,tmp_path,capsys):
    old=tmp_path/'old.txt'; old.write_text('Status: draft')
    new=tmp_path/'new.txt'; new.write_text('Status: reviewed')
    common=['--db-path',str(env[2].db_path),'--vault-root',str(env[0]),'--task-dir',str(doc[0].workspace.root)]
    assert document_cli.main([*common,'prepare','UsageOS',REL,'--old-text-file',str(old),'--new-text-file',str(new)])==0
    task=json.loads(capsys.readouterr().out)
    args=[*common,'apply',task['task_id'],'--expected-plan',task['plan_hash']]
    assert document_cli.main(args)==2 and json.loads(capsys.readouterr().out)['error']=='EXCLUSIVE_SOURCE_ACCESS_REQUIRED'
    assert document_cli.main([*args,'--exclusive-access'])==0
    assert json.loads(capsys.readouterr().out)['status']=='SUCCEEDED'
    for command in ['show','verify','reconcile']:
        assert document_cli.main([*common,command,task['task_id']])==0; capsys.readouterr()


def test_existing_runner_refuses_document_plan(doc,runner):
    task=prepare(doc)
    from freya.task_runner import TaskRunner
    other=TaskRunner(runner.brief.context.view.db_path,doc[0].context.root,doc[0].workspace.root,create_workspace=False)
    with pytest.raises(TaskError): other.run(task['task_id'],task['plan_hash'])
    check=other.prepare_check('UsageOS',['Projects/UsageOS/config.json'])
    with pytest.raises(TaskError): doc[0].apply(check['task_id'],check['plan_hash'],exclusive_access=True)
    with pytest.raises(TaskError): other.prepare_sequence('UsageOS','Explicit fixed tasks.',[
        {'task_id':t['task_id'],'plan_hash':t['plan_hash']} for t in [task,check]])
    assert doc[1].read_bytes()==BEFORE.encode()


def test_extended_metadata_is_refused_before_preparation(doc,monkeypatch):
    monkeypatch.setattr(dm,'_unsupported_metadata',lambda fd:True)
    with pytest.raises(TaskError,match='EXTENDED_METADATA'): prepare(doc)
    assert list(doc[0].workspace.root.iterdir())==[]


def test_native_extended_metadata_is_not_discarded(doc):
    if dm.sys.platform=='darwin':
        import subprocess
        subprocess.run(['/bin/chmod','+a','everyone allow read',str(doc[1])],check=True,capture_output=True)
    else: os.setxattr(doc[1],'user.freya-fixture',b'fixture')
    with pytest.raises(TaskError,match='EXTENDED_METADATA'): prepare(doc)
    assert doc[1].read_bytes()==BEFORE.encode()


def test_existing_private_stage_is_never_overwritten(doc):
    task=prepare(doc); stage=folder(doc,task)/dm.STAGE; stage.write_text('Unrelated.'); stage.chmod(0o600)
    assert apply(doc,task)['status']=='FAILED'
    assert stage.read_text()=='Unrelated.' and doc[1].read_bytes()==BEFORE.encode()


def test_success_receipt_io_uncertainty_cannot_claim_completion(doc,monkeypatch):
    task=prepare(doc); record=dm._record
    def fail(handle,events,digest,state,**kwargs):
        if state in {'SUCCEEDED','RECOVERY_REQUIRED'}:raise OSError('private')
        return record(handle,events,digest,state,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(dm,'_record',fail)
        result=apply(doc,task)
    assert result['status']=='RECOVERY_REQUIRED' and result['journal_update']=='UNCONFIRMED'
    assert result['recorded_state']=='WRITE_STARTED' and doc[1].read_bytes()==AFTER.encode()
    assert apply(doc,task)['status']=='RECOVERY_REQUIRED'


def test_reconciliation_partial_coverage_is_explicit_and_read_only(doc,env,capsys):
    task=prepare(doc); before=history(doc,task); doc[1].unlink()
    args=['--db-path',str(env[2].db_path),'--vault-root',str(env[0]),'--task-dir',str(doc[0].workspace.root),
          'reconcile',task['task_id']]
    assert document_cli.main(args)==2
    report=json.loads(capsys.readouterr().out)
    assert report['observation_status']=='PARTIAL' and report['observations']['source']=='UNAVAILABLE'
    assert report['observations']['stage_identity_attested'] is None
    assert history(doc,task)==before


def test_plan_byte_limit_leaves_no_unreviewable_task(doc):
    doc[1].write_bytes(b'A'*8000+b'\t'*24000)
    with pytest.raises(TaskError,match='PLAN_BYTE_LIMIT'): prepare(doc,old='A'*8000,new='B'*8000)
    assert list(doc[0].workspace.root.iterdir())==[]


def test_deep_descriptor_walk_retains_exact_source_scope(doc):
    path=doc[1].parent.joinpath(*(['nested']*40),'document.md'); path.parent.mkdir(parents=True)
    path.write_bytes(BEFORE.encode()); path.chmod(0o644)
    rel=str(path.relative_to(doc[0].context.root))
    task=prepare(doc,path=rel)
    assert apply(doc,task)['status']=='SUCCEEDED' and path.read_bytes()==AFTER.encode()
    assert doc[1].read_bytes()==BEFORE.encode()


def test_fsync_error_after_complete_receipt_does_not_append_duplicate_sequence(doc,monkeypatch):
    task=prepare(doc); journal=folder(doc,task)/'events.jsonl'; real_fsync=os.fsync
    def fsync(fd):
        if dm._identity(os.fstat(fd))==dm._identity(journal.stat()) and b'"state":"SUCCEEDED"' in journal.read_bytes():
            raise OSError('private')
        return real_fsync(fd)
    with monkeypatch.context() as patch:
        patch.setattr(os,'fsync',fsync)
        result=apply(doc,task)
    assert result['status']=='RECOVERY_REQUIRED' and result['journal_update']=='UNCONFIRMED'
    events=doc[0].inspect(task['task_id'])['journal']
    assert [e['seq'] for e in events]==list(range(5)) and events[-1]['state']=='SUCCEEDED'
    assert doc[1].read_bytes()==AFTER.encode()


def test_observation_respects_other_cooperating_writers(doc):
    task=prepare(doc); apply(doc,task); before=history(doc,task)
    fd=os.open(doc[1].parent,os.O_RDONLY|os.O_DIRECTORY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with pytest.raises(TaskError,match='BUSY'): doc[0].verify(task['task_id'])
        report=doc[0].reconcile(task['task_id'])
        assert report['observation_status']=='PARTIAL' and report['observations']['source']=='UNAVAILABLE'
    finally: os.close(fd)
    assert history(doc,task)==before


def test_group_readable_document_retains_mode_and_group(doc):
    doc[1].chmod(0o640); group=doc[1].stat().st_gid
    task=prepare(doc)
    assert task['plan']['source']['file']['group']==group
    assert apply(doc,task)['status']=='SUCCEEDED'
    assert doc[1].stat().st_gid==group and stat.S_IMODE(doc[1].stat().st_mode)==0o640
    assert doc[0].verify(task['task_id'])['verification']['source_freshness']=='RESULT_MATCH'
    observations=doc[0].reconcile(task['task_id'])['observations']
    assert observations['stage']=='ABSENT' and observations['stage_identity_attested'] is None


def alternate_group(doc):
    for group in os.getgroups():
        if group==doc[1].stat().st_gid: continue
        try: os.chown(doc[1],-1,group)
        except PermissionError: continue
        return group
    pytest.skip('No permitted supplementary group for native preservation fixture')


@pytest.mark.parametrize('failure',[False,True])
def test_supplementary_group_preserved_or_edit_refused_before_write_intent(doc,monkeypatch,failure):
    group=alternate_group(doc); doc[1].chmod(0o640); task=prepare(doc)
    assert group!=doc[0].workspace.root.stat().st_gid
    if failure:
        def deny(*args): raise PermissionError('fixture')
        monkeypatch.setattr(os,'fchown',deny)
    result=apply(doc,task)
    assert result['status']==('FAILED' if failure else 'SUCCEEDED')
    assert doc[1].stat().st_gid==group and stat.S_IMODE(doc[1].stat().st_mode)==0o640
    assert doc[1].read_bytes()==(BEFORE if failure else AFTER).encode()
    if failure:
        assert all(e['state']!='WRITE_STARTED' for e in doc[0].inspect(task['task_id'])['journal'])
    else: doc[0].verify(task['task_id'])


def test_group_change_invalidates_preview_and_verified_result(doc):
    task=prepare(doc); original=doc[1].stat().st_gid; changed=alternate_group(doc)
    before=history(doc,task)
    with pytest.raises(TaskError,match='STALE'): apply(doc,task)
    assert history(doc,task)==before and doc[1].read_bytes()==BEFORE.encode()
    os.chown(doc[1],-1,original)
    assert apply(doc,task)['status']=='SUCCEEDED'
    os.chown(doc[1],-1,changed)
    with pytest.raises(TaskError,match='RESULT_MISMATCH'): doc[0].verify(task['task_id'])
