"""Selected review sets keep draft lineage and exact independent receipts."""
from unittest.mock import patch

from taskcarry.store import GovernanceError
from taskcarry.worker_channel import Caller
from tests.test_worker_channel import WorkerFixture


class ReviewSetTests(WorkerFixture):
    def share_events(self):
        return [row['payload'] for row in self.core.store.events() if row['kind'] == 'project_sources_shared']

    def test_project_shares_are_ready_to_notify_before_handback(self):
        first = self.share('A draft ready for another worker')
        self.execute('worker_handback', {'record': self.handback(first), 'expected_revision': 0}, self.author)
        self.share('Personal scratch', name='personal', visibility='self')
        second = self.share('A revised draft', revision=2)
        self.execute('source_share', {'reference_id': 'draft', 'revoke': True, 'expected_revision': 2}, self.author)
        events = self.share_events()
        self.assertEqual([[{**ref, 'task_id': 'copy'}] for ref in (first, second)], [e['references'] for e in events])
        self.assertEqual(2, len({e['event_id'] for e in events}))
        self.assertTrue(all(e['actor'] == 'author' for e in events))

    def test_mixed_review_set_notifies_once_and_only_on_commit(self):
        files = self.files(3)
        files[1]['visibility'] = 'self'
        plan = self.plan(files)
        self.assertEqual([], self.share_events())
        (self.a / files[2]['path']).write_bytes(b'Synthetic post-plan change')
        with self.assertRaises(GovernanceError):
            self.apply(plan)
        self.assertEqual([], self.share_events())
        self.files(3)
        single = self.call('source_share', {'mode': 'plan', **files[0]}, self.author)
        self.call('source_share', {'mode': 'execute', 'plan_id': single['plan_id']}, self.author)
        self.apply(plan)
        self.apply(plan)
        refs = [[r['reference_id'] for r in event['references']] for event in self.share_events()]
        self.assertEqual([['image-0'], ['image-2']], refs)

    def files(self, count=15, revision=1):
        result = []
        for i in range(count):
            path = 'image-' + str(i) + '.jpg'
            (self.a / path).write_bytes(('synthetic image %s revision %s' % (i, revision)).encode())
            result.append({'reference_id': 'image-' + str(i), 'path': path, 'task_id': 'copy',
                           'workspace_id': 'author', 'visibility': 'project', 'media_type': 'image/jpeg',
                           'expected_revision': revision - 1})
        return result

    def plan(self, files):
        return self.call('source_share_set', {'mode': 'plan', 'files': files, 'limit': 20}, self.author)

    def apply(self, plan):
        return self.call('source_share_set', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.author)

    def test_fifteen_files_review_pages_and_two_mutation_calls(self):
        plan = self.plan(self.files())
        seen = list(plan['files']); page = plan
        while page['next_cursor']:
            page = self.call('source_share_set', {'mode': 'get', 'plan_id': plan['plan_id'],
                             'cursor': page['next_cursor'], 'limit': 20}, self.author)
            seen.extend(page['files'])
        self.assertEqual(15, len(seen))
        self.assertEqual([], self.call('worker_brief', {'section': 'sources'}, self.designer)['items'])
        result = self.apply(plan)
        self.assertEqual(15, result['file_count'])
        self.assertEqual([15], [len(event['references']) for event in self.share_events()])
        self.assertFalse(result['read'])
        self.assertEqual(15, self.call('worker_brief', {'section': 'sources'}, self.designer)['total'])
        before = self.core.store.events()
        self.assertTrue(self.apply(plan)['reused'])
        self.assertEqual(before, self.core.store.events())

    def test_last_file_changed_publishes_none_and_retry_is_exact(self):
        files = self.files(3); plan = self.plan(files)
        original = (self.a / files[-1]['path']).read_bytes()
        (self.a / files[-1]['path']).write_bytes(b'Later user work')
        with self.assertRaises(GovernanceError) as caught:
            self.apply(plan)
        self.assertEqual('WORKER_SOURCE_CHANGED', caught.exception.code)
        self.assertEqual(0, self.call('worker_brief', {'section': 'sources'}, self.designer)['total'])
        (self.a / files[-1]['path']).write_bytes(original)
        self.assertTrue(self.apply(plan)['published'])

    def test_new_source_revision_keeps_received_old_handback(self):
        self.apply(self.plan(self.files(1)))
        old = self.call('worker_brief', {'section': 'sources'}, self.author)['items'][0]
        old_ref = {k: old[k] for k in ('reference_id', 'revision', 'content_sha256')}
        old_handback = self.handback(old_ref)
        self.execute('worker_handback', {'record': old_handback, 'expected_revision': 0}, self.author)
        self.execute('worker_disposition', {'expected_revision': 0, 'record': {**self.base(),
            'disposition_id': 'review', 'actor_binding_id': 'local-governor', 'handback_id': 'copy-v1',
            'handback_revision': 1, 'verdict': 'received', 'summary': 'Review draft received', 'sources': [old_ref]}})
        self.apply(self.plan(self.files(1, revision=2)))
        new = self.call('worker_brief', {'section': 'sources'}, self.designer)['items'][0]
        self.assertEqual(old['reference_id'], new['reference_id'])
        self.assertEqual(2, new['revision'])
        self.assertEqual(1, self.core.store.get('worker_dispositions', 'review')['handback_revision'])
        self.assertEqual(old_handback, self.core.store.get('worker_handbacks', 'copy-v1'))
        # Old exact bytes are still accessible; latest material is a different version.
        target = self.b / 'old.jpg'
        self.execute('source_acquire', {'reference': old_ref, 'task_id': 'art', 'workspace_id': 'designer',
                                      'path': 'old.jpg'}, self.designer)
        self.assertEqual(b'synthetic image 0 revision 1', target.read_bytes())
        new_ref = {k: new[k] for k in ('reference_id', 'revision', 'content_sha256')}
        self.execute('worker_handback', {'record': self.handback(new_ref, 2), 'expected_revision': 1}, self.author)
        self.assertEqual(1, self.call('worker_brief', {'section': 'handbacks', 'pending_only': True})['total'])

    def test_cross_owner_revoked_and_reader_cannot_publish(self):
        files = self.files(1); plan = self.plan(files)
        with self.assertRaises(GovernanceError):
            self.call('source_share_set', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.designer)
        with self.assertRaises(GovernanceError):
            self.call('source_share_set', {'mode': 'plan', 'files': files}, Caller('author', 'reader', self.pid))
        self.bind('author', 'copy', self.a, state='revoked')
        with self.assertRaises(GovernanceError):
            self.apply(plan)

    def test_receipt_failure_rolls_back_and_resumes_same_set(self):
        plan = self.plan(self.files(2))
        from taskcarry.store import Store
        original = Store.put
        def interrupted(store, collection, key, value):
            if collection == 'worker_plans' and key == plan['plan_id'] and value.get('state') == 'completed':
                raise OSError('Synthetic receipt interruption')
            return original(store, collection, key, value)
        with patch.object(Store, 'put', interrupted), self.assertRaises(OSError):
            self.apply(plan)
        self.assertEqual(0, self.call('worker_brief', {'section': 'sources'}, self.designer)['total'])
        self.assertEqual(2, self.apply(plan)['file_count'])
