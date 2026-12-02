"""Governor-mediated Git exchange using the same versioned worker records."""
from __future__ import annotations

from pathlib import Path

from .core import _id, read_file_bytes, validate_relative_path
from .exchange_packets import build, inspect, sha, require, git_source, read_git, MAX_PACKET
from .setup import atomic_write
from .store import now, GovernanceError
from .worker_channel import Caller, WorkerChannel, fingerprint
from .worker_contracts import COLLECTIONS, validate_record
from . import worker_storage as index


class CollaborationExchange:
    def __init__(self, channel):
        self.channel = channel
        self.store = channel.store

    def member(self, binding_id):
        member = WorkerChannel(self.channel.core.root, Caller(binding_id, 'worker', self.channel.project_id))
        member.core.store = member.store = self.store
        member._auth('worker_brief')
        require(member.binding['role'] == 'worker', 'Exchange invites require an active worker binding.')
        return member

    def invitation(self, key):
        value = self.store.get('worker_exchange_invitations', _id(key, 'Invitation'))
        require(value and value['state'] == 'active', 'Invitation is absent or revoked.', 'EXCHANGE_INVITATION_INACTIVE')
        require(value['epoch'] == self.channel._epoch(), 'Restored invitations require local re-approval.', 'EXCHANGE_REBIND_REQUIRED')
        self.member(value['binding_id'])
        return value

    def invoke(self, mode, operation=None, plan_id=None, invitation_id=None, binding_id=None,
               expected_revision=None, repository=None, remote=None, input_ref=None,
               packet_path=None, output_path=None, references=None, commit=None, revoke=False,
               experience_references=None):
        self.channel._governor()
        if mode == 'execute':
            return self.channel._execute('worker_exchange', plan_id)
        if mode == 'get':
            if plan_id:
                return self.export_status(plan_id)
            value = self.invitation(invitation_id)
            return {k: v for k, v in value.items() if k not in {'source', 'epoch'}}
        if operation == 'invite':
            key = _id(invitation_id, 'Invitation')
            previous = self.store.get('worker_exchange_invitations', key)
            require(type(expected_revision) is int and expected_revision == (previous['revision'] if previous else 0),
                    'Read the invitation revision before updating it.', 'EXCHANGE_REVISION_CONFLICT')
            if revoke:
                require(previous is not None, 'Cannot revoke an unknown invitation.')
                value = {**previous, 'revision': previous['revision'] + 1, 'state': 'revoked'}
            else:
                member = self.member(binding_id)
                source = git_source(repository, remote, input_ref, packet_path)
                value = {'invitation_id': key, 'revision': expected_revision + 1, 'state': 'active',
                         'project_id': self.channel.project_id, 'binding_id': member.actor,
                         'source': source, 'epoch': self.channel._epoch()}
            return self.channel._plan('worker_exchange', {'operation': operation, 'invitation': value},
                                      {'expected': expected_revision})
        invitation = self.invitation(invitation_id)
        member = self.member(invitation['binding_id'])
        guards = {'invitation': fingerprint(invitation), 'member_revision': member.binding['revision']}
        if operation == 'export':
            require(isinstance(references, list) and 1 <= len(references) <= 64,
                    'Select the exact shared sources for this view.')
            require(len({r['reference_id'] for r in references}) == len(references), 'Duplicate selected sources.')
            objects, sources = {}, []
            for reference in references:
                record = member._source(reference)
                objects[record['content_sha256']] = member._bytes(record)
                sources.append(record)
            sections = {}
            for section in ('tasks', 'role', 'handbacks', 'dispositions'):
                items, cursor = [], None
                while True:
                    page = member.worker_brief(section=section, limit=20, cursor=cursor)
                    items.extend(page['items'])
                    require(len(items) <= 256, 'Export a smaller project directory.')
                    cursor = page['next_cursor']
                    if not cursor:
                        break
                sections[section] = items
            body = {'kind': 'view', 'project_id': member.project_id, 'binding_id': member.actor,
                    'invitation_id': invitation_id, 'invitation_revision': invitation['revision'],
                    'binding': member.binding, 'overview': member.worker_brief(), 'sections': sections,
                    'sources': sources, 'created_at': now(), 'coverage': 'Selected shared sources and compact directory; last-known off-line view.'}
            if experience_references is not None:
                from .experience_exchange import export_selected
                body['experience'] = export_selected(member, experience_references, sources, objects)
                from .experience_storage import version
                guards['experience_revision'] = version(self.store)
            body['view_id'] = fingerprint(body)
            data = build(body, objects)
            destination = validate_relative_path(Path(invitation['source']['repository']), output_path)
            require(destination.parent.is_dir(), 'Create the chosen output parent before planning.')
            before = sha(read_file_bytes(destination, max_bytes=MAX_PACKET)) if destination.exists() else None
            packet = self.channel.core._snapshot(data)
            packet_hash = packet['sha256']
            require(packet_hash == sha(data), 'Packet snapshot mismatch.')
            return self.channel._plan('worker_exchange', {'operation': operation, 'invitation_id': invitation_id,
                'view_id': body['view_id'], 'packet_sha256': packet_hash, 'packet': packet,
                'output_repository': invitation['source']['repository'], 'output_path': output_path},
                {**guards, 'before': before, 'index_revision': index.revision(self.store)})
        require(operation == 'import', 'Use invite, export or import.')
        data, origin = read_git(invitation['source'], commit)
        body, objects = inspect(data)
        self._check_reply(invitation, body, objects)
        packet = self.channel.core._snapshot(data)
        packet_hash = packet['sha256']
        return self.channel._plan('worker_exchange', {'operation': operation, 'invitation_id': invitation_id,
            'packet_sha256': packet_hash, 'packet': packet, 'origin': origin}, guards)

    def export_status(self, plan_id):
        """Recover the real file/registration split using the durable frozen plan."""
        plan = self.store.get('worker_plans', _id(plan_id, 'Plan'))
        require(plan and plan['actor'] == self.channel.actor and plan['project_id'] == self.channel.project_id
                and plan['action'] == 'worker_exchange' and plan['payload'].get('operation') == 'export',
                'Read your own export plan.', 'WORKER_PLAN_DENIED')
        payload, guards = plan['payload'], plan['guards']
        require(payload.get('output_repository'), 'This older export plan has no fixed output location.', 'EXCHANGE_RECOVERY_PROOF_MISSING')
        destination = validate_relative_path(Path(payload['output_repository']), payload['output_path'])
        actual = sha(read_file_bytes(destination, max_bytes=MAX_PACKET)) if destination.exists() else None
        registered = self.store.get('worker_exchange_views', payload['view_id'])
        registered = bool(registered and registered['epoch'] == self.channel._epoch()
                          and registered['packet_sha256'] == payload['packet_sha256'])
        matches = actual == payload['packet_sha256']
        state = ('registered' if registered else 'file_only_unregistered') if matches else (
            'not_written' if actual == guards['before'] else 'output_changed')
        invitation = self.store.get('worker_exchange_invitations', payload['invitation_id'])
        member = self.store.get('worker_bindings', invitation['binding_id']) if invitation else None
        resumable = (plan['state'] == 'planned' and plan.get('epoch') == self.channel._epoch()
                     and plan['binding_revision'] == self.channel.binding['revision']
                     and fingerprint(invitation) == guards['invitation']
                     and member and member['revision'] == guards['member_revision']
                     and index.revision(self.store) == guards['index_revision']
                     and state != 'output_changed')
        if 'experience_revision' in guards:
            from .experience_storage import version
            resumable = resumable and version(self.store) == guards['experience_revision']
        authorized = False
        if matches and registered:
            try:
                invitation = self.invitation(payload['invitation_id'])
                member = self.member(invitation['binding_id'])
                require(fingerprint(invitation) == guards['invitation']
                        and member.binding['revision'] == guards['member_revision'],
                        'The current recipient no longer matches this export.', 'EXCHANGE_SCOPE_CHANGED')
                data = read_file_bytes(destination, max_bytes=MAX_PACKET)
                body, _ = inspect(data, payload['packet_sha256'])
                for source in body['sources']:
                    member._source({k: source[k] for k in ('reference_id', 'revision', 'content_sha256')})
                if 'experience' in body:
                    from .experience_notes import ExperienceNotes
                    engine = ExperienceNotes(member)
                    for note in body['experience']['notes'] + body['experience']['current_notes']:
                        engine.note(note['experience_id'], note['revision'])
                    for feedback in body['experience']['feedback']:
                        engine.feedback_record(feedback['feedback_id'], feedback['revision'])
                authorized = True
            except GovernanceError:
                pass
        return {'plan_id': plan_id, 'state': state, 'plan_state': plan['state'],
                'packet_sha256': payload['packet_sha256'], 'output_sha256': actual,
                'view_registered': registered, 'recipient_authorized_now': authorized,
                'ready_for_git_publication': matches and registered and authorized,
                'can_resume_same_plan': bool(resumable), 'read_only': True, 'effects_executed': False,
                'next_step': 'Resume only if can_resume_same_plan; otherwise review a fresh export plan. Preserve later output edits.'}

    def apply(self, payload, guards):
        operation = payload['operation']
        if operation == 'invite':
            value = payload['invitation']; key = value['invitation_id']
            previous = self.store.get('worker_exchange_invitations', key)
            require((previous['revision'] if previous else 0) == guards['expected'],
                    'Invitation changed before execution.', 'EXCHANGE_REVISION_CONFLICT')
            if value['state'] == 'active':
                self.member(value['binding_id'])
                source = value['source']
                require(git_source(source['repository'], source['remote'], source['ref'], source['path']) == source,
                        'Invited source changed.', 'EXCHANGE_SOURCE_CHANGED')
            self.store.put('worker_exchange_invitations', key, value)
            self.store.event('worker_exchange_invited', {'invitation_id': key, 'revision': value['revision'], 'state': value['state']})
            return {'invitation_id': key, 'revision': value['revision'], 'state': value['state'], 'effects_executed': True}
        invitation = self.invitation(payload['invitation_id'])
        member = self.member(invitation['binding_id'])
        require(fingerprint(invitation) == guards['invitation'] and member.binding['revision'] == guards['member_revision'],
                'Invitation or member scope changed before execution.', 'EXCHANGE_SCOPE_CHANGED')
        data = read_file_bytes(self.store.directory / 'objects' / payload['packet_sha256'], max_bytes=MAX_PACKET)
        body, objects = inspect(data, payload['packet_sha256'])
        if operation == 'export':
            require(index.revision(self.store) == guards['index_revision'], 'Project view changed; prepare a new export.', 'EXCHANGE_VIEW_CHANGED')
            if 'experience' in body:
                from .experience_storage import version
                require(version(self.store) == guards['experience_revision'], 'Experience changed; prepare a new export.', 'EXCHANGE_VIEW_CHANGED')
            for source in body['sources']:
                member._source({k: source[k] for k in ('reference_id', 'revision', 'content_sha256')})
            destination = validate_relative_path(Path(invitation['source']['repository']), payload['output_path'])
            current = sha(read_file_bytes(destination, max_bytes=MAX_PACKET)) if destination.exists() else None
            require(current in {guards['before'], payload['packet_sha256']}, 'Preserve later output edits.', 'EXCHANGE_OUTPUT_CHANGED')
            if current != payload['packet_sha256']:
                atomic_write(destination, data)
            require(sha(read_file_bytes(destination, max_bytes=MAX_PACKET)) == payload['packet_sha256'], 'Output verification failed.')
            self.store.put('worker_exchange_views', body['view_id'], {'body': body, 'epoch': self.channel._epoch(),
                           'packet_sha256': payload['packet_sha256'], 'packet': payload['packet']})
            self.store.event('worker_exchange_exported', {'view_id': body['view_id'], 'packet_sha256': payload['packet_sha256']})
            return {'view_id': body['view_id'], 'packet_sha256': payload['packet_sha256'], 'output_path': str(destination),
                    'effects_executed': True, 'git_published': False, 'read': False}
        actual, origin = read_git(invitation['source'], payload['origin']['commit'])
        require(sha(actual) == payload['packet_sha256'], 'Selected Git packet changed.')
        self._check_reply(invitation, body, objects)
        previous = self.store.get('worker_exchange_imports', payload['packet_sha256'])
        if previous:
            return {**previous, 'reused': True, 'effects_executed': False}
        result = self._import(member, body, objects)
        receipt = {'packet_sha256': payload['packet_sha256'], 'binding_id': member.actor, 'view_id': body['view_id'],
                   'origin': origin, 'packet': payload['packet'], **result, 'effects_executed': True, 'business_accepted': False,
                   'provenance': 'Governor-approved pinned Git source; packet author text is not individual authentication.'}
        self.store.put('worker_exchange_imports', payload['packet_sha256'], receipt)
        self.store.event('worker_exchange_imported', {'packet_sha256': payload['packet_sha256'], 'binding_id': member.actor})
        return receipt

    def _check_reply(self, invitation, body, objects):
        fields = {'kind', 'project_id', 'binding_id', 'invitation_id', 'invitation_revision',
                  'view_id', 'sources', 'handbacks', 'reads', 'preservations'}
        require(set(body) in (fields, fields | {'experience_feedback'}), 'Unknown reply fields.')
        require(body['kind'] == 'reply' and body['project_id'] == invitation['project_id']
                and body['binding_id'] == invitation['binding_id']
                and body['invitation_id'] == invitation['invitation_id']
                and body['invitation_revision'] == invitation['revision'], 'Packet is not for this invitation.', 'EXCHANGE_MEMBER_MISMATCH')
        view = self.store.get('worker_exchange_views', _id(body['view_id'], 'View'))
        require(view and view['epoch'] == self.channel._epoch() and view['body']['binding_id'] == body['binding_id']
                and view['body']['invitation_id'] == body['invitation_id']
                and view['body']['project_id'] == body['project_id']
                and view['body']['invitation_revision'] == body['invitation_revision'],
                'Unknown, superseded or inert input view.', 'EXCHANGE_VIEW_UNKNOWN')
        if 'experience_feedback' in body:
            from .experience_exchange import validate_reply
            validate_reply(view['body'], body['experience_feedback'])
        for key in ('sources', 'handbacks', 'reads', 'preservations'):
            require(isinstance(body[key], list) and len(body[key]) <= 64, 'Reply lists must be bounded.')
        for entry in body['sources']:
            require(set(entry) == {'record', 'workspace_id'}, 'Invalid source entry.')
            source = validate_record('source', entry['record'])
            require(source['state'] == 'active' and source['content_sha256'] in objects
                    and len(objects[source['content_sha256']]) == source['size'], 'Source bytes are missing or differ.')
        return view['body']

    def _same(self, kind, value):
        field = {'source': 'reference_id', 'handback': 'handback_id', 'read_receipt': 'receipt_id'}[kind]
        key = value[field]
        historical = self.store.get('worker_versions', kind + ':' + key + ':' + str(value['revision']))
        if historical is not None:
            require(historical == value, 'Same record revision has different contents.', 'EXCHANGE_RECORD_CONFLICT')
            return True
        return False

    def _import(self, member, body, objects):
        view = self.store.get('worker_exchange_views', body['view_id'])['body']
        require(member.binding['revision'] == view['binding']['revision'], 'Refresh the changed member assignment.', 'EXCHANGE_SCOPE_CHANGED')
        tasks = {item['task_id']: item for item in view['sections']['tasks']}
        counts = {'sources': 0, 'handbacks': 0, 'reads': 0, 'preservations': 0, 'reused_records': 0}
        for entry in body['sources']:
            value = validate_record('source', entry['record']); key = value['reference_id']
            require(value['owner_binding_id'] == member.actor, 'A reply cannot publish for another member.', 'WORKER_ACTOR_MISMATCH')
            member._assignment(value['task_id'], entry['workspace_id'], 'handback')
            require(value['visibility'] != 'project' or member.binding['share_project'], 'Project sharing is not granted.')
            prior = self.store.get('worker_sources', key)
            require(not prior or prior['owner_binding_id'] == member.actor and prior['task_id'] == value['task_id'],
                    'A source identity belongs to another member/task.', 'WORKER_SOURCE_DENIED')
            if self._same('source', value):
                counts['reused_records'] += 1; continue
            require(value['task_id'] in tasks and member._task_hash(value['task_id']) == tasks[value['task_id']]['task_fingerprint'],
                    'The assigned task changed; refresh and review the reply.', 'WORKER_TASK_CHANGED')
            member._record('source', value, value['revision'] - 1)
            member.core._snapshot(objects[value['content_sha256']])
            member._save_record('source', key, value); counts['sources'] += 1
        for field, kind, action in [('handbacks', 'handback', 'worker_handback'), ('reads', 'read_receipt', 'worker_read')]:
            for record in body[field]:
                value = validate_record(kind, record)
                member._own(value)
                if self._same(kind, value):
                    counts['reused_records'] += 1; continue
                plan = getattr(member, action)(mode='plan', record=value, expected_revision=value['revision'] - 1)
                member._execute(action, plan['plan_id']); counts[field] += 1
        if 'experience_feedback' in body:
            from .experience_notes import ExperienceNotes
            from .experience_contracts import validate_record as validate_experience
            engine = ExperienceNotes(member)
            counts['experience_feedback'] = 0
            for supplied in body['experience_feedback']:
                value = validate_experience('feedback', supplied)
                old = self.store.get('experience_feedback_versions', engine.version_key(value['feedback_id'], value['revision']))
                if old is not None:
                    require(old == value, 'Same feedback revision differs.', 'EXCHANGE_RECORD_CONFLICT')
                    counts['reused_records'] += 1
                    continue
                plan = member.invoke('experience_feedback', {'mode': 'plan', 'record': value, 'expected_revision': value['revision'] - 1})
                member.invoke('experience_feedback', {'mode': 'execute', 'plan_id': plan['plan_id']})
                counts['experience_feedback'] += 1
        from .exchange_endpoint import validate_preservation
        for preservation in body['preservations']:
            validate_preservation(preservation, objects)
            member._assignment(preservation['task_id'], preservation['workspace_id'], 'checkpoint')
            identity = fingerprint([member.actor, body['view_id'], preservation])
            if self.store.get('worker_remote_checkpoints', identity):
                counts['reused_records'] += 1; continue
            for entry in preservation['files']:
                for layer in ('head', 'index', 'worktree'):
                    if entry[layer] is not None:
                        member.core._snapshot(objects[entry[layer]['sha256']])
            self.store.put('worker_remote_checkpoints', identity, {'binding_id': member.actor, 'view_id': body['view_id'],
                           'preservation': preservation, 'delivery': False, 'business_accepted': False})
            counts['preservations'] += 1
        return counts
