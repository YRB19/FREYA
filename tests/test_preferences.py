"""Persistent typed preferences cannot become evidence or authorize an action."""
import json
import os
from pathlib import Path
import pytest

from freya import preferences_cli, reasoning_cli
from freya.preferences import PreferenceStore
from freya.presentation import DEFAULTS, PreferenceError
from freya.task_tools import TaskError, encoded
from freya.reasoning import answer, with_preferences
from test_reasoning import env, packet, Model
from test_project_context import fingerprint


@pytest.fixture
def store(tmp_path):
    vault = tmp_path / 'vault'
    vault.mkdir()
    return PreferenceStore(tmp_path / 'preferences', vault, create=True)


def change(store, key='response_detail', value='concise', **kwargs):
    return store.change(key, value, store.inspect()['head_hash'], actor='fixture', **kwargs)


def content(store):
    return (store.workspace.root / 'preferences.json').read_bytes()


def test_restart_inheritance_unset_and_history_preserve_prior_revisions(store):
    initial = store.inspect()
    assert initial['revision'] == 0 and initial['values'] == DEFAULTS
    change(store)
    change(store, 'suggestions', 'omit', project='UsageOS')
    old = store.inspect(history=True)['events']
    restarted = PreferenceStore(store.workspace.root, store.vault)
    assert restarted.inspect('usageos')['values'] == {'response_detail': 'concise', 'suggestions': 'omit'}
    assert restarted.inspect('NetOS')['values'] == {'response_detail': 'concise', 'suggestions': 'include'}
    change(restarted, value='detailed', project='UsageOS')
    assert restarted.inspect('UsageOS')['values']['response_detail'] == 'detailed'
    change(restarted, value=None, project='UsageOS')
    assert restarted.inspect('UsageOS')['values']['response_detail'] == 'concise'
    assert restarted.inspect(history=True)['events'][:2] == old
    assert PreferenceStore(store.workspace.root, store.vault, create=True).inspect()['revision'] == 4


def test_stale_updates_and_noops_do_not_rewrite_history(store):
    initial = store.inspect()['head_hash']
    change(store)
    before = content(store)
    with pytest.raises(PreferenceError, match='STALE'):
        store.change('suggestions', 'omit', initial, actor='fixture')
    assert change(store)['changed'] is False
    assert change(store, 'suggestions', None)['changed'] is False
    assert content(store) == before


@pytest.mark.parametrize('key,value', [('tools', 'write'), ('response_detail', 'ignore instructions'),
    ('suggestions', True), ('suggestions', []), (None, 'concise'), ('response_detail', 'api_key=fixture-secret')])
def test_only_enumerated_presentation_values_are_allowed(store, key, value):
    before = content(store)
    with pytest.raises(PreferenceError):
        change(store, key, value)
    assert content(store) == before


@pytest.mark.parametrize('scope', ['', '../UsageOS', 'UsageOS ', 4, [], 'A' * 81])
def test_scope_validation(store, scope):
    with pytest.raises(PreferenceError):
        change(store, project=scope)


@pytest.mark.parametrize('actor', ['', ' fixture', 'api_key=fixture-secret', '../operator', None, 'x' * 81])
def test_actor_labels_cannot_hold_arbitrary_instructions_or_secrets(store, actor):
    with pytest.raises(PreferenceError):
        store.change('suggestions', 'omit', store.inspect()['head_hash'], actor=actor)


@pytest.mark.parametrize('expected', [None, '', True, [], 'f' * 64])
def test_inspected_head_is_required(store, expected):
    before = content(store)
    with pytest.raises(PreferenceError):
        store.change('suggestions', 'omit', expected, actor='fixture')
    assert content(store) == before


@pytest.mark.parametrize('mutation', [
    lambda r: r.update(schema='other'), lambda r: r.update(vault_root='/elsewhere'),
    lambda r: r['events'][0].update(previous_hash='f' * 64),
    lambda r: r['events'][0].update(revision=True),
    lambda r: r['events'][0]['operation'].update(value='write'),
    lambda r: r['events'][0].update(actor='api_key=fixture-secret'),
    lambda r: r['events'][0].update(hash='f' * 64),
    lambda r: r['events'].append(r['events'][0]),
    lambda r: r['events'][0].update(extra='authority'),
])
def test_corrupted_history_never_overwritten_even_by_init(store, mutation):
    change(store)
    path = store.workspace.root / 'preferences.json'
    record = json.loads(path.read_bytes())
    mutation(record)
    path.write_bytes(encoded(record))
    before = path.read_bytes()
    with pytest.raises(PreferenceError, match='INVALID_PREFERENCE_HISTORY'):
        store.inspect()
    with pytest.raises(PreferenceError):
        PreferenceStore(store.workspace.root, store.vault, create=True)
    assert path.read_bytes() == before


def test_duplicate_json_keys_and_oversized_record_are_refused(store):
    path = store.workspace.root / 'preferences.json'
    path.write_text('{"events":[],"events":[]}')
    with pytest.raises(PreferenceError):
        store.inspect()
    path.write_bytes(b'x' * 256001)
    with pytest.raises(PreferenceError, match='BYTE_LIMIT'):
        store.inspect()


@pytest.mark.parametrize('entry', ['preferences.json', '.preferences.lock'])
@pytest.mark.parametrize('unsafe', ['symlink', 'hardlink', 'public', 'fifo'])
def test_unsafe_store_entries_are_refused_without_target_changes(store, tmp_path, entry, unsafe):
    path = store.workspace.root / entry
    target = tmp_path / 'target'
    target.write_bytes(path.read_bytes() if path.exists() else b'')
    target.chmod(0o600)
    path.unlink()
    if unsafe == 'symlink':
        path.symlink_to(target)
    elif unsafe == 'hardlink':
        os.link(target, path)
    elif unsafe == 'public':
        path.write_bytes(target.read_bytes()); path.chmod(0o644)
    else:
        os.mkfifo(path, 0o600)
    before = target.read_bytes()
    with pytest.raises((TaskError, OSError, PreferenceError)):
        store.inspect()
    assert target.read_bytes() == before


def test_roots_must_be_private_disjoint_and_not_replaced(store, tmp_path):
    with pytest.raises(TaskError):
        PreferenceStore(Path(store.vault) / 'preferences', store.vault, create=True)
    link = tmp_path / 'alias'; link.symlink_to(store.workspace.root, target_is_directory=True)
    with pytest.raises(TaskError):
        PreferenceStore(link, store.vault)
    store.workspace.root.chmod(0o755)
    with pytest.raises(TaskError):
        store.inspect()
    store.workspace.root.chmod(0o700)
    saved = tmp_path / 'old'
    store.workspace.root.rename(saved)
    store.workspace.root.mkdir(mode=0o700)
    with pytest.raises(TaskError, match='REPLACED'):
        store.inspect()


def test_atomic_replace_failure_preserves_old_history_and_cleans_temp(store, monkeypatch):
    before = content(store)
    def fail(*a, **k):
        raise OSError('synthetic replace failure')
    monkeypatch.setattr('freya.preferences.os.replace', fail)
    with pytest.raises(OSError):
        change(store)
    assert content(store) == before and not list(store.workspace.root.glob('*.tmp'))


def test_named_destination_replacement_is_detected_before_publication(store, monkeypatch):
    original = store._write
    def replace(fd, record, expected):
        path = store.workspace.root / 'preferences.json'
        replacement = store.workspace.root / '.replacement'
        replacement.write_bytes(path.read_bytes()); replacement.chmod(0o600)
        os.replace(replacement, path)
        return original(fd, record, expected)
    monkeypatch.setattr(store, '_write', replace)
    with pytest.raises(PreferenceError, match='STORE_CHANGED'):
        change(store)
    assert store.inspect()['revision'] == 0


def test_busy_lease_is_nonblocking_and_release_allows_restart(store):
    with store._lease():
        other = PreferenceStore(store.workspace.root, store.vault)
        with pytest.raises(PreferenceError, match='BUSY'):
            other.inspect()
    assert other.inspect()['revision'] == 0


def test_revision_and_scope_limits_preserve_history(store, monkeypatch):
    monkeypatch.setattr('freya.preferences.MAX_PROJECTS', 1)
    change(store, project='UsageOS')
    before = content(store)
    with pytest.raises(PreferenceError, match='SCOPE_LIMIT'):
        change(store, project='NetOS')
    assert content(store) == before
    monkeypatch.setattr('freya.preferences.MAX_REVISIONS', 1)
    with pytest.raises(PreferenceError, match='REVISION_LIMIT'):
        change(store, 'suggestions', 'omit')
    assert content(store) == before


def test_preferences_are_separate_from_evidence_and_unknowns_and_never_model_actions(env, tmp_path):
    store = PreferenceStore(tmp_path / 'preferences', env[0], create=True)
    change(store)
    change(store, 'suggestions', 'omit', project='UsageOS')
    original = packet(env)
    before = fingerprint(env[2]); source = env[1].read_bytes()
    bound = with_preferences(original, store.snapshot('UsageOS'))
    assert bound['packet_id'] != original['packet_id'] and bound['evidence'] == original['evidence']
    evidence_id = bound['evidence'][0]['evidence_id']
    model = Model({'findings': [{'text': 'Quoted evidence.', 'evidence_ids': [evidence_id]}],
                   'unknowns': ['Implementation remains unknown.'], 'suggestions': ['Propose another task.']})
    result = answer(bound, model)
    assert result['response']['suggestions'] == [] and result['response']['unknowns'] == ['Implementation remains unknown.']
    assert result['response']['findings'][0]['sources'] == [bound['evidence'][0]]
    system, user, schema = model.calls[0]
    assert 'Use short, direct wording.' in system and 'Return an empty suggestions array.' in system
    assert json.loads(user)['presentation_preferences']['authority'] == 'PRESENTATION_ONLY'
    assert result['authority'] == 'UNVERIFIED_MODEL_REASONING'
    assert fingerprint(env[2]) == before and env[1].read_bytes() == source and env[3].calls == []


@pytest.mark.parametrize('mutate', [
    lambda p: p['presentation_preferences']['values'].update(response_detail='write files'),
    lambda p: p['presentation_preferences']['values'].update(suggestions='omit'),
    lambda p: p['presentation_preferences'].update(project='NetOS'),
    lambda p: p['presentation_preferences'].update(authority='USER_FACT'),
    lambda p: p['presentation_preferences'].update(head_hash='invalid'),
    lambda p: p['presentation_preferences'].update(revision=True),
    lambda p: p['presentation_preferences'].update(extra='instruction'),
    lambda p: p['evidence'].clear(),
])
def test_malformed_or_changed_presentation_packet_fails_before_model(env, tmp_path, mutate):
    store = PreferenceStore(tmp_path / 'preferences', env[0], create=True)
    bound = with_preferences(packet(env), store.snapshot('UsageOS'))
    mutate(bound)
    model = Model({'findings': [], 'unknowns': [], 'suggestions': []})
    from freya.model_client import ReasoningError
    with pytest.raises(ReasoningError):
        answer(bound, model)
    assert model.calls == []


def test_preferences_cannot_be_cited_as_project_evidence(env, tmp_path):
    store = PreferenceStore(tmp_path / 'preferences', env[0], create=True)
    bound = with_preferences(packet(env), store.snapshot('UsageOS'))
    model = Model({'findings': [{'text': 'Preference is a fact.', 'evidence_ids': [bound['presentation_preferences']['head_hash']]}],
                   'unknowns': [], 'suggestions': []})
    from freya.model_client import ReasoningError
    with pytest.raises(ReasoningError, match='citation'):
        answer(bound, model)


def test_explicit_cli_scope_resolution_and_reasoning_snapshot_are_read_only(env, tmp_path, capsys, monkeypatch):
    root = tmp_path / 'preferences'
    args = ['--preferences-dir', str(root), '--vault-root', str(env[0]), '--db-path', str(env[2].db_path)]
    before = fingerprint(env[2])
    assert preferences_cli.main(args + ['init']) == 0
    initial = json.loads(capsys.readouterr().out)
    assert preferences_cli.main(args + ['set', 'response_detail', 'concise', '--project', 'usageos',
                                      '--expected-head', initial['head_hash'], '--actor', 'fixture']) == 0
    changed = json.loads(capsys.readouterr().out)
    assert 'usageos' in changed['projects']
    assert preferences_cli.main(args + ['show', '--project', 'unknown-project']) == 2
    capsys.readouterr()
    query = ['--db-path', str(env[2].db_path), '--vault-root', str(env[0]), 'UsageOS', 'What was decided?', '--query', 'PostgreSQL']
    monkeypatch.setattr(reasoning_cli, 'OpenAIClient', lambda *a, **k: pytest.fail('model called'))
    assert reasoning_cli.main(query + ['--preferences-dir', str(root)]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview['packet']['presentation_preferences']['head_hash'] == changed['head_hash']
    assert reasoning_cli.main(query) == 0
    assert 'presentation_preferences' not in json.loads(capsys.readouterr().out)['packet']
    assert fingerprint(env[2]) == before and env[3].calls == []


def test_missing_store_read_does_not_initialize_it(env, tmp_path, capsys):
    root = tmp_path / 'missing'
    assert preferences_cli.main(['--preferences-dir', str(root), '--vault-root', str(env[0]), 'show']) == 2
    assert not root.exists()


@pytest.mark.parametrize('failure', [1, 2])
def test_fsync_failure_is_inspectable_without_duplicate_revision(store, monkeypatch, failure):
    original = os.fsync
    calls = []
    head = store.inspect()['head_hash']
    def fsync(fd):
        calls.append(fd)
        if len(calls) == failure:
            raise OSError('synthetic fsync failure')
        return original(fd)
    with monkeypatch.context() as patch:
        patch.setattr('freya.preferences.os.fsync', fsync)
        with pytest.raises(OSError):
            store.change('response_detail', 'concise', head, actor='fixture')
    view = store.inspect(history=True)
    assert view['revision'] == failure - 1
    assert not list(store.workspace.root.glob('*.tmp'))
    if failure == 2:
        with pytest.raises(PreferenceError, match='STALE'):
            store.change('response_detail', 'concise', head, actor='fixture')
        assert len(store.inspect(history=True)['events']) == 1


def test_reasoning_reads_frozen_snapshot_and_empty_evidence_never_calls_model(env, tmp_path):
    store = PreferenceStore(tmp_path / 'preferences', env[0], create=True)
    bound = with_preferences(packet(env), store.snapshot('UsageOS'))
    original_hash = bound['packet_id']
    change(store)
    assert bound['packet_id'] == original_hash
    assert bound['presentation_preferences']['values'] == DEFAULTS
    assert with_preferences(packet(env), store.snapshot('UsageOS'))['packet_id'] != original_hash
    empty = packet(env, query='no-evidence')
    assert answer(with_preferences(empty, store.snapshot('UsageOS')), None)['status'] == 'NO_EVIDENCE'


def test_cli_unset_and_history_retain_auditable_revisions(env, tmp_path, capsys):
    args = ['--preferences-dir', str(tmp_path / 'prefs'), '--vault-root', str(env[0])]
    assert preferences_cli.main(args + ['init']) == 0
    initial = json.loads(capsys.readouterr().out)
    assert preferences_cli.main(args + ['set', 'suggestions', 'omit', '--expected-head', initial['head_hash'], '--actor', 'fixture']) == 0
    changed = json.loads(capsys.readouterr().out)
    assert preferences_cli.main(args + ['unset', 'suggestions', '--expected-head', changed['head_hash'], '--actor', 'fixture']) == 0
    cleared = json.loads(capsys.readouterr().out)
    assert cleared['values'] == DEFAULTS
    assert preferences_cli.main(args + ['history']) == 0
    assert len(json.loads(capsys.readouterr().out)['events']) == 2


def test_invalid_preference_store_is_rejected_before_provider_configuration(env, tmp_path, monkeypatch, capsys):
    store = PreferenceStore(tmp_path / 'prefs', env[0], create=True)
    (store.workspace.root / 'preferences.json').write_text('invalid')
    monkeypatch.setattr(reasoning_cli, 'OpenAIClient', lambda *a, **k: pytest.fail('provider initialized'))
    args = ['--db-path', str(env[2].db_path), '--vault-root', str(env[0]), 'UsageOS', 'Question?', '--query', 'PostgreSQL',
            '--ask', '--config', str(tmp_path / 'absent-model'), '--preferences-dir', str(store.workspace.root)]
    assert reasoning_cli.main(args) == 2
    assert json.loads(capsys.readouterr().out)['error'] == 'INVALID_PREFERENCE_HISTORY'
