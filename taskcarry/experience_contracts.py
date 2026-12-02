"""Finite data contracts; natural-language experience never becomes executable code."""
from copy import deepcopy
import json
import re

from .contracts import validate
from .worker_tools import schema, string, REF
from .worker_contracts import _walk
from .store import GovernanceError

VERSION = 1
MAX_RECORD_BYTES = 4096
CONDITION = schema({'key': string(), 'equals': string()}, ['key', 'equals'])
CONDITIONS = {'type': 'array', 'maxItems': 8, 'items': CONDITION}
REFS = {'type': 'array', 'minItems': 1, 'maxItems': 8, 'items': REF}
DECISION = schema({'source_id': string(), 'fact_id': string(),
                   'revision': {'type': 'integer', 'minimum': 1}}, ['source_id', 'fact_id', 'revision'])
BASE = {'contract_version': {'type': 'integer', 'enum': [VERSION]},
        'project_id': string(), 'revision': {'type': 'integer', 'minimum': 1},
        'owner_binding_id': string(), 'task_id': string(), 'workspace_id': string(), 'change_reason': string()}
NOTE_SCHEMA = schema({**BASE, 'experience_id': string(), 'scope': string(enum=['task', 'project']),
    'state': string(enum=['proposed', 'active', 'paused', 'retired']),
    'kind': string(enum=['pitfall', 'practice', 'rejected_option', 'note']),
    'problem': string(), 'suggestion': string(), 'rationale': string(),
    'applies_when': {**CONDITIONS, 'minItems': 1}, 'exclusions': CONDITIONS,
    'reevaluate_when': CONDITIONS, 'evidence_refs': REFS,
    'exclusion_groups': {'type': 'array', 'maxItems': 4, 'items': {**CONDITIONS, 'minItems': 1}},
    'bound_versions': {**REFS, 'minItems': 0},
    'decision_refs': {'type': 'array', 'maxItems': 4, 'items': DECISION},
    'rejected_alternatives': {'type': 'array', 'maxItems': 4, 'items': schema({
        'option': string(), 'reason': string(), 'reconsider_when': string()},
        ['option', 'reason', 'reconsider_when'])}},
    [*BASE, 'experience_id', 'scope', 'state', 'problem', 'suggestion',
     'applies_when', 'exclusions', 'reevaluate_when', 'evidence_refs'])
FEEDBACK_SCHEMA = schema({**BASE, 'feedback_id': string(), 'experience_id': string(),
    'note_revision': {'type': 'integer', 'minimum': 1},
    'outcome': string(enum=['helpful', 'failed', 'corrected', 'not_applicable', 'observation']),
    'summary': string(), 'evidence_refs': REFS,
    'visibility': string(enum=['self', 'task', 'project']),
    'use': schema({'status': string(enum=['applied', 'not_applied', 'unknown']),
        'context': {'type': 'array', 'maxItems': 8, 'items': schema({'key': string(), 'value': string(), 'source': REF}, ['key', 'value', 'source'])}}, ['status', 'context']),
    'application_ref': schema({'feedback_id': string(), 'revision': {'type': 'integer', 'minimum': 1}}, ['feedback_id', 'revision'])},
    [*BASE, 'feedback_id', 'experience_id', 'note_revision', 'outcome', 'summary', 'evidence_refs'])


def text_bounds(value, key=''):
    if isinstance(value, dict):
        for name, child in value.items():
            text_bounds(child, name)
    elif isinstance(value, list):
        for child in value:
            text_bounds(child, key)
    elif isinstance(value, str):
        if not value.strip() or '\x00' in value or len(value.encode('utf-8')) > 1200:
            raise ValueError('Use nonempty bounded text without NUL')
        if key == 'key' and not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}', value):
            raise ValueError('Condition keys must be finite portable names')
        if key in {'equals', 'value'} and len(value.encode('utf-8')) > 300:
            raise ValueError('Condition values exceed 300 UTF-8 bytes')


def validate_record(kind, supplied):
    try:
        value = deepcopy(supplied)
        if kind == 'note' and isinstance(value, dict):
            value.setdefault('kind', 'note')
        elif isinstance(value, dict):
            value.setdefault('visibility', 'task')
        validate(value, NOTE_SCHEMA if kind == 'note' else FEEDBACK_SCHEMA)
        _walk(value)
        text_bounds(value)
        if len(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()) > MAX_RECORD_BYTES:
            raise ValueError('Reference long content; experience records allow 4096 UTF-8 bytes')
        for group in ('applies_when', 'exclusions', 'reevaluate_when') if kind == 'note' else ():
            keys = [item['key'] for item in value[group]]
            if len(keys) != len(set(keys)):
                raise ValueError('A condition group cannot repeat a key')
        for field in ('evidence_refs', 'bound_versions'):
            refs = value.get(field, [])
            if len({ref['reference_id'] for ref in refs}) != len(refs):
                raise ValueError('Use one exact revision per source within each group')
        for group in value.get('exclusion_groups', []):
            if len({c['key'] for c in group}) != len(group):
                raise ValueError('Conjunctive exclusion keys must be unique')
        if 'use' in value:
            context = value['use']['context']
            if len({c['key'] for c in context}) != len(context):
                raise ValueError('Application condition keys must be unique')
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise GovernanceError('EXPERIENCE_CONTRACT_INVALID', str(exc)) from exc
    return value


def compare_conditions(note, values):
    """Pure tri-state selection. Caller values require separate source checking."""
    reasons, missing, missing_groups = [], [], []
    excluded = any(values.get(c['key']) == c['equals'] for c in note['exclusions'])
    mismatched = any(c['key'] in values and values[c['key']] != c['equals'] for c in note['applies_when'])
    for name in ('applies_when', 'exclusions', 'reevaluate_when'):
        absent = [c['key'] for c in note[name] if c['key'] not in values]
        if absent:
            missing_groups.append(name)
            missing.extend(key for key in absent if key not in missing)
    for group in note.get('exclusion_groups', []):
        known_false = any(c['key'] in values and values[c['key']] != c['equals'] for c in group)
        if not known_false:
            absent = [c['key'] for c in group if c['key'] not in values]
            if absent:
                missing.extend(key for key in absent if key not in missing)
                if 'exclusion_groups' not in missing_groups:
                    missing_groups.append('exclusion_groups')
            else:
                excluded = True
    reevaluate = any(values.get(c['key']) == c['equals'] for c in note['reevaluate_when'])
    if excluded or mismatched:
        state = 'not_applicable'
        reasons.append('excluded_condition' if excluded else 'prerequisite_mismatch')
    elif missing:
        state = 'unknown'; reasons.append('missing_conditions')
    elif reevaluate:
        state = 'review_required'; reasons.append('reevaluation_condition')
    else:
        state = 'candidate'; reasons.append('supplied_conditions_match')
    if reevaluate and 'reevaluation_condition' not in reasons:
        reasons.append('reevaluation_condition')
    # Bounded group names explain a gap without duplicating potentially long
    # condition keys or weakening the existing tri-state comparison.
    return {'applicability': state, 'reason_codes': reasons, 'missing_evidence': missing,
            'missing_condition_groups': missing_groups}
