"""Atomic publication of an explicitly selected review set, with paged plans."""
from .core import _id, read_file_bytes
from .exchange_packets import require, parse, sha
from .worker_channel import packed, fingerprint, WorkerChannel
from .store import GovernanceError


class SourceReviewSet:
    def __init__(self, channel):
        self.channel, self.store = channel, channel.store

    def manifest(self, payload):
        ref = payload['manifest']
        data = read_file_bytes(self.store.directory / 'objects' / ref['sha256'])
        require(sha(data) == ref['sha256'] and len(data) == ref['size'], 'Review set manifest changed.')
        return parse(data)

    def invoke(self, mode, plan_id=None, files=None, limit=5, cursor=None):
        if mode == 'execute':
            return self.channel._execute('source_share_set', plan_id)
        if mode == 'plan':
            require(isinstance(files, list) and 1 <= len(files) <= 64, 'Select between 1 and 64 exact files.')
            require(len({x['reference_id'] for x in files}) == len(files), 'One revision per source in a review set.')
            children = []
            for selection in files:
                # Same ownership, role, revision, bytes and path rules as the
                # single-source operation. No implicit directory expansion.
                child = self.channel.source_share(mode='plan', **selection)
                children.append(child['plan_id'])
            ref = self.channel.core._snapshot(packed(children))
            result = self.channel._plan('source_share_set', {'manifest': ref, 'file_count': len(children)}, {})
            return {**result, **self.page(result['plan_id'], limit, cursor)}
        require(mode == 'get', 'Use plan, get or execute.')
        return self.page(plan_id, limit, cursor)

    def page(self, plan_id, limit, cursor):
        plan = self.store.get('worker_plans', _id(plan_id, 'Plan'))
        require(plan and plan['actor'] == self.channel.actor and plan['action'] == 'source_share_set'
                and plan['project_id'] == self.channel.project_id, 'Use your own review set plan.', 'WORKER_PLAN_DENIED')
        children = self.manifest(plan['payload'])
        stamp = fingerprint(children)
        offset = WorkerChannel._cursor(cursor, plan_id, stamp) if cursor else 0
        require(type(offset) is int and 0 <= offset <= len(children), 'Invalid review set cursor.')
        require(type(limit) is int and 1 <= limit <= 20, 'Use a bounded review page.')
        rows = []
        for key in children[offset:offset + limit]:
            child = self.store.get('worker_plans', key)
            require(child and child['actor'] == self.channel.actor and child['action'] == 'source_share',
                    'Review set member plan is missing.')
            value = child['payload']['record']
            rows.append({k: value[k] for k in ('reference_id', 'revision', 'content_sha256', 'size',
                        'media_type', 'task_id', 'visibility')} | {'path': child['payload']['path'],
                        'workspace_id': child['payload']['workspace_id']})
            if 'display_title' in value:
                rows[-1]['display_title'] = value['display_title']
        while True:
            end = offset + len(rows)
            result = {'plan_id': plan_id, 'state': plan['state'], 'manifest': plan['payload']['manifest'],
                      'files': rows, 'total': len(children), 'returned': len(rows), 'has_more': end < len(children),
                      'next_cursor': WorkerChannel._encode(plan_id, stamp, end) if end < len(children) else None,
                      'effects_executed': False}
            try:
                require(len(packed(result)) <= 6200, 'Narrow the review page.', 'WORKER_RESPONSE_TOO_LARGE')
                self.channel._budget(result)
                return result
            except GovernanceError as exc:
                if exc.code != 'WORKER_RESPONSE_TOO_LARGE' or len(rows) <= 1:
                    raise
                rows.pop()

    def apply(self, payload, guards):
        children = self.manifest(payload)
        # The caller holds one database transaction. If any member has changed,
        # all source records/events roll back; old published versions stay valid.
        shared = []
        for key in children:
            self.channel._execute('source_share', key, review_set_shares=shared)
        self.channel.record_project_shares(shared)
        return {'file_count': len(children), 'manifest': payload['manifest'], 'published': True,
                'effects_executed': True, 'acquired': False, 'read': False, 'business_accepted': False}
