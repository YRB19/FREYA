"""Bounded documentation prose with locally checked supporting quotations."""
import html
import json
import re

from .reasoning import ResponseValidationError, SYSTEM

CONTRACT = 'freya.brain.documentation.v1'
TITLES = ['Overview', 'Architecture', 'Data flow', 'Setup and verification', 'Boundaries', 'Open decisions']
TEXT = {'type': 'string'}
IDS = {'type': 'array', 'items': TEXT}
SUPPORT = {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
    'properties': {'evidence_id': TEXT, 'quote': TEXT}, 'required': ['evidence_id', 'quote']}}
PARAGRAPH = {'type': 'object', 'additionalProperties': False,
    'properties': {'text': TEXT, 'evidence_ids': IDS, 'support': SUPPORT},
    'required': ['text', 'evidence_ids', 'support']}
SCHEMA = {'type': 'object', 'additionalProperties': False, 'properties': {
    'sections': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
        'properties': {'title': {'type': 'string', 'enum': TITLES},
                       'paragraphs': {'type': 'array', 'items': PARAGRAPH}},
        'required': ['title', 'paragraphs']}},
    'unknowns': {'type': 'array', 'items': TEXT},
    'suggestions': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
        'properties': {'priority': {'type': 'string', 'enum': ['HIGH', 'MEDIUM', 'LOW']},
                       'text': TEXT, 'tradeoff': TEXT, 'evidence_ids': IDS, 'support': SUPPORT},
        'required': ['priority', 'text', 'tradeoff', 'evidence_ids', 'support']}}},
    'required': ['sections', 'unknowns', 'suggestions']}

INSTRUCTIONS = """
Prepare a concise review-only project document, not a file inventory. Prefer 2-4
short sections with one connected prose paragraph each. Explain a supported
cross-file story: purpose, component responsibilities and data flow, then setup
or boundaries where evidence permits. A session's supplied purpose may describe
an evaluation task; never substitute that for the project's actual purpose.
Use only the allowed section titles and omit sections that cannot be supported.
Every paragraph and suggestion needs 1-4 evidence_ids and a support item for each
ID. Each support quote must be an EXACT 8-400 character substring of that item's
text, including case/whitespace. Choose the smallest useful excerpt supporting
the claim; a quote match does not prove entailment. Do not copy unrelated text
just to fill a support field. Each factual clause must follow from its own cited
items. Do not guess opaque helper implementations, path layouts or test results.
Keep unknowns explicit. At most 3 suggestions, each a concrete prioritized
proposal and tradeoff grounded in the cited text, never an accepted decision.
Prefer specific design choices over generic 'run tests' advice. No model-authored
links or citation markup: citations will be constructed locally. Keep paragraphs
under 1800 characters, unknowns/proposals/tradeoffs under 1200, and total prose
paragraphs at most 12. Output exactly sections, unknowns and suggestions using
the supplied schema. This is unverified documentation, with no action authority.
"""


def _schema():
    raise ResponseValidationError('INVALID_SCHEMA')


def _object(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys): _schema()


def _array(value, maximum, minimum=0):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum: _schema()


def _string(value, maximum):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum or
            '\0' in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value)): _schema()


def validate(response, packet):
    """Check structure, citation membership and quote equality, not entailment."""
    _object(response, ['sections', 'unknowns', 'suggestions'])
    _array(response['sections'], 6); _array(response['unknowns'], 12); _array(response['suggestions'], 3)
    indexed = {e['evidence_id']: e for e in packet['evidence']}
    quoted = 0

    def claim(item, suggestion=False):
        nonlocal quoted
        _object(item, ['text', 'evidence_ids', 'support'] + (['priority', 'tradeoff'] if suggestion else []))
        _string(item['text'], 1200 if suggestion else 1800)
        if suggestion:
            if item['priority'] not in ('HIGH', 'MEDIUM', 'LOW'): _schema()
            _string(item['tradeoff'], 1200)
        ids = item['evidence_ids']; _array(ids, 4, 1)
        if any(not isinstance(e, str) for e in ids) or len(set(ids)) != len(ids): _schema()
        if any(e not in indexed for e in ids): raise ResponseValidationError('INVALID_CITATION')
        _array(item['support'], 4, 1)
        supported = set()
        for support in item['support']:
            _object(support, ['evidence_id', 'quote'])
            eid = support['evidence_id']; quote = support['quote']
            if not isinstance(eid, str): _schema()
            if eid not in indexed: raise ResponseValidationError('INVALID_CITATION')
            _string(quote, 400)
            if (eid not in ids or eid in supported or len(quote.strip()) < 8 or
                    quote not in indexed[eid]['text']):
                raise ResponseValidationError('INVALID_SUPPORT')
            supported.add(eid); quoted += 1
        if supported != set(ids): raise ResponseValidationError('INVALID_SUPPORT')

    titles = set(); paragraphs = 0
    for section in response['sections']:
        _object(section, ['title', 'paragraphs'])
        title = section['title']
        if not isinstance(title, str) or title not in TITLES or title in titles: _schema()
        titles.add(title); _array(section['paragraphs'], 4, 1)
        paragraphs += len(section['paragraphs'])
        if paragraphs > 12: _schema()
        for item in section['paragraphs']: claim(item)
    for text in response['unknowns']: _string(text, 1200)
    for item in response['suggestions']: claim(item, suggestion=True)
    return {'paragraphs': paragraphs, 'support_quotes': quoted, 'entailment_checked': False}


def answer(packet, client):
    if packet.get('response_contract') != CONTRACT: _schema()
    if not packet['evidence']:
        return {'status': 'NO_EVIDENCE', 'packet': packet, 'model_called': False,
                'effect': 'No evidence; no model request or documentation interpretation.'}
    text, metrics = client.complete(SYSTEM + INSTRUCTIONS, json.dumps(packet, ensure_ascii=False), SCHEMA)
    # Decoder errors can retain raw text. Raise only after leaving the handler.
    invalid = False; oversized = False
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError()
            result[key] = value
        return result
    def nonfinite(value): raise ValueError()
    try:
        if not isinstance(text, str): raise ValueError()
        oversized = len(text.encode()) > 64000
        if not oversized:
            response = json.loads(text, object_pairs_hook=unique, parse_constant=nonfinite)
    except (ValueError, TypeError, UnicodeError, RecursionError): invalid = True
    if invalid: raise ResponseValidationError('INVALID_JSON')
    if oversized: _schema()
    checks = validate(response, packet)
    # Keep original text for the session's secret screen; never redact a quote
    # into apparent equality. Publication and freshness remain session-owned.
    return {'status': 'MODEL_RESPONSE', 'packet': packet, 'response': response, 'metrics': metrics,
            'model_called': True, 'authority': 'UNVERIFIED_MODEL_REASONING', 'support_checks': checks,
            'effect': 'Review-only prose. Citation/quote membership checked; entailment is not checked. No approval or execution authority.'}


def _prose(text):
    # Titles/citations are local. Disable model-authored links, HTML and headings.
    text = ' '.join(text.splitlines()).strip().replace('\\', '\\\\')
    for mark in ('[', ']', '#', '`', '~', '*', '_', '|', '-', '+', '!'):
        text = text.replace(mark, '\\' + mark)
    return html.escape(text, quote=False)


def render(response, packet):
    validate(response, packet)
    indexed = {e['evidence_id']: e for e in packet['evidence']}
    cited = {}; quotes = {}
    def references(item):
        refs = []
        for eid in item['evidence_ids']:
            if eid not in cited: cited[eid] = 'source-' + str(len(cited) + 1); quotes[eid] = []
            refs.append('[^' + cited[eid] + ']')
        for support in item['support']:
            if support['quote'] not in quotes[support['evidence_id']]:
                quotes[support['evidence_id']].append(support['quote'])
        return ''.join(refs)
    lines = []
    for section in response['sections']:
        lines += ['## ' + section['title'], '']
        for paragraph in section['paragraphs']:
            lines += [_prose(paragraph['text']) + ' ' + references(paragraph), '']
    if not response['sections']: lines += ['No source-supported narrative was supplied.', '']
    lines += ['## Unknowns', ''] + ['- ' + _prose(t) for t in response['unknowns']]
    if not response['unknowns']: lines += ['No additional unknowns supplied; this is not a completeness claim.']
    lines += ['', '## Proposed improvements — unaccepted', '']
    for item in sorted(response['suggestions'], key=lambda i: ('HIGH', 'MEDIUM', 'LOW').index(i['priority'])):
        lines += ['- **' + item['priority'] + '**: ' + _prose(item['text']) + ' ' + references(item),
                  '  Tradeoff: ' + _prose(item['tradeoff'])]
    if not response['suggestions']: lines += ['No proposed improvements supplied.']
    lines += ['', '## Citation and quote appendix', '',
              'Exact quote matches do not establish factual support or current runtime behavior.', '']
    for eid, label in cited.items():
        evidence = indexed[eid]; citation = evidence['citation']
        # All locations/hashes/authorities come from the locally bound packet.
        descriptor = json.dumps(citation, sort_keys=True, ensure_ascii=True)
        lines += ['[^' + label + ']: ' + _prose(evidence['authority']) + ' — ' + _prose(descriptor), '']
        for quote in quotes[eid]:
            fence = '`' * max(3, 1 + max((len(m) for m in re.findall(r'`+', quote)), default=0))
            lines += ['    ' + fence + 'text', *['    ' + line for line in quote.splitlines()], '    ' + fence, '']
    return lines
