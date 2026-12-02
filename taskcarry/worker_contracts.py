"""Versioned record shapes for the governor/worker channel (M1).

These validators do not grant access, write state, or register public tools.
Trusted caller binding, scope checks, transactions and source acquisition must
be supplied by the shared engine before the records can be used operationally.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import PurePosixPath, PureWindowsPath
import re

from .contracts import schema, string, validate
from .store import GovernanceError

CONTRACT_VERSION = 1
MAX_RECORD_BYTES = 8 * 1024
DEFAULT_RESPONSE_BYTES = 16 * 1024
COLLECTIONS = {
    'binding': 'worker_bindings', 'source': 'worker_sources',
    'handback': 'worker_handbacks', 'disposition': 'worker_dispositions',
    'read_receipt': 'worker_reads',
}
ROLES = ('governor', 'worker', 'reader')
WRITE_ACTIONS = ('progress', 'checkpoint', 'handback', 'read_receipt', 'experience_note', 'experience_feedback')
REVISION = {'type': 'integer', 'minimum': 1}
IDENTITY = string()
STRINGS = {'type': 'array', 'items': IDENTITY, 'maxItems': 64, 'uniqueItems': True}
REF = schema({'reference_id': IDENTITY, 'revision': REVISION, 'content_sha256': string()},
             ['reference_id', 'revision', 'content_sha256'])
REFS = {'type': 'array', 'items': REF, 'minItems': 1, 'maxItems': 64}
BASE = {'contract_version': {'type': 'integer', 'enum': [CONTRACT_VERSION]},
        'project_id': IDENTITY, 'revision': REVISION}


def record(properties, required):
    return schema({**BASE, **properties}, [*BASE, *required])


RECORD_SCHEMAS = {
    'binding': record({
        'binding_id': IDENTITY, 'role': string(enum=list(ROLES)), 'display_name': string(),
        'state': string(enum=['active', 'revoked']),
        'read_project_shared': {'type': 'boolean'}, 'share_project': {'type': 'boolean'},
        'read_references': REFS,
        'overview_roles': {'type': 'array', 'minItems': 1, 'maxItems': 24, 'items': schema({
            'role': IDENTITY, 'responsibility': string(), 'task_id': IDENTITY, 'external': {'type': 'boolean'}},
            ['role', 'responsibility'])},
        'assignments': {'type': 'array', 'maxItems': 64, 'items': schema({
            'task_id': IDENTITY, 'workspace_id': IDENTITY,
            'write_actions': {'type': 'array', 'items': string(enum=list(WRITE_ACTIONS)),
                              'maxItems': len(WRITE_ACTIONS), 'uniqueItems': True}},
            ['task_id', 'workspace_id', 'write_actions'])}},
        ['binding_id', 'role', 'state', 'read_project_shared', 'share_project', 'assignments']),
    'source': record({
        'reference_id': IDENTITY, 'owner_binding_id': IDENTITY, 'task_id': IDENTITY, 'display_title': string(),
        'visibility': string(enum=['self', 'project']), 'state': string(enum=['active', 'revoked']),
        'content_sha256': string(), 'size': {'type': 'integer', 'minimum': 0},
        'media_type': string(enum=['text/markdown', 'text/plain', 'application/json',
                                   'application/octet-stream', 'image/png', 'image/jpeg',
                                   'image/webp', 'image/svg+xml', 'application/pdf']),
        'origin': schema({'kind': string(enum=['artifact', 'git']), 'artifact_id': IDENTITY,
                          'artifact_revision': REVISION, 'commit': string(), 'path': string()}, ['kind'])},
        ['reference_id', 'owner_binding_id', 'task_id', 'visibility', 'state',
         'content_sha256', 'size', 'media_type', 'origin']),
    'handback': record({
        'handback_id': IDENTITY, 'binding_id': IDENTITY, 'task_id': IDENTITY,
        'workspace_id': IDENTITY, 'kind': string(enum=['document', 'code']),
        'state': string(enum=['draft', 'submitted']), 'summary': string(), 'next_step': string(),
        'basis': schema({'binding_revision': REVISION, 'task_fingerprint': string()},
                        ['binding_revision', 'task_fingerprint']),
        'sources': REFS,
        'code': schema({'base': string(), 'commit': string(),
                        'paths': {'type': 'array', 'items': string(), 'minItems': 1,
                                  'maxItems': 100, 'uniqueItems': True}}, ['base', 'commit', 'paths'])},
        ['handback_id', 'binding_id', 'task_id', 'workspace_id', 'kind', 'state',
         'summary', 'next_step', 'basis', 'sources']),
    'disposition': record({
        'disposition_id': IDENTITY, 'actor_binding_id': IDENTITY,
        'handback_id': IDENTITY, 'handback_revision': REVISION,
        'verdict': string(enum=['received', 'needs_revision', 'needs_decision', 'technically_received']),
        'summary': string(), 'sources': REFS},
        ['disposition_id', 'actor_binding_id', 'handback_id', 'handback_revision',
         'verdict', 'summary', 'sources']),
    'read_receipt': record({
        'receipt_id': IDENTITY, 'binding_id': IDENTITY, 'reference': REF,
        'phase': string(enum=['acquired', 'read']), 'evidence_refs': STRINGS,
        'summary': string()}, ['receipt_id', 'binding_id', 'reference', 'phase', 'evidence_refs', 'summary']),
}


def _relative_path(value):
    if (not value or '\\' in value or '\x00' in value
            or PurePosixPath(value).is_absolute() or PureWindowsPath(value).drive
            or any(part in ('', '.', '..') for part in value.split('/'))):
        raise ValueError('Content paths must be explicit portable relative paths')
    for part in value.split('/'):
        if (part.endswith((' ', '.')) or re.search(r'[\x00-\x1f<>:"|?*]', part)
                or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', part)):
            raise ValueError('Content path contains a nonportable component')


def valid_display_name(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 96 and value.isprintable()


def _walk(value, key=''):
    if isinstance(value, dict):
        for name, child in value.items():
            _walk(child, name)
    elif isinstance(value, list):
        for child in value:
            _walk(child, 'path' if key == 'paths' else '')
    elif isinstance(value, str):
        if not value.strip() or '\x00' in value:
            raise ValueError('Record text must be nonempty and contain no NUL')
        if key in ('display_title', 'display_name') and not valid_display_name(value):
            raise ValueError('Use one short, printable name suitable for a group notification')
        if key.endswith('_id') and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', value):
            raise ValueError('Invalid stable identity')
        if key in ('content_sha256', 'task_fingerprint') and not re.fullmatch('[0-9a-f]{64}', value):
            raise ValueError('Expected an exact lowercase SHA-256 fingerprint')
        if key in ('base', 'commit') and not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', value):
            raise ValueError('Expected an exact Git object identity')
        if key == 'path':
            _relative_path(value)


def validate_record(kind, value):
    """Return an independent validated copy, or fail before any caller mutation.

    Record-shape validation is deliberately not an authorization decision.
    In particular a supplied binding ID or project visibility cannot self-grant.
    """
    try:
        if kind not in RECORD_SCHEMAS:
            raise ValueError('Unsupported worker record kind')
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False,
                             sort_keys=True, separators=(',', ':')).encode('utf-8')
        if len(encoded) > MAX_RECORD_BYTES:
            raise GovernanceError('WORKER_RECORD_TOO_LARGE',
                                  'Keep compact metadata in records; reference large bodies separately.')
        validate(value, RECORD_SCHEMAS[kind])
        _walk(value)
        if kind == 'binding':
            pairs = [(a['task_id'], a['workspace_id']) for a in value['assignments']]
            if len(pairs) != len(set(pairs)):
                raise ValueError('A task/workspace assignment cannot be duplicated')
            if value['role'] == 'reader' and (value['share_project'] or
                    any(a['write_actions'] for a in value['assignments'])):
                raise ValueError('A reader cannot be assigned state-changing actions')
            if 'read_references' in value:
                if value['read_project_shared']:
                    raise ValueError('Select either individual source versions or the project-wide shared directory')
                refs = [(item['reference_id'], item['revision']) for item in value['read_references']]
                if len(refs) != len(set(refs)):
                    raise ValueError('Select each exact source version only once')
            if 'overview_roles' in value:
                rows = value['overview_roles']
                if len({r['role'] for r in rows}) != len(rows):
                    raise ValueError('Give each overview role a unique label')
                for row in rows:
                    if ('task_id' in row) == ('external' in row) or ('external' in row and row['external'] is not True):
                        raise ValueError('Select a local task or identify an external workstream')
                    if len(row['role'].encode()) > 60 or len(row['responsibility'].encode()) > 240:
                        raise ValueError('Use a short project-facing role and responsibility')
        elif kind == 'source':
            origin = value['origin']
            expected = ({'kind', 'artifact_id', 'artifact_revision'} if origin['kind'] == 'artifact'
                        else {'kind', 'commit', 'path'})
            if set(origin) != expected:
                raise ValueError('Source origin must describe exactly one artifact or Git version')
        elif kind == 'handback':
            if (value['kind'] == 'code') != ('code' in value):
                raise ValueError('Only code handbacks require the complete Git base/commit/path contract')
            if 'code' in value:
                paths = value['code']['paths']
                if len({p.casefold() for p in paths}) != len(paths):
                    raise ValueError('Content paths cannot differ only by case')
        elif kind == 'read_receipt':
            if value['phase'] == 'read' and not value['evidence_refs']:
                raise ValueError('A read report requires actual conversation evidence')
        if kind in ('handback', 'disposition'):
            refs = [source['reference_id'] for source in value['sources']]
            if len(refs) != len(set(refs)):
                raise ValueError('A source may appear only once in a record version')
    except (TypeError, ValueError, RecursionError, UnicodeError) as exc:
        raise GovernanceError('WORKER_CONTRACT_INVALID', str(exc)) from exc
    return deepcopy(value)
