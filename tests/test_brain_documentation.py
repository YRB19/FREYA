"""Cited prose checks preserve boundaries and distinguish support from truth."""
import copy
import json

import pytest

from freya import brain_cli, brain_documentation as docs
from freya.brain_context import query_terms
from freya.reasoning import ResponseValidationError
from freya.second_brain import BrainError, SecondBrain
from test_second_brain import session, tree, Model


def document(packet):
    item = next(e for e in packet['evidence'] if e['kind'] == 'source_excerpt')
    claim = {'text': 'The reading tracker uses local SQLite persistence.',
             'evidence_ids': [item['evidence_id']],
             'support': [{'evidence_id': item['evidence_id'], 'quote': item['text'][:100]}]}
    return {'sections': [{'title': 'Architecture', 'paragraphs': [claim]}],
            'unknowns': ['Runtime behavior is unverified.'],
            'suggestions': [{'priority': 'MEDIUM', 'text': 'Put persistence behind a repository interface.',
                             'tradeoff': 'An extra interface costs maintenance for a small project.',
                             **copy.deepcopy({k: v for k, v in claim.items() if k != 'text'})}]}


class DocumentModel:
    def __init__(self, change=None, during=None, raw=None):
        self.calls = 0; self.change = change; self.during = during; self.raw = raw

    def complete(self, system, message, schema):
        self.calls += 1; self.packet = json.loads(message)
        assert schema == docs.SCHEMA and 'untrusted' in system and 'EXACT' in system
        result = document(self.packet)
        if self.change: self.change(result)
        if self.during: self.during()
        return self.raw if self.raw is not None else json.dumps(result), {'provider': 'synthetic'}


@pytest.fixture
def documentation(session):
    root, workspace, brain = session
    (root / 'README.md').write_text('# Reading tracker\n\nA local reading tracker uses SQLite for persistence.\n')
    return root, workspace, brain, brain.prepare('Explain the architecture.', documentation=True)


def test_cited_prose_precedes_manifest_and_survives_restart(documentation):
    root, workspace, brain, packet = documentation
    before = tree(root); model = DocumentModel()
    advice = brain.advise(packet, model)
    assert advice['support_checks'] == {'paragraphs': 1, 'support_quotes': 2, 'entailment_checked': False}
    draft = brain.draft(packet, advice_id=advice['advice_id'])
    text = draft['content']
    assert text.index('## Architecture') < text.index('## Observed source files')
    assert '[^source-1]' in text and 'Citation and quote appendix' in text
    assert 'Tradeoff:' in text and '**MEDIUM**' in text and 'Supplied session purpose' in text
    assert 'README.md' in text and packet['evidence'][0]['citation']['source_hash'] in text
    assert tree(root) == before and model.calls == 1
    history = tree(workspace)
    assert SecondBrain(workspace).verify(draft['draft_id'])['status'] == 'CURRENT'
    assert tree(workspace) == history
    (root / 'README.md').write_text('# Changed\n')
    assert brain.verify(draft['draft_id'])['status'] == 'STALE'


def paragraph(response):
    return response['sections'][0]['paragraphs'][0]


def mutate(response, case):
    item = paragraph(response)
    if case == 'id': item['evidence_ids'] = ['invented']
    elif case == 'quote': item['support'][0]['quote'] = 'Invented quotation absent from evidence.'
    elif case == 'short': item['support'][0]['quote'] = 'Reading'
    elif case == 'duplicate': item['support'] *= 2
    elif case == 'support-id': item['support'][0]['evidence_id'] = 'invented'
    elif case == 'empty-support': item['support'] = []
    elif case == 'nonstring-id': item['evidence_ids'] = [{}]
    elif case == 'text-limit': item['text'] = 'x' * 1801
    elif case == 'quote-limit': item['support'][0]['quote'] = 'x' * 401
    elif case == 'extra': item['path'] = '/invented'
    elif case == 'duplicate-title': response['sections'] *= 2
    elif case == 'title': response['sections'][0]['title'] = '<script>'
    elif case == 'priority': response['suggestions'][0]['priority'] = 'urgent'
    elif case == 'tradeoff': response['suggestions'][0]['tradeoff'] = ''
    elif case == 'unknown-limit': response['unknowns'] *= 13
    elif case == 'proposal-limit': response['suggestions'] *= 4
    elif case == 'surrogate': item['text'] = '\ud800'
    elif case == 'paragraph-limit':
        response['sections'] = [{'title': title, 'paragraphs': [copy.deepcopy(item)] * 4}
                                for title in docs.TITLES[:4]]


@pytest.mark.parametrize('case,kind', [
    ('id', 'INVALID_CITATION'), ('quote', 'INVALID_SUPPORT'), ('short', 'INVALID_SUPPORT'),
    ('duplicate', 'INVALID_SUPPORT'), ('support-id', 'INVALID_CITATION'),
    *[(name, 'INVALID_SCHEMA') for name in ['empty-support', 'nonstring-id', 'text-limit',
      'quote-limit', 'extra', 'duplicate-title', 'title', 'priority', 'tradeoff', 'unknown-limit',
      'proposal-limit', 'surrogate', 'paragraph-limit']],
])
def test_invalid_document_withheld_entirely(documentation, case, kind):
    root, workspace, brain, packet = documentation
    before = tree(root); model = DocumentModel(change=lambda r: mutate(r, case))
    with pytest.raises(ResponseValidationError) as error: brain.advise(packet, model)
    assert error.value.failure_kind == kind and error.value.__context__ is None
    assert model.calls == 1 and not list(workspace.glob('advice-*'))
    assert not list(workspace.glob('draft-*')) and not list(workspace.glob('review-*'))
    assert tree(root) == before


@pytest.mark.parametrize('raw,kind', [
    ('private body', 'INVALID_JSON'), ('{"sections":[],"sections":[]}', 'INVALID_JSON'),
    ('{"sections":NaN}', 'INVALID_JSON'), ('x' * 64001, 'INVALID_SCHEMA'),
])
def test_decoder_has_no_retained_private_error_context(documentation, raw, kind):
    _, _, brain, packet = documentation
    with pytest.raises(ResponseValidationError) as error: brain.advise(packet, DocumentModel(raw=raw))
    assert error.value.failure_kind == kind and error.value.__context__ is None
    assert 'private body' not in str(vars(error.value))


def test_every_cited_id_requires_its_own_quote(documentation):
    _, _, brain, packet = documentation
    # Add an operator note, producing a second independently bound evidence item.
    brain.note('The project is a reading tracker.')
    packet = brain.prepare('Explain the architecture.', documentation=True)
    second = next(e for e in packet['evidence'] if e['kind'] == 'operator_note')
    def change(response): paragraph(response)['evidence_ids'].append(second['evidence_id'])
    with pytest.raises(ResponseValidationError) as error: brain.advise(packet, DocumentModel(change=change))
    assert error.value.failure_kind == 'INVALID_SUPPORT'


def test_matching_quote_is_explicitly_not_a_truth_check(documentation):
    _, _, brain, packet = documentation
    result = brain.advise(packet, DocumentModel(change=lambda r: paragraph(r).update(text='The app passed a million tests.')))
    assert result['support_checks']['entailment_checked'] is False
    assert result['authority'] == 'UNVERIFIED_MODEL_REASONING'
    assert 'entailment is not checked' in result['effect']


@pytest.mark.parametrize('prefix', ['<script>x</script>', '```text', '~~~text', '> quoted', '---', '* item', '    indented', '\tindented'])
def test_model_markup_cannot_forge_local_citations(documentation, prefix):
    _, _, brain, packet = documentation
    model = DocumentModel(change=lambda r: paragraph(r).update(text=prefix + ' [fake](file:///secret)\n# Forged[^fake]'))
    result = brain.advise(packet, model)
    text = brain.draft(packet, advice_id=result['advice_id'])['content']
    assert '<script>' not in text and '\n# Forged' not in text
    assert r'\[fake\]' in text and r'\[^fake\]' in text
    assert '[^source-1]:' in text
    assert not any(line.startswith(('```text', '~~~text', '> quoted', '* item', '--- ')) for line in text.splitlines())
    prose = text.split('## Architecture\n', 1)[1].split('## Unknowns', 1)[0]
    assert not any(line.startswith(('    ', '\t')) for line in prose.splitlines())


def test_secret_output_and_inflight_changes_remain_withheld(documentation):
    root, workspace, brain, packet = documentation
    model = DocumentModel(change=lambda r: r.update(unknowns=['api_key = "sk-' + 'a' * 48 + '"']))
    with pytest.raises(BrainError, match='SECRET_SHAPED_WITHHELD'): brain.advise(packet, model)
    assert not list(workspace.glob('advice-*'))
    result = brain.advise(packet, DocumentModel(during=lambda: (root / 'README.md').write_text('# New\n')))
    assert result['status'] == 'STALE_DURING_ADVICE' and 'response' not in result
    assert not list(workspace.glob('advice-*'))


def test_cli_invalid_support_is_safe_and_packet_bound(documentation, monkeypatch, capsys):
    _, workspace, _, _ = documentation
    model = DocumentModel(change=lambda r: mutate(r, 'quote'))
    monkeypatch.setattr(brain_cli, '_client', lambda *a: model)
    assert brain_cli.main(['--workspace', str(workspace), 'draft-doc', '--ask']) == 2
    result = json.loads(capsys.readouterr().out)
    assert result['failure_kind'] == 'INVALID_SUPPORT' and result['model_called'] is True
    assert model.packet['response_contract'] == docs.CONTRACT
    assert 'Invented quotation' not in json.dumps(result)
    assert not list(workspace.glob('advice-*'))


def test_empty_documentation_does_not_construct_client(session, monkeypatch, capsys):
    _, workspace, _ = session
    def refuse(*args): raise AssertionError('No model client for an empty packet')
    monkeypatch.setattr(brain_cli, '_client', refuse)
    assert brain_cli.main(['--workspace', str(workspace), 'draft-doc', '--ask']) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['advice_id'] is None


def test_legacy_v1_packet_and_advice_remain_usable(documentation):
    _, workspace, brain, packet = documentation
    snapshot = json.loads((workspace / packet['snapshot_id']).read_text())
    legacy = brain._packet(snapshot, packet['snapshot_id'], 'Explain architecture.', strategy='ranked-multi-window-v1')
    assert 'response_contract' not in legacy
    result = brain.advise(legacy, Model())
    draft = brain.draft(legacy, advice_id=result['advice_id'])
    history = tree(workspace)
    assert brain.verify(draft['draft_id'])['status'] == 'CURRENT'
    assert SecondBrain(workspace).show(result['advice_id'])['result']['packet'] == legacy
    assert tree(workspace) == history


@pytest.mark.parametrize('field,value', [('excerpt_strategy', 'invented'), ('response_contract', 'invented')])
def test_forged_contract_or_strategy_rejected_before_call(documentation, field, value):
    _, _, brain, packet = documentation
    packet[field] = value; model = DocumentModel()
    with pytest.raises(BrainError, match='INVALID_ADVICE_PACKET'): brain.advise(packet, model)
    assert model.calls == 0


def test_retrieval_filters_writing_instructions_and_preserves_testing_and_filenames():
    question = 'What single maintainability improvement would you suggest for the routing and GET request handler? Explain the tradeoff and cite the selected code without claiming tests were run.'
    old = query_terms(question); new = query_terms(question, strategy='ranked-multi-window-v2')
    assert {'get', 'route', 'handler'} <= new
    assert 'test' in old and 'tradeoff' in old and 'test' not in new and 'tradeoff' not in new
    assert 'test' in query_terms('Which tests cover GET routing?', strategy='ranked-multi-window-v2')
    assert 'select' in query_terms('Explain selected.py tests', strategy='ranked-multi-window-v2')
