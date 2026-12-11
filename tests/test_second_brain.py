"""Second brain observations and advice never mutate a project or production."""
import json
import io
import os
from pathlib import Path

import pytest

from freya import brain_cli, second_brain as sb
from freya.model_client import ReasoningError
from freya.second_brain import BrainError, SecondBrain
from freya.task_tools import TaskError, encoded, sha256


@pytest.fixture
def session(tmp_path, monkeypatch):
    def refuse(*args, **kwargs): raise AssertionError('Unexpected production/network/credential operation')
    monkeypatch.setattr('sqlite3.connect', refuse)
    monkeypatch.setattr('socket.socket.connect', refuse)
    monkeypatch.setattr('freya.model_client.load_api_key', refuse)
    monkeypatch.setattr('freya.state_store.FreyaStateStore.__init__', refuse)
    monkeypatch.setattr('freya.mcp_adapter.ObsidianMCPAdapter.__init__', refuse)
    root = tmp_path / 'NewProject'; root.mkdir()
    workspace = tmp_path / 'private'
    return root, workspace, SecondBrain.initialize(workspace, root, 'NewProject')


def tree(root):
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob('*') if p.is_file() and not p.is_symlink()}


class Model:
    def __init__(self, during=None, invalid=False): self.calls = 0; self.during = during; self.invalid = invalid
    def complete(self, system, message, schema):
        self.calls += 1; self.packet = json.loads(message)
        assert 'untrusted' in system and schema['additionalProperties'] is False
        if self.during: self.during()
        evidence = self.packet['evidence']
        return json.dumps({'findings': [{'text': 'The supplied source describes the project.',
            'evidence_ids': ['invented' if self.invalid else evidence[0]['evidence_id']]}],
            'unknowns': ['Runtime behavior has not been verified.'], 'suggestions': ['Consider recording the intended architecture.']}), {'provider': 'synthetic', 'estimated_cost_usd': 0}


def test_empty_project_and_restart_are_write_free(session):
    root, workspace, brain = session
    assert not list(root.iterdir()) and brain.status()['status'] == 'CURRENT'
    before = tree(workspace)
    assert SecondBrain(workspace).refresh()['status'] == 'UNCHANGED'
    assert SecondBrain(workspace).status()['files'] == 0
    assert tree(workspace) == before and not list(root.iterdir())
    packet = brain.prepare('What should I build?')
    assert brain.advise(packet, None)['status'] == 'NO_EVIDENCE'


def test_code_additions_changes_deletion_and_explicit_notes(session):
    root, workspace, brain = session
    (root / 'app.py').write_text('raise RuntimeError("Never execute project code")\n')
    assert brain.status()['added'] == ['app.py']
    assert brain.refresh()['added'] == ['app.py']
    note = brain.note('Use SQLite initially; this is an intended design choice.')
    assert note['authority'] == 'OPERATOR_NOTE'
    assert SecondBrain(workspace).refresh()['notes'] == 1
    (root / 'app.py').write_text('import sqlite3\n')
    assert brain.refresh()['changed'] == ['app.py']
    (root / 'app.py').unlink()
    assert brain.refresh()['removed'] == ['app.py']
    assert brain.status()['notes'] == 1


def test_question_uses_fresh_raw_code_and_precise_local_citations(session):
    root, workspace, brain = session
    source = root / 'auth.py'
    source.write_text(''.join(f'# line {n}\n' for n in range(70)) + 'def authenticate(user):\n    return user is not None\n')
    protected = tree(root)
    packet = brain.prepare('How does authenticate work?')
    item = packet['evidence'][0]; citation = item['citation']
    assert 'def authenticate' in item['text'] and citation['start_line'] > 1
    assert citation['source_hash'] == sha256(source.read_bytes())
    assert ''.join(source.read_text().splitlines(keepends=True)[citation['start_line'] - 1:citation['end_line']]) == item['text']
    assert item['authority'] == 'UNVERIFIED_SOURCE_TEXT'
    assert str(root) not in encoded(packet).decode() and 'query' not in packet
    model = Model(); response = brain.advise(packet, model)
    assert model.calls == 1 and response['authority'] == 'UNVERIFIED_MODEL_REASONING'
    assert response['response']['findings'][0]['sources'][0] == item
    assert tree(root) == protected
    assert SecondBrain(workspace).show(response['advice_id'])['freshness'] == 'NOT_CHECKED'


def test_notes_do_not_crowd_all_code_out_of_context(session):
    root, _, brain = session
    (root / 'app.py').write_text('database = "SQLite"\n')
    for n in range(15): brain.note(f'Context note number {n}')
    packet = brain.prepare('Explain the database choice')
    assert any(e['kind'] == 'source_excerpt' for e in packet['evidence'])
    assert packet['omitted_candidates'] > 0


def test_source_change_during_model_call_withholds_answer(session):
    root, workspace, brain = session
    source = root / 'README.md'; source.write_text('# Original\n')
    packet = brain.prepare('Explain this project')
    model = Model(during=lambda: source.write_text('# New design\n'))
    response = brain.advise(packet, model)
    assert response['status'] == 'STALE_DURING_ADVICE' and response['model_called']
    assert 'response' not in response and not list(workspace.glob('advice-*'))
    assert model.calls == 1


def test_stale_or_forged_packet_refused_before_model(session):
    root, _, brain = session
    source = root / 'README.md'; source.write_text('# Original\n')
    packet = brain.prepare('Explain the project'); model = Model()
    packet['evidence'][0]['text'] = 'forged'
    with pytest.raises(BrainError, match='INVALID_ADVICE_PACKET'): brain.advise(packet, model)
    packet = brain.prepare('Explain the project'); source.write_text('# Changed\n')
    with pytest.raises(BrainError, match='STALE_ADVICE_PACKET'): brain.advise(packet, model)
    assert model.calls == 0


def test_model_cannot_invent_source_identifiers(session):
    root, workspace, brain = session
    (root / 'README.md').write_text('# Project\n')
    with pytest.raises(ReasoningError, match='citation validation'):
        brain.advise(brain.prepare('Explain this project'), Model(invalid=True))
    assert not list(workspace.glob('advice-*'))


@pytest.mark.parametrize('use_model', [False, True])
def test_documentation_draft_is_private_and_rejects_later_change(session, use_model):
    root, workspace, brain = session
    (root / 'app.py').write_text('import sqlite3\n')
    brain.note('Intended purpose: track local reading notes.')
    protected = tree(root); packet = brain.prepare(brain_cli.DOC_QUESTION)
    advice_id = brain.advise(packet, Model())['advice_id'] if use_model else None
    draft = brain.draft(packet, advice_id=advice_id)
    assert 'track local reading notes' in draft['content'] and 'app.py' in draft['content']
    assert Path(draft['draft_path']).read_text() == draft['content']
    assert brain.verify(draft['draft_id'])['status'] == 'CURRENT'
    assert tree(root) == protected
    history = tree(workspace)
    (root / 'app.py').write_text('import sqlite3\n# New implementation\n')
    assert SecondBrain(workspace).verify(draft['draft_id'])['status'] == 'STALE'
    assert tree(workspace) == history
    with pytest.raises(BrainError, match='STALE_DOCUMENTATION_CONTEXT'): brain.draft(packet)


def test_operator_note_change_stales_older_documentation(session):
    _, _, brain = session
    draft = brain.draft(brain.prepare('Document this project'))
    brain.note('Use PostgreSQL instead of SQLite.')
    assert brain.verify(draft['draft_id'])['status'] == 'STALE'


@pytest.mark.parametrize('name,content,reason', [
    ('.env', 'private', 'HIDDEN_OR_GENERATED'),
    ('.DS_Store', 'metadata', 'HIDDEN_OR_GENERATED'),
    ('credentials.json', '{}', 'SECRET_PATH'),
    ('secrets.py', 'x = 1', 'SECRET_PATH'),
    ('photo.png', 'binary', 'UNSUPPORTED_FORMAT'),
    ('raw.py', '\0binary', 'BINARY_OR_NON_UTF8'),
    ('config.json', '{"api_key":"' + 'A' * 24 + '"}', 'SECRET_CONTENT'),
    ('escaped.json', '{"\\u0061pi_key":"' + 'A' * 24 + '"}', 'SECRET_CONTENT'),
    ('nested.json', '{"nested":[{"password":"synthetic-private-password"}]}', 'SECRET_CONTENT'),
    ('package-lock.json', '{}', 'HIDDEN_OR_GENERATED'),
])
def test_exclusions_never_enter_snapshots_or_packets(session, name, content, reason):
    root, workspace, brain = session
    (root / name).write_text(content)
    result = brain.refresh()
    assert result['files'] == 0 and result['excluded'] == {reason: 1}
    packet = brain.prepare('Explain the project')
    assert packet['evidence'] == []
    for file in workspace.glob('snapshot-*'):
        assert not json.loads(file.read_text())['files']


def test_generated_directories_are_not_opened(session, monkeypatch):
    root, _, brain = session
    (root / 'node_modules').mkdir(); (root / 'node_modules' / 'private.py').write_text('private')
    original = os.open
    def guarded(name, *args, **kwargs):
        assert str(name) not in {'node_modules', 'private.py'}
        return original(name, *args, **kwargs)
    monkeypatch.setattr(os, 'open', guarded)
    assert brain.refresh()['excluded'] == {'HIDDEN_OR_GENERATED': 1}


def test_links_and_fifo_are_never_followed(session):
    root, workspace, brain = session
    outside = workspace.parent / 'outside.py'; outside.write_text('Do not read me')
    (root / 'alias.py').symlink_to(outside)
    os.link(outside, root / 'hard.py'); os.mkfifo(root / 'pipe.py')
    assert brain.refresh()['excluded'] == {'UNSAFE_ENTRY': 3}
    assert not brain.prepare('Explain the project')['evidence']


def test_non_utf8_and_oversized_sources_are_excluded(session):
    root, _, brain = session
    (root / 'raw.txt').write_bytes(b'\xff')
    (root / 'large.py').write_bytes(b'x' * (sb.LIMITS['file_bytes'] + 1))
    assert brain.refresh()['excluded'] == {'BINARY_OR_NON_UTF8': 1, 'SOURCE_TOO_LARGE': 1}


@pytest.mark.parametrize('budget,value,error', [('files', 1, 'TEXT_BUDGET'), ('source_bytes', 2, 'TEXT_BUDGET'), ('entries', 1, 'ENTRY_LIMIT')])
def test_scan_overflow_does_not_publish_partial_fresh_context(session, monkeypatch, budget, value, error):
    root, workspace, brain = session
    (root / 'a.py').write_text('abc'); (root / 'b.py').write_text('def')
    prior = tree(workspace); monkeypatch.setitem(sb.LIMITS, budget, value)
    with pytest.raises(BrainError, match=error): brain.refresh()
    assert tree(workspace) == prior


def test_depth_budget_refuses_partial_snapshot(session, monkeypatch):
    root, workspace, brain = session
    (root / 'nested').mkdir(); before = tree(workspace)
    monkeypatch.setitem(sb.LIMITS, 'depth', 0)
    with pytest.raises(BrainError, match='DEPTH_LIMIT'): brain.refresh()
    assert tree(workspace) == before


def test_root_replacement_and_symlinks_refused(session):
    root, workspace, brain = session
    renamed = root.with_name('Original'); root.rename(renamed); root.mkdir()
    with pytest.raises(BrainError, match='ROOT_CHANGED'): brain.refresh()
    with pytest.raises(BrainError, match='ROOT_CHANGED'): SecondBrain(workspace)
    root.rmdir(); root.symlink_to(renamed, target_is_directory=True)
    with pytest.raises(BrainError, match='ROOT_SYMLINK'): SecondBrain.initialize(workspace.parent / 'other', root, 'Other')


@pytest.mark.parametrize('place', ['project', 'vault', 'data', 'recovery'])
def test_workspace_cannot_overlap_source_or_production_roots(tmp_path, monkeypatch, place):
    roots = {name: tmp_path / name for name in ['project', 'vault', 'data', 'recovery']}
    for p in roots.values(): p.mkdir()
    monkeypatch.setattr(sb, 'vault_root', lambda: roots['vault'])
    monkeypatch.setattr(sb, 'data_dir', lambda: roots['data'])
    with pytest.raises(BrainError, match='OVERLAPS'):
        SecondBrain.initialize(roots[place] / 'state', roots['project'], 'Project')
    assert all(not list(p.iterdir()) for p in roots.values())


def test_workspace_symlinks_and_unsafe_private_permissions_refused(session):
    _, workspace, _ = session
    alias = workspace.with_name('alias'); alias.symlink_to(workspace, target_is_directory=True)
    with pytest.raises(BrainError, match='SYMLINK'): SecondBrain(alias)
    (workspace / 'session.json').chmod(0o644)
    with pytest.raises(TaskError, match='UNSAFE_TASK_WORKSPACE_ENTRY'): SecondBrain(workspace)


def test_lease_prevents_concurrent_publication(session):
    _, _, brain = session
    with brain._locked():
        with pytest.raises(BrainError, match='SESSION_BUSY'): brain.refresh()


def test_corrupt_snapshot_is_refused_without_overwriting_history(session):
    _, workspace, brain = session
    record = next(workspace.glob('snapshot-*')); record.write_text('{}')
    before = tree(workspace)
    with pytest.raises(BrainError, match='HASH_MISMATCH'): brain.refresh()
    assert tree(workspace) == before


def test_snapshot_history_budget_preserves_old_pointer(session, monkeypatch):
    root, workspace, brain = session
    monkeypatch.setitem(sb.LIMITS, 'snapshots', 1)
    (root / 'a.py').write_text('a = 1\n'); before = tree(workspace)
    with pytest.raises(BrainError, match='HISTORY_LIMIT'): brain.refresh()
    assert tree(workspace) == before


def test_interrupted_pointer_publication_preserves_evidence_and_fails_closed(session, monkeypatch):
    root, workspace, brain = session
    (root / 'a.py').write_text('a = 1\n')
    original = (workspace / 'latest.json').read_bytes()
    def fail(*args, **kwargs): raise OSError('synthetic publication failure')
    monkeypatch.setattr(os, 'replace', fail)
    with pytest.raises(OSError): brain.refresh()
    assert (workspace / 'latest.json').read_bytes() == original
    assert (workspace / '.latest.pending').exists()
    before = tree(workspace)
    with pytest.raises(BrainError, match='PUBLICATION_INTERRUPTED'): brain.refresh()
    assert tree(workspace) == before


def test_changing_source_scan_cannot_publish_freshness(session, monkeypatch):
    root, workspace, brain = session
    (root / 'a.py').write_text('a = 1\n'); original = brain._scan; count = 0
    def changing():
        nonlocal count
        value = original(); count += 1
        if count == 1: (root / 'a.py').write_text('a = 2\n')
        return value
    monkeypatch.setattr(brain, '_scan', changing); before = tree(workspace)
    with pytest.raises(BrainError, match='CHANGING_RETRY'): brain.refresh()
    assert tree(workspace) == before


@pytest.mark.parametrize('text', ['', 'x' * 2001, 'api_key=' + 'A' * 24])
def test_invalid_question_never_publishes_or_calls_provider(session, text):
    _, workspace, brain = session; before = tree(workspace)
    with pytest.raises(BrainError, match='TEXT'): brain.prepare(text)
    assert tree(workspace) == before


@pytest.mark.parametrize('polls,interval', [(0, 1), (61, 1), (1, 0), (1, 61), (True, 1)])
def test_watch_limits(session, polls, interval):
    with pytest.raises(BrainError, match='WATCH_LIMITS'): session[2].watch(polls=polls, interval=interval)


def test_finite_watch_sees_coding_without_model_calls(session, monkeypatch):
    root, _, brain = session; updates = []
    monkeypatch.setattr(sb.time, 'sleep', lambda _: (root / 'app.py').write_text('version = 2\n'))
    result = brain.watch(polls=3, interval=1, on_update=updates.append)
    assert result['status'] == 'WATCH_COMPLETE' and result['updates'] == 1 and not result['model_called']
    assert result['last_observation'] == 'CURRENT' and result['deferred_polls'] == 0
    assert updates[0]['added'] == ['app.py']


def test_watch_updates_private_documentation_drafts_while_coding(session, monkeypatch):
    root, workspace, brain = session; events = []
    monkeypatch.setattr(sb.time, 'sleep', lambda _: (root / 'app.py').write_text('database = "SQLite"\n'))
    result = brain.watch(polls=2, interval=1, draft_docs=True, on_update=events.append)
    assert result['drafts'] == 2 and result['updates'] == 1
    assert len(list(workspace.glob('draft-*'))) == 2
    assert brain.verify(events[0]['draft_id'])['status'] == 'STALE'
    assert brain.verify(events[1]['draft_id'])['status'] == 'CURRENT'
    assert list(root.iterdir()) == [root / 'app.py']


def test_watch_defers_a_racing_scan_without_claiming_freshness(session, monkeypatch):
    _, _, brain = session; original = brain._scan; calls = 0; events = []
    def scan():
        nonlocal calls
        calls += 1
        if calls == 1: raise BrainError('PROJECT_CHANGING_RETRY')
        return original()
    monkeypatch.setattr(brain, '_scan', scan); monkeypatch.setattr(sb.time, 'sleep', lambda _: None)
    result = brain.watch(polls=2, interval=1, on_update=events.append)
    assert result['status'] == 'WATCH_COMPLETE' and result['deferred_polls'] == 1
    assert events[0]['status'] == 'OBSERVATION_DEFERRED'
    monkeypatch.setattr(brain, '_scan', lambda: (_ for _ in ()).throw(BrainError('PROJECT_CHANGING_RETRY')))
    assert brain.watch(polls=1, interval=1)['status'] == 'OBSERVATION_INCOMPLETE'


def test_cli_preview_draft_and_stale_verification(session, capsys):
    root, workspace, _ = session; common = ['--workspace', str(workspace)]
    (root / 'app.py').write_text('x = 1\n')
    assert brain_cli.main([*common, 'ask', 'Explain this project']) == 0
    assert json.loads(capsys.readouterr().out)['model_called'] is False
    assert brain_cli.main([*common, 'draft-doc']) == 0
    draft = json.loads(capsys.readouterr().out)
    (root / 'app.py').write_text('x = 2\n')
    assert brain_cli.main([*common, 'verify', draft['draft_id']]) == 2
    assert json.loads(capsys.readouterr().out)['status'] == 'STALE'


def test_cli_explicit_ask_requires_config_and_empty_context_skips_client(session, capsys):
    root, workspace, _ = session; common = ['--workspace', str(workspace)]
    assert brain_cli.main([*common, 'ask', 'What is known?', '--ask']) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'NO_EVIDENCE'
    (root / 'app.py').write_text('x = 1\n')
    assert brain_cli.main([*common, 'ask', 'What is known?', '--ask']) == 2
    assert json.loads(capsys.readouterr().out)['error'] == 'ASK_REQUIRES_EXPLICIT_MODEL_CONFIG'


def test_cli_interrupt_stops_foreground_watch(session, monkeypatch, capsys):
    def interrupt(_): raise KeyboardInterrupt()
    monkeypatch.setattr(sb.time, 'sleep', interrupt)
    assert brain_cli.main(['--workspace', str(session[1]), 'watch', '--polls', '2']) == 130
    assert json.loads(capsys.readouterr().out)['status'] == 'STOPPED'


def test_cli_init_creates_only_private_state(tmp_path, capsys):
    root = tmp_path / 'empty'; root.mkdir(); workspace = tmp_path / 'private'
    assert brain_cli.main(['--workspace', str(workspace), 'init', '--project-root', str(root),
                           '--name', 'NewProject', '--purpose', 'A local reading tracker']) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'INITIALIZED'
    assert not list(root.iterdir())


def test_removed_note_history_is_refused(session):
    _, workspace, brain = session
    note = brain.note('An explicit intended decision.'); brain.refresh()
    (workspace / note['note_id']).unlink()
    with pytest.raises(BrainError, match='NOTE_HISTORY_CHANGED'): brain.refresh()
    before = tree(workspace)
    with pytest.raises(BrainError, match='NOTE_HISTORY_CHANGED'): brain.note('A new note cannot hide lost history.')
    assert tree(workspace) == before


def test_multibyte_single_line_excerpt_reports_truncation(session):
    root, _, brain = session
    (root / 'README.md').write_text('Context ' + '\u03bb' * 3000)
    packet = brain.prepare('Explain context')
    excerpt = packet['evidence'][0]
    assert len(excerpt['text'].encode()) <= 2400
    assert excerpt['citation']['start_line'] == excerpt['citation']['end_line'] == 1
    assert excerpt['citation']['excerpt_truncated']


def test_all_context_byte_limits_are_visible_and_enforced(session, monkeypatch):
    root, _, brain = session
    for n in range(15): (root / f'file{n}.py').write_text('# long context\n' * 1000)
    packet = brain.prepare('Explain the project')
    assert len(encoded(packet)) <= sb.LIMITS['packet_bytes']
    assert len(packet['evidence']) == 12 and packet['omitted_candidates'] == 3
    monkeypatch.setitem(sb.LIMITS, 'artifact_bytes', 20)
    with pytest.raises(BrainError, match='BYTE_LIMIT'): brain.draft(packet)


def test_model_secret_shaped_output_is_withheld_without_saving(session):
    root, workspace, brain = session
    (root / 'README.md').write_text('# Project\n')
    class SecretModel(Model):
        def complete(self, *args):
            text, metrics = super().complete(*args); value = json.loads(text)
            value['suggestions'] = ['{"api_key":"' + 'A' * 24 + '"}']
            return json.dumps(value), metrics
    with pytest.raises(BrainError, match='SECRET_SHAPED_WITHHELD'):
        brain.advise(brain.prepare('Explain this project'), SecretModel())
    assert not list(workspace.glob('advice-*'))


def test_draft_markdown_is_independently_checked(session):
    _, _, brain = session
    draft = brain.draft(brain.prepare('Document this project'))
    Path(draft['draft_path']).write_text('External edit in private draft')
    with pytest.raises(BrainError, match='DRAFT_MARKDOWN_MISMATCH'): brain.verify(draft['draft_id'])


def test_explicit_cli_advice_uses_shared_budget_before_closed_http(session, monkeypatch, capsys):
    from freya.openai_provider import OpenAIClient
    from freya.planning_budget import PlanningBudget
    root, workspace, _ = session
    (root / 'app.py').write_text('database = "SQLite"\n')
    budget_path = workspace.parent / 'budget'
    budget = PlanningBudget(budget_path, root, create=True, max_cost_usd='1', max_requests=1)
    config = workspace.parent / 'model.json'
    config.write_text(json.dumps({'model': 'gpt-test', 'input_usd_per_million': 1,
                                 'output_usd_per_million': 2, 'max_cost_usd': .02}))
    observations = []
    class HTTP:
        def open(self, request, **kwargs):
            observations.append(PlanningBudget(budget_path, root).inspect()['reserved_requests'])
            payload = json.loads(request.data)
            if request.full_url.endswith('/input_tokens'): response = {'input_tokens': 100}
            else:
                packet = json.loads(payload['input'][0]['content'])
                result = {'findings': [{'text': 'The source contains a database setting.',
                    'evidence_ids': [packet['evidence'][0]['evidence_id']]}], 'unknowns': [], 'suggestions': []}
                response = {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant', 'status': 'completed',
                    'content': [{'type': 'output_text', 'text': json.dumps(result), 'annotations': []}]}],
                    'usage': {'input_tokens': 100, 'output_tokens': 50}}
            return io.BytesIO(json.dumps(response).encode())
    def client(settings, **kwargs):
        obj = OpenAIClient(settings, api_key='synthetic-explicit-credential', **kwargs)
        obj._http = HTTP(); return obj
    monkeypatch.setattr('freya.openai_provider.OpenAIClient', client)
    args = ['--workspace', str(workspace), 'ask', 'Explain the database setting', '--ask',
            '--config', str(config), '--budget-dir', str(budget_path)]
    assert brain_cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)['model_called']
    assert observations == [1, 1] and budget.inspect()['reserved_requests'] == 1
    assert brain_cli.main(args) == 2
    assert json.loads(capsys.readouterr().out)['error'] == 'MODEL_REQUEST_FAILED_DETAILS_WITHHELD'
    assert observations == [1, 1]


def test_running_session_cannot_silently_change_configuration(session):
    _, workspace, brain = session
    record = workspace / 'session.json'; config = json.loads(record.read_text())
    config['purpose'] = 'A different purpose'; record.write_bytes(encoded(config))
    before = tree(workspace)
    with pytest.raises(BrainError, match='CONFIGURATION_CHANGED'): brain.refresh()
    assert tree(workspace) == before


def test_deep_uninspectable_json_is_excluded(session):
    root, _, brain = session
    (root / 'deep.json').write_text('[' * 12000 + '0' + ']' * 12000)
    assert brain.refresh()['excluded'] == {'CONTENT_INSPECTION_LIMIT': 1}
