"""Rolling shared turns must leave task lookups and their derived index consistent."""
import json
import sqlite3
from uuid import uuid4

from taskcarry.conversation_capture import Capture
from tests.test_worker_channel import WorkerFixture


class CaptureRetentionIndexTests(WorkerFixture):
    def setUp(self):
        super().setUp()
        self.capture = Capture(self.project, self.root)
        self.cid = str(uuid4())
        session = self.capture.new_session(self.cid, 'codex', 'author', 'copy', 'author')
        session.update(state='active', generation=1)
        self.capture.store.put('capture_sessions', self.cid, session)

    def save_turn(self, number, answer=None):
        store = self.capture.store
        with store.transaction():
            session = store.get('capture_sessions', self.cid)
            self.capture.save_turn(session, None, {
                'turn_id': f'turn-{number}', 'user': f'Question {number}',
                'assistant': answer or f'Answer {number}', 'omissions': False,
            })
            store.put('capture_sessions', self.cid, session)

    def assert_indexed(self):
        for task in ('copy', 'art'):
            self.assertEqual(self.call('context', {'task_id': task})['task']['task_id'], task)
        self.assertEqual(self.call('agenda')['storage']['mode'], 'indexed_current_v1')
        self.assert_capture_rows_projected()

    def assert_capture_rows_projected(self):
        selection = " WHERE collection IN ('capture_turn_index','capture_turn_versions') ORDER BY collection,key"
        with self.core.store._connect(readonly=True) as db:
            records = db.execute('SELECT collection,key FROM records' + selection).fetchall()
            projected = db.execute('SELECT collection,key FROM current_records' + selection).fetchall()
        self.assertEqual(projected, records)

    def retained(self):
        page = self.call('turn_read', {'conversation_id': self.cid}, self.designer)
        return [(row['turn_id'], row['revision']) for row in page['items']]

    def test_ninth_and_tenth_turns_keep_both_task_contexts_indexed(self):
        for number in range(1, 11):
            self.save_turn(number)
            if number >= 8:
                with self.subTest(number=number):
                    self.assert_indexed()
                    self.assertEqual(self.retained(), [(f'turn-{i}', 1) for i in range(number, number - 8, -1)])
                    if number > 8:
                        expired = {'conversation_id': self.cid, 'turn_id': f'turn-{number - 8}', 'revision': 1}
                        self.denial('COLLABORATION_UNAVAILABLE', 'turn_read', expired, self.designer)

    def test_revised_older_answer_and_identical_replay_keep_index_and_order(self):
        self.save_turn(1)
        self.save_turn(2)
        self.save_turn(1, 'Revised answer')
        self.save_turn(1, 'Revised answer')
        self.assert_indexed()
        self.assertEqual(self.retained(), [('turn-2', 1), ('turn-1', 2)])
        original = {'conversation_id': self.cid, 'turn_id': 'turn-1', 'revision': 1}
        self.denial('COLLABORATION_UNAVAILABLE', 'turn_read', original, self.designer)
        revised = self.call('turn_read', {**original, 'revision': 2}, self.designer)
        self.assertEqual(json.loads(revised['text'])['assistant'], 'Revised answer')

    def test_pruning_preserves_a_previously_dirty_project(self):
        self.save_turn(1)
        with self.core.store.transaction(), self.core.store._connect() as db:
            # An older writer inserted this task without maintaining the derived index.
            db.execute("INSERT INTO records(collection,key,value) VALUES('tasks',?,?)",
                       ('legacy', json.dumps({'task_id': 'legacy', 'state': 'active'})))
        self.save_turn(1, 'Revised answer')
        self.assertTrue(self.core.store.storage_status()['index_rebuild_required'])
        self.assert_capture_rows_projected()
        self.denial('CONTEXT_INDEX_REQUIRED', 'context', {'task_id': 'art'})
        self.assertEqual(self.call('agenda')['storage']['mode'], 'legacy_full_scan')
        self.assertTrue(self.core.upgrade()['upgraded'])
        self.assertEqual(self.call('context', {'task_id': 'legacy'})['task']['task_id'], 'legacy')
        self.assert_indexed()

    def test_interrupted_projection_delete_rolls_back_the_capture_and_can_retry(self):
        for number in range(1, 9):
            self.save_turn(number)
        self.assert_indexed()
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'synthetic interruption'):
            with self.capture.store.transaction(), self.capture.store._connect() as db:
                db.execute("""CREATE TEMP TRIGGER interrupt_prune BEFORE DELETE ON current_records
                    WHEN OLD.collection='capture_turn_versions'
                    BEGIN SELECT RAISE(ABORT,'synthetic interruption'); END""")
                self.save_turn(9)
        self.assert_indexed()
        self.assertEqual(self.retained(), [(f'turn-{i}', 1) for i in range(8, 0, -1)])
        self.save_turn(9)
        self.assert_indexed()
        self.assertEqual(self.retained(), [(f'turn-{i}', 1) for i in range(9, 1, -1)])
