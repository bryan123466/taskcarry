"""Server-bound project membership, selected content and durable handback.

This is an application authorization boundary, not a sandbox for other processes
running under the same OS account. The unrestricted local API remains an admin
interface. Bound endpoints never accept their identity from tool arguments.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from .core import Core, _id, _linked, _checkpoint_uses_git, git, read_file_bytes, validate_relative_path
from .store import GovernanceError, now
from .worker_contracts import COLLECTIONS, validate_record
from .worker_tools import GOVERNOR_ACTIONS, WORKER_ACTIONS, READ_ACTIONS
from . import worker_storage as index

MAX_RESULT_BYTES = 7000  # Leaves room for the MCP text + structured envelopes.
MEDIA = {'text/markdown', 'text/plain', 'application/json', 'application/octet-stream',
         'image/png', 'image/jpeg', 'image/webp', 'image/svg+xml', 'application/pdf'}


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def fingerprint(value):
    return hashlib.sha256(packed(value)).hexdigest()


def wire_size(value):
    envelope = {'ok': True, 'result': value}
    result = {'content': [{'type': 'text', 'text': packed(envelope).decode('utf-8')}],
              'structuredContent': envelope, 'isError': False}
    return len(json.dumps(result, ensure_ascii=False).encode('utf-8')) + 256


def fail(code, message):
    raise GovernanceError(code, message)


@dataclass(frozen=True)
class Caller:
    binding_id: str
    role_ceiling: str = 'reader'
    project_id: str | None = None
    expected_binding_revision: int | None = None

    def __post_init__(self):
        _id(self.binding_id, 'Binding')
        if self.role_ceiling not in {'reader', 'worker', 'governor'}:
            fail('WORKER_ROLE_INVALID', 'Use reader, worker or governor.')
        if self.expected_binding_revision is not None and (type(self.expected_binding_revision) is not int
                                                          or self.expected_binding_revision < 1):
            fail('WORKER_BINDING_CHANGED', 'Pin an exact positive member revision.')


def allowed_tools(caller):
    if caller is None or caller.role_ceiling == 'governor':
        return GOVERNOR_ACTIONS
    return WORKER_ACTIONS if caller.role_ceiling == 'worker' else READ_ACTIONS


def channel_epoch(store):
    config = store.get('config', 'project')
    return fingerprint({'control': str(store.root.resolve()), 'replica_id': config.get('replica_id'),
                        'restore_id': config.get('recovery_restore_id')})


class WorkerChannel:
    def __init__(self, project, caller=None):
        self.core = Core(project)
        self.store = self.core.store
        self.caller = caller
        self.project_id = self.core.source()['source_id']
        self.actor = caller.binding_id if caller else 'local-governor'
        self.binding = None

    def _epoch(self):
        return channel_epoch(self.store)

    def _auth(self, action):
        if self.caller is None:
            self.binding = {'binding_id': self.actor, 'revision': 0, 'role': 'governor',
                            'read_project_shared': True, 'share_project': True, 'assignments': []}
        else:
            if self.caller.project_id and self.caller.project_id != self.project_id:
                fail('WORKER_PROJECT_CHANGED', 'The endpoint no longer identifies the bound project.')
            binding = self.store.get(COLLECTIONS['binding'], self.actor)
            if not binding or binding['state'] != 'active' or binding['project_id'] != self.project_id:
                fail('WORKER_BINDING_INACTIVE', 'The server binding is unknown or revoked.')
            if self.caller.expected_binding_revision is not None and binding['revision'] != self.caller.expected_binding_revision:
                fail('WORKER_BINDING_CHANGED', 'This invitation no longer has the member revision it was granted.')
            if self.store.get('worker_binding_epochs', self.actor) != {'epoch': self._epoch()}:
                fail('WORKER_REBIND_REQUIRED', 'This restored or relocated replica needs an explicit local member binding.')
            rank = {'reader': 0, 'worker': 1, 'governor': 2}
            effective = min(rank[binding['role']], rank[self.caller.role_ceiling])
            self.binding = {**binding, 'role': ('reader', 'worker', 'governor')[effective]}
        allowed = (GOVERNOR_ACTIONS if self.binding['role'] == 'governor' else
                   WORKER_ACTIONS if self.binding['role'] == 'worker' else READ_ACTIONS)
        if action not in allowed:
            fail('WORKER_ACTION_DENIED', 'This server binding cannot perform that action.')

    def invoke(self, action, args):
        self._auth(action)
        if args.get('mode') == 'execute' and set(args) - {'mode', 'plan_id'}:
            fail('INVALID_ARGUMENT', 'Execute only the exact saved plan; do not supply replacement fields.')
        write = args.get('mode') in {'plan', 'execute'}
        if write:
            with self.store.transaction():
                self._auth(action)  # Fresh scope inside the same transaction as publication.
                if action == 'worker_binding':
                    index.install(self.store)
                result = self._dispatch(action, args)
                self._budget(result)  # Failure rolls back records/events, not just the response.
        else:
            with self.store._connect(readonly=True) as db:
                self.store._local.connection = db
                try:
                    self._auth(action)
                    result = self._dispatch(action, args)
                    self._budget(result)
                finally:
                    self.store._local.connection = None
        return result

    @staticmethod
    def _budget(value):
        if len(packed(value)) > MAX_RESULT_BYTES or wire_size(value) > 16384:
            fail('WORKER_RESPONSE_TOO_LARGE', 'Narrow the page or use an immutable source for large content.')

    def _dispatch(self, action, args):
        if action in {'member_lookup', 'project_history', 'project_overview', 'overview_publish', 'discussion', 'discussion_update', 'turn_read'}:
            from .project_collaboration import ProjectCollaboration
            return getattr(ProjectCollaboration(self), action)(**args)
        if action in {'experience_note', 'experience_feedback', 'experience_query'}:
            from .experience_notes import ExperienceNotes
            return ExperienceNotes(self).invoke(action, **args)
        if action == 'source_share_set':
            from .source_review_set import SourceReviewSet
            return SourceReviewSet(self).invoke(**args)
        if action == 'worker_submit_text':
            from .text_handback import TextHandback
            return TextHandback(self).invoke(**args)
        if action == 'worker_connect':
            from .role_connection import RoleConnection
            return RoleConnection(self).invoke(**args)
        if action == 'worker_exchange':
            from .collaboration_exchange import CollaborationExchange
            return CollaborationExchange(self).invoke(**args)
        if action in {'identify', 'doctor'}:
            from . import __version__
            return {'project_id': self.project_id, 'project_name': self.store.get('config', 'project')['name'],
                    'binding_id': self.actor, 'binding_revision': self.binding['revision'],
                    'effective_role': self.binding['role'], 'toolkit_version': __version__,
                    'channel_version': 1, 'channel_ready': index.ready(self.store),
                    'conditional_experience_contract': 1,
                    'read_only': True, 'effects_executed': False}
        if action in {'status', 'agenda', 'context'}:
            return self.worker_brief(section='handbacks' if action == 'agenda' else 'tasks',
                task_id=args.get('task_id'), limit=min(args.get('limit', 5), 20),
                cursor=args.get('cursor'), previous_fingerprint=args.get('previous_fingerprint'),
                pending_only=action == 'agenda')
        return getattr(self, action)(**args)

    def _apply_worker_exchange(self, payload, guards):
        from .collaboration_exchange import CollaborationExchange
        return CollaborationExchange(self).apply(payload, guards)

    def _apply_overview_publish(self, payload, guards):
        from .project_collaboration import ProjectCollaboration
        return ProjectCollaboration(self).apply_overview(payload, guards)

    def _apply_discussion_update(self, payload, guards):
        from .project_collaboration import ProjectCollaboration
        return ProjectCollaboration(self).apply_discussion(payload, guards)

    def _apply_experience_note(self, payload, guards):
        from .experience_notes import ExperienceNotes
        return ExperienceNotes(self).apply('note', payload, guards)

    def _apply_experience_feedback(self, payload, guards):
        from .experience_notes import ExperienceNotes
        return ExperienceNotes(self).apply('feedback', payload, guards)

    def _apply_source_share_set(self, payload, guards):
        from .source_review_set import SourceReviewSet
        return SourceReviewSet(self).apply(payload, guards)

    def _apply_worker_submit_text(self, payload, guards):
        from .text_handback import TextHandback
        return TextHandback(self).apply(payload, guards)

    def _apply_worker_connect(self, payload, guards):
        from .role_connection import RoleConnection
        return RoleConnection(self).apply(payload, guards)

    def _governor(self):
        if self.binding['role'] != 'governor':
            fail('WORKER_ACTION_DENIED', 'Only the project governor can change this record.')

    def _assignment(self, task_id, workspace_id, action=None):
        task = self.core._task(task_id)
        _id(workspace_id, 'Workspace')
        if self.binding['role'] != 'governor':
            found = next((a for a in self.binding['assignments']
                          if (a['task_id'], a['workspace_id']) == (task_id, workspace_id)), None)
            if not found or (action and action not in found['write_actions']):
                fail('WORKER_SCOPE_DENIED', 'The task/workspace/action is not assigned to this member.')
        mapping = self.store.get('worker_workspaces', workspace_id)
        if not mapping:
            fail('WORKER_WORKSPACE_UNKNOWN', 'A governor must register this workspace.')
        if mapping.get('epoch') != self._epoch():
            fail('WORKER_REBIND_REQUIRED', 'Register a workspace for this replica before using local files.')
        root = Path(mapping['path']).absolute()
        if not root.is_dir() or any(_linked(p) for p in (root, *root.parents)):
            fail('WORKER_WORKSPACE_CHANGED', 'The registered workspace is missing or traverses a link.')
        if (root.stat().st_dev, root.stat().st_ino) != tuple(mapping['identity']):
            fail('WORKER_WORKSPACE_CHANGED', 'The registered directory identity changed.')
        return root, task

    def _task_hash(self, task_id):
        return fingerprint({k: v for k, v in self.core._task(task_id).items()
                            if k not in {'created_at', 'updated_at'}})

    def _record(self, kind, supplied, expected_revision):
        value = validate_record(kind, supplied)
        if value['project_id'] != self.project_id:
            fail('WORKER_PROJECT_CHANGED', 'Record project identity differs from this endpoint.')
        key_field = {'binding': 'binding_id', 'source': 'reference_id', 'handback': 'handback_id',
                     'disposition': 'disposition_id', 'read_receipt': 'receipt_id'}[kind]
        key = value[key_field]
        prior = self.store.get(COLLECTIONS[kind], key)
        actual = prior['revision'] if prior else 0
        if type(expected_revision) is not int or expected_revision != actual or value['revision'] != actual + 1:
            fail('WORKER_REVISION_CONFLICT', 'Read the latest record and propose its next revision.')
        return value, key

    def _save_record(self, kind, key, value):
        self.store.put(COLLECTIONS[kind], key, value)
        self.store.put('worker_versions', kind + ':' + key + ':' + str(value['revision']), value)
        self.store.event('worker_' + kind, {'id': key, 'revision': value['revision'], 'actor': self.actor})

    def _plan(self, action, payload, guards):
        body = {'action': action, 'actor': self.actor, 'project_id': self.project_id,
                'binding_revision': self.binding['revision'], 'epoch': self._epoch(),
                'payload': payload, 'guards': guards}
        pid = 'wp-' + fingerprint(body)
        old = self.store.get('worker_plans', pid)
        if old is None:
            self.store.put('worker_plans', pid, {**body, 'plan_id': pid, 'state': 'planned'})
        return {'plan_id': pid, 'state': old['state'] if old else 'planned', 'action': action,
                'binding_revision': self.binding['revision'], 'effects_executed': False,
                'review': payload}

    def _execute(self, action, plan_id, *, review_set_shares=None):
        config = self.store.get('config', 'project')
        if plan_id in config.get('recovery_inert_plan_ids', []):
            fail('RESTORED_PLAN_INERT', 'Historical plans cannot execute in the restored replica.')
        plan = self.store.get('worker_plans', _id(plan_id, 'Plan'))
        if not plan or plan['actor'] != self.actor or plan['action'] != action or plan['project_id'] != self.project_id:
            fail('WORKER_PLAN_DENIED', 'Use your own plan for this action and project.')
        if plan.get('epoch') != self._epoch():
            fail('WORKER_PLAN_INERT', 'The plan belongs to another replica; prepare a fresh local plan.')
        if plan['state'] == 'completed':
            return {**plan['result'], 'reused': True, 'effects_executed': False}
        if plan['binding_revision'] != self.binding['revision']:
            fail('WORKER_BINDING_CHANGED', 'The assignment changed; prepare a fresh plan.')
        result = getattr(self, '_apply_' + action)(plan['payload'], plan['guards'])
        self._budget(result)
        self.store.put('worker_plans', plan_id, {**plan, 'state': 'completed', 'result': result})
        if action == 'source_share' and result['published'] and result['visibility'] == 'project':
            item = {**result['reference'], 'task_id': plan['payload']['record']['task_id']}
            if review_set_shares is None:
                self.record_project_shares([item])
            else:
                review_set_shares.append(item)
        return result

    def record_project_shares(self, references):
        """One notification fact for a committed publication or atomic review set."""
        if references:
            payload = {'project_id': self.project_id, 'actor': self.actor, 'references': references}
            self.store.event('project_sources_shared', {'event_id': fingerprint(payload), **payload})

    def worker_binding(self, mode, plan_id=None, binding_id=None, expected_revision=None, record=None, workspaces=None):
        self._governor()
        if mode == 'get':
            return self.store.get('worker_bindings', _id(binding_id, 'Binding'))
        if mode == 'execute':
            return self._execute('worker_binding', plan_id)
        value, key = self._record('binding', record, expected_revision)
        self._check_binding_sources(value)
        mappings = []
        for item in workspaces or []:
            _id(item['workspace_id'], 'Workspace')
            root = Path(item['path']).absolute()
            if not root.is_dir() or any(_linked(p) for p in (root, *root.parents)) or root.is_relative_to(self.store.directory):
                fail('WORKER_WORKSPACE_INVALID', 'Use an existing ordinary workspace outside governance metadata.')
            previous = self.store.get('worker_workspaces', item['workspace_id'])
            candidate = {'workspace_id': item['workspace_id'], 'path': str(root),
                         'identity': [root.stat().st_dev, root.stat().st_ino], 'epoch': self._epoch()}
            if previous and previous != candidate:
                fail('WORKER_WORKSPACE_REBIND', 'Register a new workspace identity instead of moving an active mapping.')
            mappings.append(candidate)
        known = {w['workspace_id'] for w in mappings}
        for assignment in value['assignments']:
            self.core._task(assignment['task_id'])
            if assignment['workspace_id'] not in known and not self.store.get('worker_workspaces', assignment['workspace_id']):
                fail('WORKER_WORKSPACE_UNKNOWN', 'Register every assigned workspace explicitly.')
        return self._plan('worker_binding', {'record': value, 'workspaces': mappings}, {'expected': expected_revision})

    def _apply_worker_binding(self, payload, guards):
        value, key = self._record('binding', payload['record'], guards['expected'])
        self._check_binding_sources(value)
        for mapping in payload['workspaces']:
            root = Path(mapping['path'])
            if not root.is_dir() or any(_linked(p) for p in (root, *root.parents)) or list((root.stat().st_dev, root.stat().st_ino)) != mapping['identity']:
                fail('WORKER_WORKSPACE_CHANGED', 'The planned workspace identity changed.')
            prior = self.store.get('worker_workspaces', mapping['workspace_id'])
            if prior and prior != mapping:
                fail('WORKER_WORKSPACE_CHANGED', 'The workspace mapping changed.')
            self.store.put('worker_workspaces', mapping['workspace_id'], mapping)
        for assignment in value['assignments']:
            self.core._task(assignment['task_id'])
        self._save_record('binding', key, value)
        self.store.put('worker_binding_epochs', key, {'epoch': self._epoch()})
        return {'binding_id': key, 'revision': value['revision'], 'effects_executed': True}

    def _check_binding_sources(self, binding):
        if binding['state'] == 'active':
            for line in binding.get('overview_roles', ()):
                if 'task_id' in line:
                    self.core._task(line['task_id'])
            for ref in binding.get('read_references', ()):
                source = self._source(ref)
                current = self.store.get('worker_sources', ref['reference_id'])
                if current['visibility'] != 'project' or source['visibility'] != 'project':
                    fail('WORKER_SOURCE_DENIED', 'Select a version explicitly shared with the project.')
                self._bytes(source)

    def _source(self, reference):
        if set(reference) != {'reference_id', 'revision', 'content_sha256'}:
            fail('WORKER_REFERENCE_INVALID', 'Use the exact versioned source reference.')
        key = _id(reference['reference_id'], 'Reference')
        current = self.store.get('worker_sources', key)
        if not current or current['state'] != 'active':
            fail('WORKER_SOURCE_UNAVAILABLE', 'The source is unknown or revoked.')
        selected = reference in self.binding.get('read_references', ())
        if self.binding['role'] != 'governor' and current['owner_binding_id'] != self.actor and not (
                current['visibility'] == 'project' and (self.binding['read_project_shared'] or selected)):
            fail('WORKER_SOURCE_DENIED', 'The current source policy does not grant this member access.')
        version = self.store.get('worker_versions', 'source:' + key + ':' + str(reference['revision']))
        if not version or version.get('state') != 'active' or version['content_sha256'] != reference['content_sha256']:
            fail('WORKER_SOURCE_VERSION', 'The requested source revision/hash is not registered.')
        if (version['visibility'] != 'project' and self.binding['role'] != 'governor'
                and (selected or current['owner_binding_id'] != self.actor)):
            fail('WORKER_SOURCE_DENIED', 'Only the approved shared version is available.')
        return version

    def _bytes(self, source):
        obj = self.store.directory / 'objects' / source['content_sha256']
        if _linked(obj.parent) or not obj.is_file():
            fail('WORKER_PAYLOAD_MISSING', 'The registered payload is unavailable; no replacement was inferred.')
        data = read_file_bytes(obj)
        if hashlib.sha256(data).hexdigest() != source['content_sha256'] or len(data) != source['size']:
            fail('WORKER_PAYLOAD_CORRUPT', 'The immutable payload failed verification.')
        return data

    def _selected(self, root, path, commit=None):
        selected = validate_relative_path(root, path, allow_missing=bool(commit))
        if commit:
            import re
            if not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', commit):
                fail('WORKER_GIT_IDENTITY', 'Use a complete Git commit identity.')
            if git(root, 'cat-file', '-t', commit).stdout.strip() != b'commit':
                fail('WORKER_GIT_IDENTITY', 'The Git source must name a commit.')
            entry = git(root, 'ls-tree', '-z', commit, '--', path).stdout.rstrip(b'\0')
            if not entry:
                fail('WORKER_SOURCE_UNAVAILABLE', 'The selected path is absent from this commit.')
            meta, actual = entry.split(b'\t', 1)
            mode, kind, oid = meta.decode().split()
            if actual.decode('utf-8') != path or kind != 'blob' or mode not in {'100644', '100755'}:
                fail('WORKER_SOURCE_TYPE', 'Git sources must be exact ordinary files.')
            if int(git(root, 'cat-file', '-s', oid).stdout) > 32 * 1024 * 1024:
                fail('FILE_TOO_LARGE', 'The selected file exceeds the source limit.')
            return git(root, 'cat-file', 'blob', oid).stdout
        data = read_file_bytes(selected)
        # Revalidate the complete path after opening too. This does not claim an
        # OS sandbox against another process with the same filesystem authority.
        validate_relative_path(root, path, allow_missing=False)
        return data

    def source_share(self, mode, plan_id=None, reference_id=None, task_id=None, workspace_id=None,
                     path=None, visibility='self', expected_revision=None, media_type='text/markdown', git_commit=None,
                     revoke=False, display_title=None):
        if mode == 'execute':
            return self._execute('source_share', plan_id)
        prior = self.store.get('worker_sources', _id(reference_id, 'Reference'))
        if mode == 'get':
            if not prior:
                fail('WORKER_SOURCE_UNAVAILABLE', 'Unknown source.')
            return self._source({k: prior[k] for k in ('reference_id', 'revision', 'content_sha256')})
        if prior and prior['owner_binding_id'] != self.actor and self.binding['role'] != 'governor':
            fail('WORKER_SOURCE_DENIED', 'Only the owner or governor may revise this source.')
        if visibility == 'project' and not self.binding['share_project'] and self.binding['role'] != 'governor':
            fail('WORKER_SHARE_DENIED', 'This binding has not been granted project sharing.')
        if revoke:
            if not prior:
                fail('WORKER_SOURCE_UNAVAILABLE', 'Unknown source.')
            value = {**prior, 'revision': prior['revision'] + 1, 'state': 'revoked'}
            value, _ = self._record('source', value, expected_revision)
            return self._plan('source_share', {'record': value, 'revoke': True}, {'expected': expected_revision})
        root, _ = self._assignment(task_id, workspace_id, 'handback')
        data = self._selected(root, path, git_commit)
        if media_type not in MEDIA:
            fail('WORKER_SOURCE_TYPE', 'Unsupported content type.')
        value = {'contract_version': 1, 'project_id': self.project_id, 'revision': (prior['revision'] if prior else 0) + 1,
                 'reference_id': reference_id, 'owner_binding_id': prior['owner_binding_id'] if prior else self.actor,
                 'task_id': task_id, 'visibility': visibility, 'state': 'active',
                 'content_sha256': hashlib.sha256(data).hexdigest(), 'size': len(data), 'media_type': media_type,
                 'origin': {'kind': 'git', 'commit': git_commit, 'path': path} if git_commit else
                           {'kind': 'artifact', 'artifact_id': reference_id, 'artifact_revision': (prior['revision'] if prior else 0) + 1}}
        if display_title is None and prior and prior['visibility'] == visibility and prior['task_id'] == task_id:
            display_title = prior.get('display_title')
        if display_title is not None:
            value['display_title'] = display_title
        value, _ = self._record('source', value, expected_revision)
        return self._plan('source_share', {'record': value, 'workspace_id': workspace_id, 'path': path},
                          {'expected': expected_revision, 'task': self._task_hash(task_id)})

    def _apply_source_share(self, payload, guards):
        value, key = self._record('source', payload['record'], guards['expected'])
        if not payload.get('revoke'):
            root, _ = self._assignment(value['task_id'], payload['workspace_id'], 'handback')
            if self._task_hash(value['task_id']) != guards['task']:
                fail('WORKER_TASK_CHANGED', 'The task changed since this publication was planned.')
            data = self._selected(root, payload['path'], value['origin'].get('commit'))
            if hashlib.sha256(data).hexdigest() != value['content_sha256'] or len(data) != value['size']:
                fail('WORKER_SOURCE_CHANGED', 'The selected content changed; prepare a fresh plan.')
            self.core._snapshot(data)
        self._save_record('source', key, value)
        return {'reference': {k: value[k] for k in ('reference_id', 'revision', 'content_sha256')},
                'state': value['state'], 'visibility': value['visibility'], 'effects_executed': True,
                'published': value['state'] == 'active', 'acquired': False, 'read': False}

    def source_read(self, reference, cursor=None, max_bytes=4096):
        source = self._source(reference)
        data = self._bytes(source)
        is_text = source['media_type'].startswith('text/') or source['media_type'] in {'application/json', 'image/svg+xml'}
        result = {'reference': reference, 'size': len(data), 'media_type': source['media_type'],
                  'read_only': True, 'effects_executed': False, 'read_acknowledged': False}
        if not is_text:
            return {**result, 'binary': True, 'next_step': 'Use source_acquire for a local file and view it with your AI tool.'}
        try:
            data.decode('utf-8')
        except UnicodeDecodeError:
            fail('WORKER_SOURCE_ENCODING', 'This source is not UTF-8; acquire the binary file instead.')
        selection = fingerprint({'actor': self.actor, 'reference': reference})
        start = self._cursor(cursor, selection, selection) if cursor else 0
        if type(start) is not int or not 0 <= start <= len(data):
            fail('WORKER_CURSOR_INVALID', 'Use the exact returned cursor.')
        end = min(len(data), start + max_bytes)
        while end > start:
            try:
                text = data[start:end].decode('utf-8')
                break
            except UnicodeDecodeError as exc:
                if exc.start == 0 and start and data[start] & 0xC0 == 0x80:
                    fail('WORKER_CURSOR_INVALID', 'The cursor must be at a UTF-8 boundary.')
                end -= 1
        else:
            text = ''
        result.update(text=text, offset=start, end=end, complete=end == len(data),
                      next_cursor=self._encode(selection, selection, end) if end < len(data) else None)
        # Quotes/newlines expand in JSON and again in MCP. Keep all returned text
        # within the wire budget; pagination must never silently drop a byte.
        while (len(packed(result)) > MAX_RESULT_BYTES - 512 or wire_size(result) > 16000) and end > start:
            end -= 1
            while end > start and data[end] & 0xC0 == 0x80:
                end -= 1
            result.update(text=data[start:end].decode('utf-8'), end=end, complete=False,
                          next_cursor=self._encode(selection, selection, end))
        return result

    @staticmethod
    def _encode(selection, version, after):
        return base64.urlsafe_b64encode(packed({'s': selection, 'v': version, 'a': after})).decode().rstrip('=')

    @staticmethod
    def _cursor(cursor, selection, version):
        try:
            if len(cursor) > 2048:
                raise ValueError()
            value = json.loads(base64.b64decode(cursor + '=' * (-len(cursor) % 4), altchars=b'-_', validate=True))
            if set(value) != {'s', 'v', 'a'} or value['s'] != selection:
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            fail('WORKER_CURSOR_INVALID', 'Use an unchanged cursor for this selection and binding.')
        if value['v'] != version:
            fail('WORKER_CURSOR_STALE', 'The directory changed; start a fresh page.')
        return value['a']

    def source_acquire(self, mode, plan_id=None, reference=None, task_id=None, workspace_id=None, path=None):
        if mode == 'execute':
            return self._execute('source_acquire', plan_id)
        if mode != 'plan':
            fail('INVALID_ARGUMENT', 'Acquire supports plan and execute.')
        source = self._source(reference)
        root, _ = self._assignment(task_id, workspace_id, 'handback')
        target = validate_relative_path(root, path)
        if not target.parent.is_dir():
            fail('WORKER_DESTINATION_MISSING', 'Create the destination directory in your own workspace first.')
        if target.exists() and hashlib.sha256(read_file_bytes(target)).hexdigest() != source['content_sha256']:
            fail('WORKER_DESTINATION_CONFLICT', 'The destination already contains different user content.')
        return self._plan('source_acquire', {'reference': reference, 'task_id': task_id,
            'workspace_id': workspace_id, 'path': path}, {'task': self._task_hash(task_id)})

    def _apply_source_acquire(self, payload, guards):
        source = self._source(payload['reference'])
        root, _ = self._assignment(payload['task_id'], payload['workspace_id'], 'handback')
        if self._task_hash(payload['task_id']) != guards['task']:
            fail('WORKER_TASK_CHANGED', 'The task changed since acquisition was planned.')
        target = validate_relative_path(root, payload['path'])
        data = self._bytes(source)
        reused = target.exists()
        if reused:
            if read_file_bytes(target) != data:
                fail('WORKER_DESTINATION_CONFLICT', 'The destination changed; no file was overwritten.')
        else:
            # Exclusive creation: a failed receipt can retry by verifying exactly
            # matching bytes. Different or incomplete content is never replaced.
            with target.open('xb') as stream:
                stream.write(data)
                stream.flush()
                import os
                os.fsync(stream.fileno())
        if read_file_bytes(target) != data:
            fail('WORKER_DESTINATION_CHANGED', 'The destination changed before verification.')
        return {'reference': payload['reference'], 'workspace_id': payload['workspace_id'], 'path': payload['path'],
                'acquired': True, 'read': False, 'file_reused': reused, 'effects_executed': True}

    def worker_brief(self, section='overview', limit=5, cursor=None, task_id=None,
                     pending_only=False, previous_fingerprint=None):
        version = index.revision(self.store)
        from . import experience_storage
        experience_version = experience_storage.version(self.store) if section in {'overview', 'tasks'} else None
        shared = self.binding['role'] == 'governor' or self.binding['read_project_shared']
        assignments = self.binding['assignments']
        assigned_tasks = [a['task_id'] for a in assignments]
        if task_id:
            self.core._task(task_id)
            if not shared and task_id not in assigned_tasks:
                fail('WORKER_SCOPE_DENIED', 'The task is not visible to this member.')
        selection = fingerprint({'actor': self.actor, 'section': section, 'task_id': task_id,
                                 'pending': pending_only})
        sharing = None
        if section == 'role' and self.caller is not None and shared and self.binding['role'] in ('worker', 'governor'):
            from .project_collaboration import sharing_state
            sharing = sharing_state(self.store, self._epoch(), self.actor)
        stamp = fingerprint({'project': self.project_id, 'revision': version,
                             'binding': self.binding['revision'], 'selection': selection,
                             'experience_revision': experience_version, **({'conversation_sharing': sharing} if sharing else {})})
        after = self._cursor(cursor, selection, stamp) if cursor else ''
        if not isinstance(after, str):
            fail('WORKER_CURSOR_INVALID', 'This directory uses an identity cursor.')
        result = {'project_id': self.project_id, 'binding_id': self.actor,
                  'binding_revision': self.binding['revision'], 'effective_role': self.binding['role'],
                  'section': section, 'fingerprint': stamp, 'changed': previous_fingerprint != stamp,
                  'read_only': True, 'effects_executed': False, 'read_acknowledged': False,
                  'storage': 'worker_index_v1', 'project_complete': None}
        if section == 'project_map':
            roles = self.binding.get('overview_roles')
            if not roles:
                fail('WORKER_SCOPE_DENIED', 'This binding has no project overview grant.')
            # Only governor-approved labels and current task states cross the boundary.
            # Other paths, task notes, checkpoints and linked project history are separate grants.
            rows = []
            for line in roles:
                entry = {'role': line['role'], 'responsibility': line['responsibility']}
                if 'task_id' in line:
                    entry['state'] = self.core._task(line['task_id'])['state']
                    entry['source'] = 'project_task'
                else:
                    entry.update(state=None, source='separate_project')
                rows.append((line['role'], entry))
            rows.sort(key=lambda item: item[0])
            total = len(rows)
            rows = [(key, entry) for key, entry in rows if key > after][:limit + 1]
            result['project_name'] = self.store.get('config', 'project')['name']
        elif section == 'overview':
            config = self.store.get('config', 'project')
            return {**result, 'project_name': config['name'], 'assignment_count': len(assignments),
                    'experience': experience_storage.pointer(self, task_id),
                    'directory_sections': ['tasks', 'role', 'sources', 'handbacks', 'dispositions', 'read_reports'],
                    'project_reading': ['project_overview', 'project_history', 'discussion', 'turn_read'],
                    'role_card': assignments[:3], 'more_assignments': len(assignments) > 3,
                    'visibility': 'project directory and explicitly shared content' if shared else 'assigned tasks and own content',
                    'coverage': 'Directory only. Read section pages and exact sources; no implied complete history or external project access.'}
        elif section == 'role':
            if sharing is not None:
                result['conversation_sharing'] = sharing
            if 'read_references' in self.binding:
                refs = sorted(self.binding['read_references'], key=lambda item: (item['reference_id'], item['revision']))
                result['source_scope'] = {'mode': 'selected_versions', 'references_fingerprint': fingerprint(refs),
                                          'share_project': self.binding['share_project']}
            rows = sorted([(a['task_id'] + ':' + a['workspace_id'], a) for a in assignments])
            total = len(rows)
            rows = [(k, v) for k, v in rows if k > after][:limit + 1]
        else:
            collection = {'tasks': 'tasks', 'sources': 'worker_sources', 'handbacks': 'worker_handbacks',
                          'dispositions': 'worker_dispositions', 'read_reports': 'worker_reads'}[section]
            where, params = '1', []
            projection = 'value'
            if section == 'tasks':
                projection = "json_object('task_id',key,'title',substr(json_extract(value,'$.title'),1,180),'state',json_extract(value,'$.state'),'workstream',json_extract(value,'$.workstream'),'latest_checkpoint',json_extract(value,'$.latest_checkpoint'),'next_step',substr(json_extract(value,'$.next_step'),1,300))"
                if not shared:
                    where += ' AND key IN (' + ','.join('?' for _ in assigned_tasks) + ')'
                    params.extend(assigned_tasks)
            elif section == 'sources':
                where += " AND json_extract(value,'$.state')='active'"
                if self.binding['role'] != 'governor':
                    where += " AND (json_extract(value,'$.owner_binding_id')=?"
                    params.append(self.actor)
                    if shared:
                        where += " OR json_extract(value,'$.visibility')='project'"
                    where += ')'
            elif section in {'handbacks', 'read_reports'}:
                if not shared:
                    where += " AND json_extract(value,'$.binding_id')=?"
                    params.append(self.actor)
                if section == 'handbacks' and pending_only:
                    where += " AND json_extract(value,'$.state')='submitted' AND NOT EXISTS (SELECT 1 FROM records d WHERE d.collection='worker_dispositions' AND json_extract(d.value,'$.handback_id')=r.key AND json_extract(d.value,'$.handback_revision')=json_extract(r.value,'$.revision') AND json_extract(d.value,'$.verdict') IN ('received','technically_received'))"
            elif section == 'dispositions' and not shared:
                where += " AND EXISTS(SELECT 1 FROM records h WHERE h.collection='worker_handbacks' AND h.key=json_extract(r.value,'$.handback_id') AND json_extract(h.value,'$.binding_id')=?)"
                params.append(self.actor)
            if task_id:
                if section in {'tasks', 'sources', 'handbacks'}:
                    where += " AND json_extract(value,'$.task_id')=?"
                    params.append(task_id)
                elif section == 'dispositions':
                    where += " AND EXISTS(SELECT 1 FROM records h WHERE h.collection='worker_handbacks' AND h.key=json_extract(r.value,'$.handback_id') AND json_extract(h.value,'$.task_id')=?)"
                    params.append(task_id)
                else:
                    where += " AND EXISTS(SELECT 1 FROM records s WHERE s.collection='worker_sources' AND s.key=json_extract(r.value,'$.reference.reference_id') AND json_extract(s.value,'$.task_id')=?)"
                    params.append(task_id)
            total, rows = index.select(self.store, collection, where, params, after, limit, projection)
        items, last = [], after
        result.update(items=items, total=total, returned=0, next_cursor=None, has_more=False)
        for key, value in rows[:limit]:
            if section == 'tasks':
                value['task_fingerprint'] = self._task_hash(value['task_id'])
                value['detail_scope'] = 'compact directory; use shared sources for full original content'
                value['experience'] = experience_storage.pointer(self, value['task_id'])
            # Large record summaries remain retrievable via exact get / source;
            # directory entries are intentionally compact and explicitly labeled.
            if len(packed(value)) > 3500:
                value = {k: v for k, v in value.items() if k not in {'sources', 'summary', 'next_step', 'evidence_refs'}}
                value['details_omitted'] = True
            candidate = {**result, 'items': items + [value]}
            if len(packed(candidate)) > MAX_RESULT_BYTES - 600 or wire_size(candidate) > 15500:
                break
            items.append(value)
            last = key
        more = len(rows) > len(items)
        if rows and not items:
            fail('WORKER_RESPONSE_TOO_LARGE', 'One directory item exceeds the response budget.')
        result.update(returned=len(items), has_more=more, loaded_records=len(rows),
                      next_cursor=self._encode(selection, stamp, last) if more else None)
        return result

    def _own(self, value, field='binding_id'):
        if value[field] != self.actor:
            fail('WORKER_ACTOR_MISMATCH', 'A member may report only its own work and reads.')

    def _sources(self, sources):
        for ref in sources:
            source = self._source(ref)
            self._bytes(source)

    def _visible_handback(self, key):
        value = self.store.get('worker_handbacks', _id(key, 'Handback'))
        if not value:
            fail('WORKER_HANDBACK_UNKNOWN', 'Unknown handback.')
        if value['binding_id'] != self.actor and not self.binding['read_project_shared'] and self.binding['role'] != 'governor':
            fail('WORKER_SCOPE_DENIED', 'This handback is not visible to the member.')
        return value

    def worker_handback(self, mode, plan_id=None, handback_id=None, record=None, expected_revision=None):
        if mode == 'execute':
            return self._execute('worker_handback', plan_id)
        if mode == 'get':
            return self._visible_handback(handback_id)
        value, key = self._record('handback', record, expected_revision)
        self._own(value)
        prior = self.store.get('worker_handbacks', key)
        if prior and (prior['binding_id'], prior['task_id'], prior['workspace_id']) != (self.actor, value['task_id'], value['workspace_id']):
            fail('WORKER_SCOPE_DENIED', 'A handback identity cannot move to another member or assignment.')
        self._assignment(value['task_id'], value['workspace_id'], 'handback')
        if value['basis'] != {'binding_revision': self.binding['revision'], 'task_fingerprint': self._task_hash(value['task_id'])}:
            fail('WORKER_BASIS_CHANGED', 'Read the current role/task card before handing work back.')
        self._sources(value['sources'])
        return self._plan('worker_handback', {'record': value}, {'expected': expected_revision})

    def _apply_worker_handback(self, payload, guards):
        value, key = self._record('handback', payload['record'], guards['expected'])
        self._own(value)
        root, _ = self._assignment(value['task_id'], value['workspace_id'], 'handback')
        if self._task_hash(value['task_id']) != value['basis']['task_fingerprint']:
            fail('WORKER_TASK_CHANGED', 'The task changed before handback; prepare a fresh version.')
        self._sources(value['sources'])
        stage = None
        if value['kind'] == 'code' and value['state'] == 'submitted':
            from .integration import Integration
            engine = Integration(self.store.root)
            engine.store = self.store  # One atomic record transaction and guard.
            if engine._ws(value['workspace_id']) != root.resolve():
                fail('WORKER_WORKSPACE_CHANGED', 'The Git workspace differs from the member mapping.')
            stage = engine.submit(value['task_id'], value['workspace_id'], **value['code'],
                                  stage_id='wh-' + fingerprint([key, value['revision']])[:40])
        self._save_record('handback', key, value)
        return {'handback_id': key, 'revision': value['revision'], 'state': value['state'],
                'stage_id': stage['stage']['stage_id'] if stage else None, 'effects_executed': True,
                'business_accepted': False}

    def worker_disposition(self, mode, plan_id=None, disposition_id=None, record=None, expected_revision=None):
        self._governor()
        if mode == 'execute':
            return self._execute('worker_disposition', plan_id)
        if mode == 'get':
            return self.store.get('worker_dispositions', _id(disposition_id, 'Disposition'))
        value, key = self._record('disposition', record, expected_revision)
        self._own(value, 'actor_binding_id')
        handback = self._visible_handback(value['handback_id'])
        if handback['revision'] != value['handback_revision']:
            fail('WORKER_HANDBACK_CHANGED', 'Disposition must name the current exact handback revision.')
        self._sources(value['sources'])
        # One disposition identity per handback. Revisions preserve history and
        # prevent conflicting parallel dispositions from silently closing work.
        existing, _ = index.select(self.store, 'worker_dispositions',
                                   "json_extract(value,'$.handback_id')=? AND key<>?", (handback['handback_id'], key))
        if existing:
            fail('WORKER_DISPOSITION_EXISTS', 'Revise the existing disposition instead of creating a competing decision.')
        return self._plan('worker_disposition', {'record': value}, {'expected': expected_revision})

    def _apply_worker_disposition(self, payload, guards):
        value, key = self._record('disposition', payload['record'], guards['expected'])
        handback = self._visible_handback(value['handback_id'])
        if handback['revision'] != value['handback_revision']:
            fail('WORKER_HANDBACK_CHANGED', 'A newer handback arrived; the old decision cannot close it.')
        existing, _ = index.select(self.store, 'worker_dispositions',
                                   "json_extract(value,'$.handback_id')=? AND key<>?", (handback['handback_id'], key))
        if existing:
            fail('WORKER_DISPOSITION_EXISTS', 'A disposition already exists; read and revise it.')
        self._sources(value['sources'])
        if value['verdict'] == 'technically_received':
            if handback['kind'] != 'code':
                fail('WORKER_TECHNICAL_RECEIPT_MISSING', 'Document receipt does not imply Git technical reception.')
            stage_id = 'wh-' + fingerprint([handback['handback_id'], handback['revision']])[:40]
            stage = self.store.get('stages', stage_id)
            if not stage or stage.get('status') != 'COMMITTED':
                fail('WORKER_TECHNICAL_RECEIPT_MISSING', 'The original integration engine has not committed this stage.')
        self._save_record('disposition', key, value)
        return {'disposition_id': key, 'revision': value['revision'], 'verdict': value['verdict'],
                'handback_id': handback['handback_id'], 'handback_revision': handback['revision'],
                'business_accepted': False, 'effects_executed': True}

    def worker_read(self, mode, plan_id=None, receipt_id=None, record=None, expected_revision=None):
        if mode == 'execute':
            return self._execute('worker_read', plan_id)
        if mode == 'get':
            value = self.store.get('worker_reads', _id(receipt_id, 'Receipt'))
            if value and value['binding_id'] != self.actor and self.binding['role'] != 'governor':
                fail('WORKER_SCOPE_DENIED', 'Only the author or governor can inspect this receipt directly.')
            return value
        value, key = self._record('read_receipt', record, expected_revision)
        self._own(value)
        prior = self.store.get('worker_reads', key)
        if prior and prior['binding_id'] != self.actor:
            fail('WORKER_SCOPE_DENIED', 'Another member owns this receipt.')
        source = self._source(value['reference'])
        if self.binding['role'] != 'governor' and not any('read_receipt' in a['write_actions'] for a in self.binding['assignments']):
            fail('WORKER_SCOPE_DENIED', 'This member cannot record read reports.')
        self._bytes(source)
        return self._plan('worker_read', {'record': value}, {'expected': expected_revision})

    def _apply_worker_read(self, payload, guards):
        value, key = self._record('read_receipt', payload['record'], guards['expected'])
        self._sources([value['reference']])
        self._save_record('read_receipt', key, value)
        return {'receipt_id': key, 'revision': value['revision'], 'phase': value['phase'],
                'evidence_scope': 'member report; not proof of comprehension or business acceptance', 'effects_executed': True}

    def worker_report(self, mode, plan_id=None, report_id=None, task_id=None, workspace_id=None,
                      kind=None, summary=None, next_step=None, state=None, paths=None):
        if mode == 'execute':
            return self._execute('worker_report', plan_id)
        if mode == 'get':
            value = self.store.get('worker_reports', _id(report_id, 'Report'))
            if value and value['binding_id'] != self.actor and self.binding['role'] != 'governor':
                fail('WORKER_SCOPE_DENIED', 'Another member owns this report.')
            return value
        _id(report_id, 'Report')
        if kind not in {'progress', 'checkpoint'} or not summary or not next_step:
            fail('INVALID_ARGUMENT', 'A report needs kind, summary and next_step.')
        root, _ = self._assignment(task_id, workspace_id, kind)
        if self.store.get('worker_reports', report_id):
            fail('WORKER_REPORT_EXISTS', 'Use the existing report/plan or a new report identity for new progress.')
        selected = []
        if kind == 'checkpoint':
            if not paths:
                fail('INVALID_ARGUMENT', 'Select exact checkpoint files.')
            for path in paths:
                target = validate_relative_path(root, path)
                selected.append({'path': path, 'sha256': hashlib.sha256(read_file_bytes(target)).hexdigest() if target.exists() else None})
        payload = {'report_id': report_id, 'binding_id': self.actor, 'task_id': task_id,
                   'workspace_id': workspace_id, 'kind': kind, 'summary': summary, 'next_step': next_step,
                   'state': state, 'files': selected}
        if len(packed(payload)) > 4096:
            fail('WORKER_RECORD_TOO_LARGE', 'Keep report metadata compact; share the full body separately.')
        return self._plan('worker_report', payload, {'task': self._task_hash(task_id),
                         'git_layers': self._git_layers(root, paths) if kind == 'checkpoint' else None})

    @staticmethod
    def _git_layers(root, paths):
        if not _checkpoint_uses_git(root):
            return None
        return {'head': git(root, 'rev-parse', '--verify', 'HEAD', check=False).stdout.decode().strip(),
                'selected_index_sha256': hashlib.sha256(git(root, 'ls-files', '--stage', '-z', '--', *paths).stdout).hexdigest()}

    def _apply_worker_report(self, payload, guards):
        root, task = self._assignment(payload['task_id'], payload['workspace_id'], payload['kind'])
        if self._task_hash(task['task_id']) != guards['task'] or self.store.get('worker_reports', payload['report_id']):
            fail('WORKER_TASK_CHANGED', 'The task/report changed since planning.')
        checkpoint_id = None
        if payload['kind'] == 'checkpoint':
            if self._git_layers(root, [f['path'] for f in payload['files']]) != guards['git_layers']:
                fail('WORKER_SOURCE_CHANGED', 'Selected Git layers changed since checkpoint planning.')
            for item in payload['files']:
                path = validate_relative_path(root, item['path'])
                current = hashlib.sha256(read_file_bytes(path)).hexdigest() if path.exists() else None
                if current != item['sha256']:
                    fail('WORKER_SOURCE_CHANGED', 'A checkpoint source changed since planning.')
            checkpoint = self.core.checkpoint(task['task_id'], str(root), [f['path'] for f in payload['files']],
                                               payload['next_step'], decision=payload['summary'], paused=payload['state'] == 'paused')
            checkpoint_id = checkpoint['checkpoint_id']
        else:
            task.update(next_step=payload['next_step'], updated_at=now())
            if payload['state']:
                task['state'] = payload['state']
            self.store.put('tasks', task['task_id'], task)
        record = {**payload, 'checkpoint_id': checkpoint_id, 'created_at': now()}
        self.store.put('worker_reports', payload['report_id'], record)
        self.store.event('worker_progress', {'report_id': payload['report_id'], 'actor': self.actor, 'task_id': task['task_id']})
        return {'report_id': payload['report_id'], 'checkpoint_id': checkpoint_id,
                'effects_executed': True, 'delivery': False}
