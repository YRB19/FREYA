"""Filename eligibility never grants authority or rewrites legacy evidence."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from freya import context_cli, pipeline
from freya.classifier import classify
from freya.state_store import FreyaStateStore, hash_file
from test_conversations import env, REL, confirmed_plan
from test_project_context import fingerprint, ingest, service


@pytest.mark.parametrize('rel', ['.DS_Store', 'UsageOS/.DS_Store',
                                 'Claude Data/ResearchOS/deep-research-n8n/.DS_Store'])
def test_metadata_pipeline_stops_before_content_scan_or_extraction(tmp_path, monkeypatch, rel):
    root = tmp_path / 'vault'; source = root / rel
    source.parent.mkdir(parents=True, exist_ok=True); source.write_bytes(b'\xffmetadata')
    store = FreyaStateStore(tmp_path / 'state.sqlite3')
    try:
        store.touch_seen(rel, hash_file(source))
        def refuse(*a, **k):
            pytest.fail('metadata must stop before content scan, resolution or extraction')
        monkeypatch.setattr(pipeline, 'scan_for_secrets', refuse)
        monkeypatch.setattr(pipeline, '_read_content_if_safe', refuse)
        monkeypatch.setattr(pipeline, '_run_extraction', refuse)
        monkeypatch.setattr(pipeline.ProjectCatalog, 'resolve', refuse)
        pipeline.handle_file(source, rel, 'changed', store)
        record = store.get(rel)
        assert record.status == 'IGNORED' and record.classification == 'generated_or_binary'
        assert record.extracted_content_hash is None
        assert store._conn.execute('SELECT count(*) FROM plans').fetchone()[0] == 0
    finally:
        store._conn.close()


@pytest.mark.parametrize('name', ['DS_Store', '.ds_store', '.DS_Store.md',
                                  'backup.DS_Store', '.DS_Store.py'])
def test_only_exact_finder_basename_is_metadata(name):
    assert not classify(Path('UsageOS') / name).ignorable


def legacy_source(env, rel):
    """A misleading legacy cache, including review statements, on arbitrary bytes."""
    confirmed_plan(env)
    original = env[2].get(REL)
    source = env[0] / rel
    source.parent.mkdir(parents=True, exist_ok=True); source.write_bytes(b'legacy bytes')
    record = deepcopy(original)
    record.path = rel
    record.content_hash = record.extracted_content_hash = hash_file(source)
    record.classification = 'documentation'  # Cached classification must not bypass the gate.
    knowledge = record.extracted_knowledge
    knowledge.pop('conversation', None)
    knowledge.pop('conversation_parser_version', None)
    knowledge['observed_facts'] = [{'subject': 'UsageOS', 'object': 'PostgreSQL',
        'source_excerpt': 'UsageOS depends on PostgreSQL.', 'evidence_type': 'PROJECT_DOCUMENTATION'}]
    env[2]._upsert(record)
    with env[2]._cursor() as cursor:
        cursor.execute('UPDATE plans SET source_file=? WHERE source_file=?', (rel, REL))
        for row in cursor.execute('SELECT review_id,context_json FROM review_packets').fetchall():
            context = json.loads(row['context_json'])
            context['sources'][rel] = context['sources'].pop(REL)
            context['sources'][rel]['extracted_hash'] = record.extracted_content_hash
            cursor.execute('UPDATE review_packets SET context_json=? WHERE review_id=?',
                           (json.dumps(context), row['review_id']))
    return source


@pytest.mark.parametrize('rel,eligibility', [
    ('UsageOS/.DS_Store', 'SOURCE_METADATA'),
    ('UsageOS/legacy.pdf', 'UNSUPPORTED_EXTRACTION_FORMAT'),
    ('UsageOS/results.json', 'UNSUPPORTED_EXTRACTION_FORMAT'),
    ('UsageOS/.env', 'SOURCE_IGNORED'),
    ('UsageOS/node_modules/legacy.md', 'SOURCE_IGNORED'),
])
def test_legacy_claims_excluded_for_every_kind_without_rewriting_history(env, monkeypatch, rel, eligibility):
    legacy_source(env, rel)
    # Prove that these payloads would otherwise expose each cached evidence kind.
    with monkeypatch.context() as control:
        control.setattr('freya.project_context._extraction_eligibility', lambda path: 'SUPPORTED_FORMAT')
        for kind in ['fact', 'candidate', 'operator_statement']:
            assert any(r['citation']['source_file'] == rel for r in
                       service(env).search('UsageOS', 'PostgreSQL', kind=kind)['results'])
    before = fingerprint(env[2])
    result = service(env).overview('UsageOS', verify_sources=True)
    source = next(s for s in result['sources'] if s['path'] == rel)
    assert result['total_sources'] == 2 and result['cached_status_counts'] == {'NEEDS_REVIEW': 2}
    assert source['classification'] == 'documentation' and source['status'] == 'NEEDS_REVIEW'
    assert source['extraction_eligibility'] == eligibility
    assert source['issues'] == [eligibility] and source['source_freshness'] == 'SOURCE_MATCH'
    assert source['latest_plan']['review_freshness'] == 'NOT_CHECKED'
    for verify in [False, True]:
        for kind in [None, 'fact', 'candidate', 'operator_statement', 'chat']:
            search = service(env).search('UsageOS', 'PostgreSQL', kind=kind, verify_sources=verify)
            assert all(r['citation']['source_file'] != rel for r in search['results'])
            assert next(s for s in search['excluded_sources'] if s['source_file'] == rel)['issues'] == [eligibility]
    assert fingerprint(env[2]) == before


@pytest.mark.parametrize('rel', ['UsageOS/.DS_Store', 'UsageOS/a.pdf'])
def test_excluded_sources_retain_existing_verification_byte_charge(env, monkeypatch, rel):
    source = legacy_source(env, rel)
    budget = env[1].stat().st_size
    monkeypatch.setattr('freya.project_context.MAX_VERIFY_BYTES', budget)
    overview = service(env).overview('UsageOS', verify_sources=True)
    records = {s['path']: s for s in overview['sources']}
    assert records[rel]['source_freshness'] == 'SOURCE_MATCH'
    assert records[REL]['source_freshness'] == 'VERIFICATION_BUDGET_EXCEEDED'
    monkeypatch.setattr('freya.project_context.MAX_VERIFY_BYTES', budget + source.stat().st_size)
    assert all(s['source_freshness'] == 'SOURCE_MATCH'
               for s in service(env).overview('UsageOS', verify_sources=True)['sources'])


def test_oversized_pdf_keeps_format_and_freshness_reasons_and_limits(env):
    source = legacy_source(env, 'UsageOS/legacy.pdf')
    source.write_bytes(b'%' * 500001)
    with env[2]._cursor() as cursor:
        cursor.execute('UPDATE files SET content_hash=?,extracted_content_hash=? WHERE path=?',
                       (hash_file(source), hash_file(source), 'UsageOS/legacy.pdf'))
    item = next(s for s in service(env).overview('UsageOS', verify_sources=True)['sources']
                if s['path'] == 'UsageOS/legacy.pdf')
    assert item['extraction_eligibility'] == 'UNSUPPORTED_EXTRACTION_FORMAT'
    assert item['source_freshness'] == 'SOURCE_TOO_LARGE'
    assert item['issues'] == ['SOURCE_TOO_LARGE', 'UNSUPPORTED_EXTRACTION_FORMAT']


@pytest.mark.parametrize('rel,eligibility', [('UsageOS/.DS_Store', 'SOURCE_METADATA'),
    ('UsageOS/results.json', 'UNSUPPORTED_EXTRACTION_FORMAT')])
def test_unextracted_format_gate_keeps_missing_snapshot_and_does_not_probe(env, monkeypatch, rel, eligibility):
    legacy_source(env, rel)
    with env[2]._cursor() as cursor:
        cursor.execute('UPDATE files SET extracted_content_hash=NULL,entity_status=? WHERE path=?', ('AMBIGUOUS', rel))
    # Only the selected unextracted record is verified; inventory is still complete.
    paths = [r['path'] for r in service(env).overview('UsageOS')['sources']]
    monkeypatch.setattr('freya.project_context.confined_path', lambda *a: pytest.fail('no snapshot; no probe'))
    overview = service(env).overview('UsageOS', limit=1, offset=paths.index(rel), verify_sources=True)
    assert overview['total_sources'] == 2 and len(overview['sources']) == 1
    item = overview['sources'][0]
    assert item['extraction_eligibility'] == eligibility
    assert item['source_freshness'] == 'SNAPSHOT_UNAVAILABLE'
    assert {eligibility, 'ATTRIBUTION_UNRESOLVED', 'SNAPSHOT_UNAVAILABLE'} <= set(item['issues'])


@pytest.mark.parametrize('rel', ['UsageOS/readme.md', 'UsageOS/architecture.txt',
    'UsageOS/README.rst', 'UsageOS/app.py', 'UsageOS/settings.yaml',
    'UsageOS/settings.yml', 'UsageOS/settings.toml', 'UsageOS/settings.ini',
    'UsageOS/settings.cfg', 'UsageOS/Dockerfile'])
def test_supported_parser_categories_remain_eligible(env, rel):
    ingest(env, rel, 'UsageOS depends on PostgreSQL.\n')
    item = next(s for s in service(env).overview('UsageOS')['sources'] if s['path'] == rel)
    assert item['extraction_eligibility'] == 'SUPPORTED_FORMAT' and not item['issues']
    native = next(s for s in service(env).overview('UsageOS')['sources'] if s['path'] == REL)
    assert native['extraction_eligibility'] == 'SUPPORTED_FORMAT' and not native['issues']
    assert service(env).search('UsageOS', 'PostgreSQL', kind='chat')['total'] == 1


@pytest.mark.parametrize('command', ['overview', 'search'])
def test_cli_exposes_eligibility_independently_from_hash_match(env, capsys, command):
    legacy_source(env, 'UsageOS/legacy.pdf')
    args = ['--db-path', str(env[2].db_path), '--vault-root', str(env[0]), command, 'UsageOS']
    if command == 'search': args.append('PostgreSQL')
    assert context_cli.main([*args, '--verify-sources']) == 0
    result = json.loads(capsys.readouterr().out)
    if command == 'overview':
        item = next(s for s in result['sources'] if s['path'].endswith('.pdf'))
        assert item['extraction_eligibility'] == 'UNSUPPORTED_EXTRACTION_FORMAT'
        assert item['source_freshness'] == 'SOURCE_MATCH'
    else:
        assert any(s['issues'] == ['UNSUPPORTED_EXTRACTION_FORMAT'] for s in result['excluded_sources'])
