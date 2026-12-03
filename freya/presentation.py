"""Typed presentation options confer no fact, approval or execution authority."""
import hashlib
import json
import re


class PreferenceError(ValueError):
    pass


OPTIONS = {'response_detail': ('concise', 'standard', 'detailed'), 'suggestions': ('include', 'omit')}
DEFAULTS = {'response_detail': 'standard', 'suggestions': 'include'}
MAX_REVISIONS = 256


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def valid_hash(value):
    return isinstance(value, str) and re.fullmatch(r'[a-f0-9]{64}', value) is not None


def values_valid(values, *, partial=False):
    return (isinstance(values, dict) and (set(values) <= set(OPTIONS) if partial else set(values) == set(OPTIONS)) and
            all(isinstance(v, str) and v in OPTIONS[k] for k, v in values.items()))


def validate_snapshot(snapshot, project):
    if (not isinstance(project, str) or not 1 <= len(project) <= 80 or project != project.strip() or
            not isinstance(snapshot, dict) or set(snapshot) != {'schema', 'project', 'revision', 'head_hash', 'values', 'authority'} or
            snapshot['schema'] != 'freya.presentation-preferences.v1' or snapshot['authority'] != 'PRESENTATION_ONLY' or
            snapshot['project'] != project or type(snapshot['revision']) is not int or
            not 0 <= snapshot['revision'] <= MAX_REVISIONS or not valid_hash(snapshot['head_hash']) or
            not values_valid(snapshot['values'])):
        raise PreferenceError('INVALID_PRESENTATION_PREFERENCES')
    return snapshot


def instructions(snapshot):
    detail = {'concise': 'Use short, direct wording.', 'standard': 'Use a moderate level of detail.',
              'detailed': 'Explain the available evidence in more detail without adding unsupported claims.'}
    suggestions = {'include': 'Include useful suggestions when supported by the evidence.',
                   'omit': 'Return an empty suggestions array.'}
    return ('\nPresentation preferences only; all evidence and authority rules still apply. ' +
            detail[snapshot['values']['response_detail']] + ' ' + suggestions[snapshot['values']['suggestions']])
