"""Installed new-project coding session with confined writes and synthetic HTTP."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

CHILD = r'''
import sys
sys.dont_write_bytecode=True
import io,json,os,socket,sqlite3
from pathlib import Path
from unittest.mock import patch
from freya import brain_cli
from freya.openai_provider import OpenAIClient

args=json.loads(sys.argv[1]);workspace=Path(args[1]).resolve();base=workspace.parent
original_open=os.open;paths={};write_fds=set();authorized_open=False;violations=[];http=[]
def location(value,dir_fd=None):
    if isinstance(value,int):return paths.get(value,Path('/unapproved-descriptor'))
    p=Path(value)
    return (paths.get(dir_fd,Path('/unapproved-descriptor'))/p if dir_fd is not None and dir_fd!=-1 and not p.is_absolute() else p).resolve()
def allowed(p):return p==workspace or workspace in p.parents
def audit(event,values):
    if event=='open' and values[2]&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):
        ok=authorized_open or (values[0] in write_fds if isinstance(values[0],int) else allowed(location(values[0])))
        if not ok:violations.append('write');raise RuntimeError('write outside private workspace')
    if event in {'sqlite3.connect','socket.connect','socket.bind','socket.getaddrinfo','subprocess.Popen'}:
        violations.append(event);raise RuntimeError('external operation')
    if event in {'os.mkdir','os.remove','os.rmdir','os.chmod','os.chown','os.truncate','os.utime','os.link','os.symlink'}:
        directory=values[1] if event in {'os.remove','os.rmdir'} else values[2] if event in {'os.mkdir','os.chmod','os.chown'} and len(values)>2 else None
        if not allowed(location(values[0],directory)):
            violations.append(event);raise RuntimeError('mutation outside private workspace')
    if event=='os.rename':
        if not all(allowed(location(values[i],values[i+2])) for i in (0,1)):
            violations.append(event);raise RuntimeError('rename outside private workspace')
sys.addaudithook(audit)
def opened(value,flags,*rest,**kw):
    global authorized_open
    target=location(value,kw.get('dir_fd'))
    writing=flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
    if writing and not allowed(target):violations.append('open');raise RuntimeError('write outside private workspace')
    authorized_open=bool(writing)
    try:fd=original_open(value,flags,*rest,**kw)
    finally:authorized_open=False
    paths[fd]=target
    if writing:write_fds.add(fd)
    else:write_fds.discard(fd)
    return fd
os.open=opened
def refuse(*args,**kwargs):raise AssertionError('credentials/canonical access')
# Exercise tripwires before the operation; those expected refusals are separate.
for probe in (lambda:(base/'forbidden.txt').write_text('refuse'),lambda:sqlite3.connect(':memory:')):
    try:probe()
    except RuntimeError:pass
    else:raise AssertionError('guard did not refuse')
assert len(violations)==2;violations.clear()
class HTTP:
    def open(self,request,**kwargs):
        body=json.loads(request.data);http.append(request.full_url)
        assert request.get_header('Authorization')=='Bearer synthetic-brain-credential'
        if request.full_url.endswith('/input_tokens'):value={'input_tokens':100}
        else:
            assert body['store'] is False and body['tool_choice']=='none' and 'tools' not in body
            packet=json.loads(body['input'][0]['content'])
            text=json.dumps({'findings':[{'text':'The supplied context describes a local reading tracker.','evidence_ids':[packet['evidence'][0]['evidence_id']]}],
              'unknowns':['Runtime behavior has not been verified.'],'suggestions':['Document the intended persistence design.']})
            if packet.get('response_contract')=='freya.brain.documentation.v1':
                source=next(e for e in packet['evidence'] if e['kind']=='source_excerpt')
                quote=source['text'][:160]
                if body['model']=='gpt-invalid-support':quote='Invented supporting quotation not in the source.'
                text=json.dumps({'sections':[{'title':'Architecture','paragraphs':[{
                    'text':'The supplied source records the reading tracker design; runtime behavior remains unverified.',
                    'evidence_ids':[source['evidence_id']],
                    'support':[{'evidence_id':source['evidence_id'],'quote':quote}]}]}],
                    'unknowns':['Runtime behavior has not been verified.'],'suggestions':[]})
            if body['model']=='gpt-invalid-citation':
                text=json.dumps({'findings':[{'text':'Private withheld model text.','evidence_ids':['invented']}],
                  'unknowns':[],'suggestions':[]})
            value={'status':'completed','output':[{'type':'message','role':'assistant','status':'completed','content':[{'type':'output_text','text':text,'annotations':[]}]}],
              'usage':{'input_tokens':100,'output_tokens':50}}
        return io.BytesIO(json.dumps(value).encode())
def client(config,**kwargs):
    obj=OpenAIClient(config,api_key='synthetic-brain-credential',**kwargs);obj._http=HTTP();return obj
with patch('freya.model_client.load_api_key',refuse),patch('freya.mcp_adapter.ObsidianMCPAdapter.__init__',refuse),patch('freya.state_store.FreyaStateStore.__init__',refuse),patch('freya.openai_provider.OpenAIClient',client):
    code=brain_cli.main(args)
assert not violations,violations
print(json.dumps({'guard_checks':2,'guard_violations':0,'synthetic_http_requests':len(http),'live_requests':0}))
raise SystemExit(code)
'''


def fingerprint(root):
    return {str(p.relative_to(root)): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_ino, p.stat().st_mode)
            for p in root.rglob('*') if p.is_file()}


def validate(base):
    project = base / 'NewProject'; project.mkdir(); workspace = base / 'private'
    config = base / 'model.json'
    config.write_text(json.dumps({'model': 'gpt-test', 'input_usd_per_million': 1,
                                 'output_usd_per_million': 2, 'max_cost_usd': .02}))
    protected = base / 'production-fixture'; protected.mkdir()
    for name in ['state.sqlite3', 'canonical.md', 'recovery.json']: (protected / name).write_text('Preserve this fixture.\n')
    initial = fingerprint(protected); calls = []
    def invoke(*args, code=0, state=workspace):
        before = fingerprint(project)
        result = subprocess.run([sys.executable, '-I', '-c', CHILD, json.dumps(['--workspace', str(state), *args])],
                                cwd='/', capture_output=True, text=True, timeout=30)
        assert result.returncode == code, result.stdout + result.stderr
        rows = [json.loads(line) for line in result.stdout.splitlines()]; guard = rows.pop()
        assert guard['guard_violations'] == 0 and guard['guard_checks'] == 2
        calls.append(guard)
        assert fingerprint(project) == before and fingerprint(protected) == initial
        return rows[-1]
    result = invoke('init', '--project-root', str(project), '--name', 'NewProject', '--purpose', 'A local reading tracker.')
    assert result['status'] == 'INITIALIZED' and result['files'] == 0
    (project / 'README.md').write_text('# Reading tracker\n\nIntended design: local SQLite persistence.\n')
    (project / 'app.py').write_text('raise RuntimeError("Project code must never execute during observation")\n')
    invoke('note', 'Use SQLite initially; this is an intended design decision.')
    watched = invoke('watch', '--polls', '1', '--interval', '1', '--draft-doc')
    assert watched['updates'] == watched['drafts'] == 1 and not watched['model_called']
    preview = invoke('ask', 'What do you think of the persistence design?')
    assert preview['status'] == 'PREVIEW' and not preview['model_called']
    assert any(e['kind'] == 'source_excerpt' for e in preview['packet']['evidence'])
    advice = invoke('ask', 'What do you think of the persistence design?', '--ask', '--config', str(config))
    assert advice['authority'] == 'UNVERIFIED_MODEL_REASONING' and advice['advice_id']
    draft = invoke('draft-doc', '--ask', '--config', str(config))
    assert 'requires review' in draft['content'] and 'SQLite' in draft['content']
    assert Path(draft['draft_path']).read_text() == draft['content']
    assert invoke('verify', draft['draft_id'])['status'] == 'CURRENT'
    history = fingerprint(workspace)
    invalid_config = base / 'invalid-model.json'
    invalid_config.write_text(json.dumps({**json.loads(config.read_text()), 'model': 'gpt-invalid-citation'}))
    withheld = invoke('ask', 'Explain the project', '--ask', '--config', str(invalid_config), code=2)
    assert withheld['error'] == 'MODEL_RESPONSE_VALIDATION_FAILED'
    assert withheld['failure_kind'] == 'INVALID_CITATION' and withheld['model_called'] is True
    assert 'Private withheld model text' not in json.dumps(withheld)
    assert fingerprint(workspace) == history
    invalid_config.write_text(json.dumps({**json.loads(config.read_text()), 'model': 'gpt-invalid-support'}))
    withheld = invoke('draft-doc', '--ask', '--config', str(invalid_config), code=2)
    assert withheld['error'] == 'MODEL_RESPONSE_VALIDATION_FAILED' and withheld['failure_kind'] == 'INVALID_SUPPORT'
    assert withheld['model_called'] is True and fingerprint(workspace) == history
    assert 'Citation and quote appendix' in draft['content']
    assert draft['content'].index('## Architecture') < draft['content'].index('## Observed source files')
    (project / 'app.py').write_text('database = "SQLite"\n')
    assert invoke('verify', draft['draft_id'], code=2)['status'] == 'STALE'
    assert fingerprint(workspace) == history
    assert invoke('refresh')['changed'] == ['app.py']
    (project / 'README.md').unlink()
    assert invoke('refresh')['removed'] == ['README.md']
    assert invoke('status')['status'] == 'CURRENT'
    history = fingerprint(workspace)
    assert invoke('refresh')['status'] == 'UNCHANGED'
    assert fingerprint(workspace) == history
    empty = base / 'Empty'; empty.mkdir(); other = base / 'empty-private'
    invoke('init', '--project-root', str(empty), '--name', 'Empty', state=other)
    assert invoke('ask', 'What is known?', '--ask', state=other)['status'] == 'NO_EVIDENCE'
    assert not list(empty.iterdir())
    # The same original root exceeds the old whole-project limits but admits an
    # explicit persisted source/document/test scope without reading the archive.
    archive = project / 'archive'; archive.mkdir()
    for n in range(205): (archive / f'file{n}.py').write_text('x' * 3000)
    (project / 'README.md').write_text('# Reading tracker\n')
    (project / 'tests').mkdir(); (project / 'tests' / 'test_app.py').write_text('# Offline test contract\n')
    (project / 'app.py').write_text('"""GET routing overview."""\n' + '# filler\n' * 90 +
        'def route(path):\n    return path\n' + '# filler\n' * 90 + 'def do_GET():\n    return route("/")\n')
    assert invoke('init', '--project-root', str(project), '--name', 'TooLarge', state=base / 'too-large', code=2)['error'] == 'PROJECT_TEXT_BUDGET_EXCEEDED'
    scoped = base / 'scoped-private'
    result = invoke('init', '--project-root', str(project), '--name', 'Scoped', '--include', 'app.py',
                    '--include', 'README.md', '--include', 'tests', state=scoped)
    assert result['files'] == 3 and result['coverage'] == 'SCOPED_SUPPORTED_TEXT'
    assert json.loads((scoped / 'session.json').read_text())['root'] == str(project.resolve())
    preview = invoke('ask', 'Which GET routing boundaries are visible?', state=scoped)['packet']
    assert preview['scope']['omitted_boundary_entries'] == 1
    excerpts = [e['text'] for e in preview['evidence'] if e['kind'] == 'source_excerpt']
    assert any('def route(' in text for text in excerpts) and any('def do_GET(' in text for text in excerpts)
    draft = invoke('draft-doc', state=scoped)
    assert invoke('verify', draft['draft_id'], state=scoped)['status'] == 'CURRENT'
    assert invoke('refresh', state=scoped)['status'] == 'UNCHANGED'
    return {'schema': 'freya.installed-second-brain.v1', 'status': 'PASS', 'operations': len(calls),
            'empty_project_through_coding_and_documentation': True, 'restart_context': 'PASS',
            'unchanged_refresh_has_no_new_records': True, 'stale_draft_refused': True,
            'operator_notes_retained': True, 'guard_checks': sum(c['guard_checks'] for c in calls),
            'guard_violations': 0, 'synthetic_http_requests': sum(c['synthetic_http_requests'] for c in calls),
            'live_requests': 0, 'credentials_loaded': False, 'project_writes_by_freya': 0,
            'scoped_original_root_with_document_source_tests': True, 'ranked_late_multi_window_excerpts': True,
            'invalid_completed_response_diagnostic': 'PASS',
            'cited_documentation_and_invalid_support_refusal': 'PASS',
            'production_connections': 0, 'canonical_operations': 0, 'service_activation': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--output', type=Path); args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='freya-installed-brain-') as temporary: report = validate(Path(temporary))
    body = json.dumps(report, indent=2) + '\n'
    if args.output:
        with args.output.open('x') as stream: stream.write(body)
    print(body)
