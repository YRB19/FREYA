"""Installed cross-process preferences and synthetic OpenAI reasoning; no live state."""
import argparse
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

from freya import pipeline, reasoning_cli
from freya.openai_provider import OpenAIClient, OpenAIConfig
from freya.projects import ProjectService
from freya.state_store import FreyaStateStore, hash_file


def validate(base):
    root = base / 'vault'
    repository = root / 'Projects/Lumen'
    repository.mkdir(parents=True)
    source = repository / 'design.freya-chat.json'
    source.write_text(json.dumps({'schema': 'freya.conversation.v1', 'id': 'lumen-design', 'title': 'Database',
        'messages': [{'id': 'user1', 'role': 'user', 'speaker': 'Fixture', 'intent': 'decision',
            'timestamp': '2026-12-03T10:00:00+05:30', 'blocks': [{'type': 'text', 'text': 'Use PostgreSQL for Lumen.'}]}]}))
    db = base / 'state.sqlite3'
    store = FreyaStateStore(db)
    projects = ProjectService(store, root)
    request = projects.prepare({'name': 'Lumen', 'canonical_path': 'Notion/Lumen/Lumen.md', 'aliases': [],
        'sources': [{'kind': 'repository', 'path': 'Projects/Lumen', 'scope': 'tree'}]})
    projects.decide(request['request_id'], 'ACCEPT', reviewer='fixture', reason='Isolated preference trial')
    pipeline.CANONICAL_READER = lambda path: '# Lumen\n## Decisions\nPrior.\n'
    relative = str(source.relative_to(root))
    store.touch_seen(relative, hash_file(source))
    pipeline.handle_file(source, relative, 'changed', store)
    store._conn.close()
    def fingerprint():
        return [hashlib.sha256(p.read_bytes()).hexdigest() for p in (source, db)]
    before = fingerprint()
    preferences = base / 'preferences'
    common = ['--db-path', str(db), '--vault-root', str(root)]
    command = [sys.executable, '-I', '-m', 'freya.preferences_cli', '--preferences-dir', str(preferences), *common]
    def invoke(*args, code=0):
        result = subprocess.run(command + list(args), capture_output=True, timeout=15, cwd='/')
        assert result.returncode == code, result.stdout.decode(errors='replace')
        return json.loads(result.stdout)
    initial = invoke('init')
    global_view = invoke('set', 'response_detail', 'concise', '--expected-head', initial['head_hash'], '--actor', 'fixture')
    project_view = invoke('set', 'suggestions', 'omit', '--project', 'lumen', '--expected-head', global_view['head_hash'], '--actor', 'fixture')
    assert invoke('show', '--project', 'Lumen')['values'] == {'response_detail': 'concise', 'suggestions': 'omit'}
    assert invoke('set', 'suggestions', 'omit', '--expected-head', initial['head_hash'], '--actor', 'fixture', code=2)['error'] == 'STALE_PREFERENCE_HEAD'
    history = invoke('history')['events']
    assert len(history) == 2 and history[0]['hash'] == history[1]['previous_hash']
    query = [*common, 'Lumen', 'What database was recorded?', '--query', 'PostgreSQL', '--preferences-dir', str(preferences)]
    preview_process = subprocess.run([sys.executable, '-I', '-m', 'freya.reasoning_cli', *query],
                                     capture_output=True, timeout=15, cwd='/', check=True)
    preview = json.loads(preview_process.stdout)['packet']
    assert preview['presentation_preferences']['head_hash'] == project_view['head_hash']
    assert preview['evidence']
    evidence_id = preview['evidence'][0]['evidence_id']
    requests = []
    class HTTP:
        def open(self, request, **kwargs):
            requests.append(json.loads(request.data))
            if request.full_url.endswith('/input_tokens'):
                value = {'input_tokens': 100}
            else:
                response = {'findings': [{'text': 'Recorded database choice.', 'evidence_ids': [evidence_id]}],
                            'unknowns': ['Implementation remains unverified.'], 'suggestions': ['Inspect configuration.']}
                value = {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant', 'status': 'completed',
                    'content': [{'type': 'output_text', 'text': json.dumps(response), 'annotations': []}]}],
                    'usage': {'input_tokens': 100, 'output_tokens': 50}}
            return io.BytesIO(json.dumps(value).encode())
    config = OpenAIConfig(model='gpt-test', input_usd_per_million=1, output_usd_per_million=5, max_cost_usd=.1)
    config_path = base / 'model.json'
    config_path.write_text(json.dumps(config.__dict__))
    def factory(settings):
        client = OpenAIClient(settings, api_key='synthetic-credential')
        client._http = HTTP()
        return client
    captured = io.StringIO()
    with patch.object(reasoning_cli, 'OpenAIClient', factory), redirect_stdout(captured):
        assert reasoning_cli.main([*query, '--ask', '--config', str(config_path)]) == 0
    result = json.loads(captured.getvalue())
    assert result['response']['suggestions'] == [] and result['response']['unknowns'] == ['Implementation remains unverified.']
    assert result['response']['findings'][0]['sources'][0]['evidence_id'] == evidence_id
    assert len(requests) == 2 and 'Use short, direct wording.' in requests[-1]['instructions']
    assert result['authority'] == 'UNVERIFIED_MODEL_REASONING'
    assert invoke('history')['events'] == history and before == fingerprint() and not (root / 'Notion').exists()
    return {'schema': 'freya.installed-preferences-validation.v1', 'status': 'PASS', 'cross_process_revisions': 2,
            'global_and_project_inheritance': True, 'stale_update_refused': True, 'suggestions_locally_omitted': True,
            'synthetic_http_requests': 2, 'external_requests': 0, 'credentials_used': False,
            'preference_history_unchanged_during_reasoning': True, 'source_and_database_unchanged': True,
            'canonical_operations': 0, 'production_operations': 0}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='freya-installed-preferences-') as temp:
        report = validate(Path(temp))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
