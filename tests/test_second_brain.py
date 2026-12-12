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


@pytest.mark.parametrize('command', ['ask', 'draft-doc'])
@pytest.mark.parametrize('body,kind', [
    ('private-model-body', 'INVALID_JSON'),
    (json.dumps({'findings': [], 'unknowns': ['private-model-body']}), 'INVALID_SCHEMA'),
    (json.dumps({'findings': [{'text': 'private-model-body', 'evidence_ids': ['unknown-id']}],
                 'unknowns': [], 'suggestions': []}), 'INVALID_CITATION'),
])
def test_cli_distinguishes_completed_invalid_response_without_publishing(session, monkeypatch, capsys, command, body, kind):
    root, workspace, _ = session
    (root / 'README.md').write_text('# Project\n')
    protected = tree(root)

    class Completed:
        calls = 0

        def complete(self, *args):
            self.calls += 1
            if command == 'draft-doc' and kind == 'INVALID_CITATION':
                return json.dumps({'sections': [{'title': 'Overview', 'paragraphs': [{
                    'text': 'private-model-body', 'evidence_ids': ['unknown-id'],
                    'support': [{'evidence_id': 'unknown-id', 'quote': 'private-model-body'}]}]}],
                    'unknowns': [], 'suggestions': []}), {'input_tokens': 100, 'output_tokens': 20}
            return body, {'input_tokens': 100, 'output_tokens': 20}

    model = Completed()
    monkeypatch.setattr(brain_cli, '_client', lambda *a: model)
    args = ['--workspace', str(workspace), command]
    if command == 'ask': args += ['Explain the project']
    assert brain_cli.main(args + ['--ask']) == 2
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result['error'] == 'MODEL_RESPONSE_VALIDATION_FAILED'
    assert result['failure_kind'] == kind and result['model_called'] is True
    assert 'private-model-body' not in output and model.calls == 1
    assert not list(workspace.glob('advice-*')) and not list(workspace.glob('draft-*'))
    assert not list(workspace.glob('review-*.md')) and tree(root) == protected


def test_cli_provider_failure_remains_distinct_from_response_validation(session, monkeypatch, capsys):
    root, workspace, _ = session
    (root / 'README.md').write_text('# Project\n')

    class Unavailable:
        calls = 0

        def complete(self, *args):
            self.calls += 1
            raise ReasoningError('private-provider-body')

    model = Unavailable()
    monkeypatch.setattr(brain_cli, '_client', lambda *a: model)
    assert brain_cli.main(['--workspace', str(workspace), 'ask', 'Explain', '--ask']) == 2
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result['error'] == 'MODEL_REQUEST_FAILED_DETAILS_WITHHELD'
    assert 'failure_kind' not in result and 'model_called' not in result
    assert 'private-provider-body' not in output and model.calls == 1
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


@pytest.mark.parametrize('paths', [[], ['.'], ['../outside'], ['/absolute'], ['a/../b'],
    ['./a'], ['a/'], ['a//b'], ['.env'], ['node_modules'], ['credentials.json'], ['credentials/config.py'],
    ['a*'], ['a?'], ['a[0]'], ['a\\b'], ['a\n'], [1], [True], ['a', 'a'],
    ['a', 'a-b', 'a/b'], [f'p{n}' for n in range(33)]])
def test_invalid_scope_refused_before_private_workspace_creation(tmp_path, paths):
    root = tmp_path / 'project'; root.mkdir(); workspace = tmp_path / 'private'
    with pytest.raises(BrainError, match='SCOPE'):
        SecondBrain.initialize(workspace, root, 'Project', includes=paths)
    assert not workspace.exists() and not list(root.iterdir())


def test_scoped_project_keeps_original_root_and_never_reads_omitted_text(tmp_path, monkeypatch):
    root = tmp_path / 'project'; root.mkdir(); (root / 'src').mkdir(); (root / 'docs').mkdir()
    (root / 'src' / 'app.py').write_text('def authenticate(user):\n    return bool(user)\n')
    (root / 'docs' / 'setup.md').write_text('Python setup instructions\n')
    (root / 'outside.py').write_text('raise RuntimeError("Never read outside scope")\n')
    (root / 'large').mkdir()
    for n in range(205): (root / 'large' / f'file{n}.py').write_text('x' * 3000)
    original = os.open
    def confined(name, *args, **kwargs):
        assert str(name) not in {'outside.py', 'large'}
        return original(name, *args, **kwargs)
    monkeypatch.setattr(os, 'open', confined)
    workspace = tmp_path / 'private'
    brain = SecondBrain.initialize(workspace, root, 'Project', includes=['src', 'docs/setup.md'])
    assert brain.root == root and brain.includes == ['docs/setup.md', 'src']
    status = brain.status()
    assert status['files'] == 2 and status['coverage'] == 'SCOPED_SUPPORTED_TEXT'
    assert status['scope'] == {'includes': ['docs/setup.md', 'src'], 'missing_paths': [], 'omitted_boundary_entries': 2}
    packet = brain.prepare('Explain authenticate and setup')
    assert packet['coverage'] == status['coverage'] and packet['scope'] == status['scope']
    assert {e['citation']['source_file'] for e in packet['evidence']} == {'docs/setup.md', 'src/app.py'}
    draft = brain.draft(packet); assert 'Other project paths are outside' in draft['content']
    before = tree(workspace)
    (root / 'outside.py').write_text('Unobserved edit\n')
    assert SecondBrain(workspace).refresh()['status'] == 'UNCHANGED'
    assert brain.verify(draft['draft_id'])['status'] == 'CURRENT' and tree(workspace) == before
    (root / 'src' / 'app.py').write_text('def authenticate(user):\n    return False\n')
    assert brain.verify(draft['draft_id'])['status'] == 'STALE'
    assert brain.refresh()['changed'] == ['src/app.py']
    (root / 'docs' / 'setup.md').unlink()
    removed = brain.refresh()
    assert removed['removed'] == ['docs/setup.md'] and removed['scope']['missing_paths'] == ['docs/setup.md']
    assert SecondBrain(workspace).status()['scope'] == removed['scope']


def test_scope_confines_selected_symlinks_hardlinks_fifo_and_blocked_ancestor(tmp_path):
    root = tmp_path / 'project'; root.mkdir(); outside = tmp_path / 'outside'; outside.mkdir()
    (outside / 'private.py').write_text('Do not read')
    (root / 'alias').symlink_to(outside, target_is_directory=True)
    os.link(outside / 'private.py', root / 'hard.py'); os.mkfifo(root / 'pipe.py')
    (root / 'blocked').write_text('Ancestor is a file, not selected source text')
    brain = SecondBrain.initialize(tmp_path / 'private', root, 'Project', includes=['alias/private.py', 'hard.py', 'pipe.py', 'blocked/child.py'])
    status = brain.status()
    assert status['files'] == 0 and status['excluded']['UNSAFE_ENTRY'] == 3
    assert status['scope']['missing_paths'] == ['alias/private.py', 'blocked/child.py']
    assert not brain.prepare('Explain private child')['evidence']


def test_scoped_limits_fail_closed_and_selection_configuration_cannot_change(tmp_path, monkeypatch):
    root = tmp_path / 'project'; root.mkdir(); (root / 'src').mkdir()
    brain = SecondBrain.initialize(tmp_path / 'private', root, 'Project', includes=['src'])
    (root / 'src' / 'a.py').write_text('a=1'); (root / 'src' / 'b.py').write_text('b=2')
    before = tree(brain.space.root); monkeypatch.setitem(sb.LIMITS, 'files', 1)
    with pytest.raises(BrainError, match='TEXT_BUDGET'): brain.refresh()
    assert tree(brain.space.root) == before
    monkeypatch.setitem(sb.LIMITS, 'files', 200)
    config = brain.space.root / 'session.json'; value = json.loads(config.read_text()); value['includes'] = ['other']
    config.write_bytes(encoded(value))
    with pytest.raises(BrainError, match='CONFIGURATION_CHANGED'): brain.refresh()


def test_scoped_configuration_byte_limit_and_legacy_records_are_preserved(tmp_path):
    root = tmp_path / 'project'; root.mkdir()
    paths = [f'{n:02}' + 'a' * 235 for n in range(32)]
    with pytest.raises(BrainError, match='CONFIG_BYTE_LIMIT'):
        SecondBrain.initialize(tmp_path / 'too-big', root, 'Project', 'Purpose ' * 200, includes=paths)
    assert not (tmp_path / 'too-big').exists()
    brain = SecondBrain.initialize(tmp_path / 'legacy', root, 'Project')
    assert brain.config['schema'] == 'freya.second-brain.session.v1'
    before = tree(brain.space.root)
    assert SecondBrain(brain.space.root).status()['coverage'] == 'BOUNDED_SUPPORTED_TEXT'
    assert SecondBrain(brain.space.root).refresh()['status'] == 'UNCHANGED'
    assert tree(brain.space.root) == before


def test_cli_persists_scope_and_reports_missing_selection(tmp_path, capsys):
    root = tmp_path / 'project'; root.mkdir(); (root / 'README.md').write_text('# Project\n')
    workspace = tmp_path / 'private'
    assert brain_cli.main(['--workspace', str(workspace), 'init', '--project-root', str(root), '--name', 'Project',
                           '--include', 'README.md', '--include', 'src']) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['files'] == 1 and result['scope']['missing_paths'] == ['src']
    assert SecondBrain(workspace).root == root
    (root / 'src').mkdir(); (root / 'src' / 'app.py').write_text('x=1\n')
    refreshed = SecondBrain(workspace).refresh()
    assert refreshed['added'] == ['src/app.py'] and refreshed['scope']['missing_paths'] == []


def test_ranked_windows_reach_later_handlers_and_multiple_regions(session):
    root, _, brain = session
    lines = ['"""GET routing; read-model boundary; introductory header."""\n'] + ['# filler\n'] * 89
    lines += ['def route(path):\n', '    return path\n'] + ['# filler\n'] * 88
    lines += ['class Handler:\n', '    def do_GET(self):\n', '        return route(self.path)\n']
    source = root / 'server.py'; source.write_text(''.join(lines))
    packet = brain.prepare('Which GET routing and read-model boundaries are visible in console source, and which behavior would require independent runtime verification?')
    excerpts = [e for e in packet['evidence'] if e['kind'] == 'source_excerpt']
    assert any('def route(' in e['text'] for e in excerpts)
    assert any('def do_GET(' in e['text'] for e in excerpts)
    assert len(excerpts) <= 3 and packet == brain.prepare(packet['question'])
    for index, e in enumerate(excerpts):
        c = e['citation']; assert c['source_hash'] == sha256(source.read_bytes())
        assert ''.join(lines[c['start_line']-1:c['end_line']]) == e['text']
        assert len(e['text'].encode()) <= 2400
        for other in excerpts[index+1:]:
            d = other['citation']; assert c['start_line'] > d['end_line'] or d['start_line'] > c['end_line']
    assert packet['source_selection']['windows_selected'] == len(excerpts)


def test_excerpt_anchor_survives_large_preceding_line(session):
    root, _, brain = session
    (root / 'auth.py').write_text('# ' + 'x' * 3000 + '\ndef authenticate(user):\n    return bool(user)\n')
    e = brain.prepare('How does authenticate work?')['evidence'][0]
    assert 'def authenticate' in e['text'] and e['citation']['start_line'] == 2


def test_ranked_windows_expose_file_and_window_omissions_within_packet_budget(session):
    root, _, brain = session
    for n in range(20):
        (root / f'api{n}.py').write_text('def authenticate_a():\n    pass\n' + '# filler\n' * 50 + 'def authenticate_b():\n    pass\n')
    packet = brain.prepare('Explain authenticate boundaries')
    selected = packet['source_selection']
    assert len(packet['evidence']) == 12 and len(encoded(packet)) <= sb.LIMITS['packet_bytes']
    assert selected['files_omitted'] > 0 and selected['windows_omitted'] > 0
    assert selected['windows_total'] == selected['windows_selected'] + selected['windows_omitted']
    assert selected['files_total'] == selected['files_selected'] + selected['files_omitted']


@pytest.mark.parametrize('field,value', [('includes', ['other']), ('omitted_boundary_entries', True),
    ('omitted_boundary_entries', 4001), ('missing_paths', ['../escape']), ('missing_paths', ['README.md', 'README.md'])])
def test_forged_snapshot_scope_metadata_cannot_be_adopted(tmp_path, field, value):
    root = tmp_path / 'project'; root.mkdir(); (root / 'README.md').write_text('# Project\n')
    brain = SecondBrain.initialize(tmp_path / 'private', root, 'Project', includes=['README.md'])
    with brain._locked() as fd:
        _, snapshot = brain._latest(fd); snapshot['scope'][field] = value
        name = brain._save(fd, 'snapshot', snapshot)
    (brain.space.root / 'latest.json').write_bytes(encoded({'snapshot_id': name}))
    before = tree(brain.space.root)
    with pytest.raises(BrainError, match='SNAPSHOT_SCOPE'): brain.refresh()
    assert tree(brain.space.root) == before


def test_scoped_snapshot_cannot_smuggle_unselected_source(tmp_path):
    root = tmp_path / 'project'; root.mkdir(); (root / 'README.md').write_text('# Project\n')
    brain = SecondBrain.initialize(tmp_path / 'private', root, 'Project', includes=['README.md'])
    with brain._locked() as fd:
        _, snapshot = brain._latest(fd); snapshot['files']['outside.py'] = snapshot['files']['README.md']
        name = brain._save(fd, 'snapshot', snapshot)
    (brain.space.root / 'latest.json').write_bytes(encoded({'snapshot_id': name}))
    with pytest.raises(BrainError, match='OUT_OF_SCOPE_SNAPSHOT'): brain.refresh()


def test_scoped_advice_only_attests_selected_source_freshness(tmp_path):
    root = tmp_path / 'project'; root.mkdir(); selected = root / 'app.py'; omitted = root / 'outside.py'
    selected.write_text('def authenticate(user):\n    return bool(user)\n'); omitted.write_text('x=1\n')
    brain = SecondBrain.initialize(tmp_path / 'private', root, 'Project', includes=['app.py'])
    result = brain.advise(brain.prepare('Explain authenticate'), Model(during=lambda: omitted.write_text('x=2\n')))
    assert result['packet']['coverage'] == 'SCOPED_SUPPORTED_TEXT'
    assert result['packet']['scope']['includes'] == ['app.py']
    result = brain.advise(brain.prepare('Explain authenticate'), Model(during=lambda: selected.write_text('x=3\n')))
    assert result['status'] == 'STALE_DURING_ADVICE'


def test_scoped_entry_and_depth_limits_remain_enforced(tmp_path, monkeypatch):
    root = tmp_path / 'project'; root.mkdir(); (root / 'src').mkdir()
    brain = SecondBrain.initialize(tmp_path / 'private', root, 'Project', includes=['src'])
    (root / 'src' / 'nested').mkdir(); before = tree(brain.space.root)
    monkeypatch.setitem(sb.LIMITS, 'depth', 0)
    with pytest.raises(BrainError, match='DEPTH_LIMIT'): brain.refresh()
    monkeypatch.setitem(sb.LIMITS, 'depth', 12); monkeypatch.setitem(sb.LIMITS, 'entries', 1)
    with pytest.raises(BrainError, match='ENTRY_LIMIT'): brain.refresh()
    assert tree(brain.space.root) == before


def test_explicit_filename_match_survives_packet_omission(session):
    root, _, brain = session
    for n in range(15): (root / f'a{n}.py').write_text('# Generic header\n')
    (root / 'zebra_auth.py').write_text('# Request handling helpers\n')
    packet = brain.prepare('Explain zebra_auth.py')
    assert packet['evidence'][0]['citation']['source_file'] == 'zebra_auth.py'
    assert packet['source_selection']['files_omitted'] > 0


def test_window_ranking_is_reproducible_across_process_hash_seeds():
    import subprocess
    import sys
    script = '''import json
from freya.brain_context import source_windows, query_terms
files={f"part{n}.py":{"text":"# routing alpha beta gamma delta epsilon zeta\\n" + "# filler\\n"*60 + f"def route_{n}(alpha, beta, gamma):\\n    return alpha\\n" + ("# delta epsilon\\n" if n%2 else "")} for n in range(8)}
print(json.dumps(source_windows(files,query_terms("routing alpha beta gamma delta epsilon zeta")),sort_keys=True))
'''
    results=[subprocess.check_output([sys.executable,'-B','-c',script],env={**os.environ,'PYTHONHASHSEED':str(seed)}) for seed in [1,5,14]]
    assert results[0] == results[1] == results[2]
