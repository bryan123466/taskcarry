"""Share a member's Markdown and submit its exact source for review atomically."""
import hashlib

from .core import _id
from .worker_channel import fail
from .worker_contracts import valid_display_name


MAX_TEXT_BYTES = 12 * 1024


class TextHandback:
    def __init__(self, channel):
        self.channel = channel

    def _check(self, payload, expected, *, allow_replay=False):
        ch = self.channel
        task, workspace = payload['task_id'], payload['workspace_id']
        ch._assignment(task, workspace, 'handback')
        if not ch.binding['share_project']:
            fail('WORKER_SHARE_DENIED', 'This member cannot share drafts with the project.')
        if payload['basis'] != {'binding_revision': ch.binding['revision'], 'task_fingerprint': ch._task_hash(task)}:
            fail('WORKER_BASIS_CHANGED', 'Read the current assignment before submitting.')
        ref = payload['reference']
        old = ch.store.get('worker_sources', ref['reference_id'])
        prior = ch.store.get('worker_handbacks', payload['handback_id'])
        if old and (old['owner_binding_id'] != ch.actor or old['task_id'] != task or old['state'] != 'active'):
            fail('WORKER_SOURCE_DENIED', 'The selected draft slot is unavailable.')
        if prior and (prior['binding_id'], prior['task_id'], prior['workspace_id']) != (ch.actor, task, workspace):
            fail('WORKER_SCOPE_DENIED', 'This handback belongs to another assignment.')
        if bool(old) != bool(prior):
            fail('WORKER_REVISION_CONFLICT', 'Select a new slot or review the existing source and handback.')
        if old:
            live_ref = {k: old[k] for k in ('reference_id', 'revision', 'content_sha256')}
            if (prior['kind'] != 'document' or prior['state'] != 'submitted' or prior['sources'] != [live_ref]
                    or prior['revision'] != old['revision']):
                fail('WORKER_REVISION_CONFLICT', 'The current source and handback no longer form this draft.')
            if allow_replay and ref == live_ref and prior['basis'] == payload['basis']:
                return True
        if (old['revision'] if old else 0) != expected:
            fail('WORKER_REVISION_CONFLICT', 'Read the latest draft revision before resubmitting.')
        return False

    def invoke(self, mode, plan_id=None, task_id=None, workspace_id=None, reference_id=None, handback_id=None,
               expected_revision=None, basis=None, text=None, display_title=None):
        if mode == 'execute':
            return self.channel._execute('worker_submit_text', plan_id)
        if type(expected_revision) is not int or expected_revision < 0:
            fail('INVALID_ARGUMENT', 'Provide the current revision, or zero for a new draft.')
        if not isinstance(text, str) or not text.strip() or '\x00' in text:
            fail('INVALID_ARGUMENT', 'Provide nonempty Markdown text without NUL.')
        try:
            data = text.encode('utf-8')
        except UnicodeEncodeError:
            fail('INVALID_ARGUMENT', 'The draft must be valid UTF-8.')
        if len(data) > MAX_TEXT_BYTES:
            fail('FILE_TOO_LARGE', 'The UTF-8 draft exceeds the 12 KiB limit.')
        ref = {'reference_id': _id(reference_id, 'Reference'), 'revision': expected_revision + 1,
               'content_sha256': hashlib.sha256(data).hexdigest()}
        payload = {'task_id': _id(task_id, 'Task'), 'workspace_id': _id(workspace_id, 'Workspace'),
                   'handback_id': _id(handback_id, 'Handback'), 'reference': ref,
                   'size': len(data), 'basis': basis}
        if display_title is not None:
            if not valid_display_name(display_title):
                fail('INVALID_ARGUMENT', 'Use one short, printable title suitable for a group notification.')
            payload['display_title'] = display_title
        replay = self._check(payload, expected_revision, allow_replay=True)
        # Plans retain private immutable bytes. Publication, the review queue and the
        # notification event become visible together only when the plan executes.
        self.channel.core._snapshot(data)
        plan = self.channel._plan('worker_submit_text', payload, {'expected': expected_revision})
        if replay and plan['state'] != 'completed':
            fail('WORKER_REVISION_CONFLICT', 'This revision was created by a different operation.')
        return plan

    def apply(self, payload, guards):
        ch = self.channel
        expected = guards['expected']
        self._check(payload, expected)
        ref = payload['reference']
        base = {'contract_version': 1, 'project_id': ch.project_id, 'revision': ref['revision'],
                'task_id': payload['task_id']}
        prior = ch.store.get('worker_sources', ref['reference_id']) if expected else None
        title = payload.get('display_title') or (prior.get('display_title') if prior and prior['visibility'] == 'project' else None)
        source_fields = {'display_title': title} if title else {}
        source, source_id = ch._record('source', {**base, **ref, **source_fields, 'owner_binding_id': ch.actor,
            'visibility': 'project', 'state': 'active', 'media_type': 'text/markdown', 'size': payload['size'],
            'origin': {'kind': 'artifact', 'artifact_id': ref['reference_id'], 'artifact_revision': ref['revision']}}, expected)
        ch._bytes(source)
        ch._save_record('source', source_id, source)
        handback = {**base, 'handback_id': payload['handback_id'], 'binding_id': ch.actor,
                    'workspace_id': payload['workspace_id'], 'kind': 'document', 'state': 'submitted',
                    'summary': 'Submitted Markdown for project review.', 'next_step': 'Governor review.',
                    'basis': payload['basis'], 'sources': [ref]}
        plan = ch.worker_handback('plan', record=handback, expected_revision=expected)
        result = ch._execute('worker_handback', plan['plan_id'])
        ch.record_project_shares([{**ref, 'task_id': payload['task_id']}])
        return {**result, 'reference': ref, 'size': payload['size'], 'visibility': 'project'}
