"""Device-scoped WorkBuddy handoff into the usual consent and recent-turn records."""
import re
import secrets

from .agy_turns import visible_body
from .conversation_capture import Capture
from .store import now
from .worker_channel import Caller, fail, fingerprint


PROTOCOL = 'taskcarry.workbuddy.visible-turns.v1'
FIELDS = {
    'register': set(), 'status': set(), 'begin': {'request_id'},
    'complete': {'request_id', 'generation', 'ticket', 'user', 'assistant'},
}


def device_request(invitation, body):
    """Identity, task, workspace and grant version come only from the authenticated service."""
    if not isinstance(body, dict) or not isinstance(body.get('action'), str):
        fail('INVALID_ARGUMENT', 'Invalid device request.')
    action = body['action']
    if action not in FIELDS or set(body) != {'action', 'session'} | FIELDS[action]:
        fail('INVALID_ARGUMENT', 'Unexpected device fields.')
    session = body['session']
    if not isinstance(session, str) or not re.fullmatch('[a-f0-9]{64}', session):
        fail('INVALID_ARGUMENT', 'Expected a scoped session fingerprint.')
    if 'request_id' in body and (not isinstance(body['request_id'], str)
                                 or not re.fullmatch('[a-f0-9]{32,64}', body['request_id'])):
        fail('INVALID_ARGUMENT', 'Expected a turn identifier.')
    caller = Caller(invitation.binding_id, 'worker', invitation.project_id, invitation.binding_revision)
    capture = Capture(invitation.control, caller=caller)
    channel, store = capture.channel, capture.store
    cid = 'wb-' + fingerprint([invitation.project_id, caller.binding_id, invitation.binding_revision, session])
    context = store._connect(readonly=True) if action == 'status' else store.transaction()
    with context:
        channel._auth('discussion_update')
        if not (channel.binding['read_project_shared'] and channel.binding['share_project']
                and 'source_scope' not in channel.binding and invitation.access_active()):
            fail('CAPTURE_SCOPE', 'This member cannot share a project conversation.')
        channel._assignment(invitation.task_id, invitation.workspace_id, 'progress')
        s = store.get('capture_sessions', cid)
        if s is None and action == 'register':
            s = capture.new_session(cid, 'workbuddy-remote', caller.binding_id,
                                    invitation.task_id, invitation.workspace_id)
            s.update(binding_revision=invitation.binding_revision, coverage='sharing_off')
            store.put('capture_sessions', cid, s)
        if (not s or s.get('provider') != 'workbuddy-remote' or s.get('binding_revision') != invitation.binding_revision
                or s['epoch'] != channel._epoch() or s['owner'] != caller.binding_id
                or s['task_id'] != invitation.task_id or s['workspace_id'] != invitation.workspace_id):
            fail('CAPTURE_UNAVAILABLE', 'Register the selected conversation on this device.')
        result = dict(conversation_id=cid, state=s['state'], generation=s['generation'])
        if action in {'register', 'status'}:
            return result
        if s['state'] != 'active':
            return {**result, 'accepted': False}
        request_id = body['request_id']
        pending = s.get('remote_pending') or {}
        if action == 'begin':
            if pending.get('request_id') != request_id:
                pending = {'request_id': request_id, 'ticket': secrets.token_hex(24)}
                s['remote_pending'] = pending
                store.put('capture_sessions', cid, s)
            return {**result, 'ticket': pending['ticket']}

        if type(body['generation']) is not int or body['generation'] != s['generation']:
            return {**result, 'accepted': False}
        ticket = body['ticket']
        if not isinstance(ticket, str) or not re.fullmatch('[a-f0-9]{48}', ticket):
            fail('INVALID_ARGUMENT', 'Invalid turn receipt.')
        prior = s.get('remote_receipt') or {}
        grant = {'request_id': request_id, 'ticket': ticket}
        if pending != grant and prior.get('grant') != grant:
            return {**result, 'accepted': False}
        question, q_gap = visible_body(body['user'])
        final, a_gap = visible_body(body['assistant'])
        if question is None or final is None:
            fail('INVALID_ARGUMENT', 'Provide a complete visible question and final reply.')
        turn = {'turn_id': 'turn-' + request_id, 'user': question, 'assistant': final,
                'omissions': q_gap or a_gap}
        digest = fingerprint(turn)
        if prior.get('grant') == grant:
            return {**result, 'accepted': prior['sha256'] == digest, 'sha256': prior['sha256']}
        capture.save_turn(s, None, turn)
        s.pop('remote_pending', None)
        s.update(remote_receipt={'grant': grant, 'sha256': digest},
                 updated_at=now(), coverage='visible_pair')
        store.put('capture_sessions', cid, s)
        return {**result, 'accepted': True, 'sha256': digest}
