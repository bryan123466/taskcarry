"""Observable, synthetic governor/worker channel acceptance and failure cases."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from taskcarry.api import invoke
from taskcarry.core import Core, git
from taskcarry.mcp import Server
from taskcarry.store import GovernanceError, Store
from taskcarry.worker_channel import Caller, fingerprint

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / 'validation' / 'local' / 'worker-test-temp'


class WorkerFixture(unittest.TestCase):
    def setUp(self):
        TMP.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.project = self.root / 'control'
        Core.initialize(self.project, 'Synthetic glider project')
        self.core = Core(self.project)
        self.pid = self.core.source()['source_id']
        self.a = self.root / 'author'
        self.b = self.root / 'designer'
        self.a.mkdir(); self.b.mkdir()
        self.core.task('copy', 'Synthetic README', 'author')
        self.core.task('art', 'Synthetic graphics', 'designer')
        self.bind('author', 'copy', self.a)
        self.bind('designer', 'art', self.b)
        self.author = Caller('author', 'worker', self.pid)
        self.designer = Caller('designer', 'worker', self.pid)

    def call(self, action, args=None, caller=None):
        return invoke(self.project, action, args or {}, caller=caller)

    def execute(self, action, args, caller=None):
        plan = self.call(action, {'mode': 'plan', **args}, caller)
        return self.call(action, {'mode': 'execute', 'plan_id': plan['plan_id']}, caller)

    def base(self, revision=1):
        return {'contract_version': 1, 'project_id': self.pid, 'revision': revision}

    def bind(self, name, task, path, **changes):
        prior = self.core.store.get('worker_bindings', name)
        record = {**self.base((prior['revision'] if prior else 0) + 1), 'binding_id': name,
                  'role': 'worker', 'state': 'active', 'read_project_shared': True, 'share_project': True,
                  'assignments': [{'task_id': task, 'workspace_id': name,
                                   'write_actions': ['progress', 'checkpoint', 'handback', 'read_receipt']}], **changes}
        return self.execute('worker_binding', {'record': record, 'expected_revision': prior['revision'] if prior else 0,
            'workspaces': [{'workspace_id': name, 'path': str(path)}]})

    def share(self, text='Synthetic copy', name='draft', revision=1, visibility='project', media='text/markdown'):
        (self.a / 'draft.md').write_bytes(text if isinstance(text, bytes) else text.encode('utf-8'))
        return self.execute('source_share', {'reference_id': name, 'task_id': 'copy', 'workspace_id': 'author',
            'path': 'draft.md', 'visibility': visibility, 'expected_revision': revision - 1, 'media_type': media}, self.author)['reference']

    def handback(self, ref, revision=1):
        card = self.call('worker_brief', {'section': 'tasks', 'task_id': 'copy'}, self.author)
        return {**self.base(revision), 'handback_id': 'copy-v1', 'binding_id': 'author', 'task_id': 'copy',
                'workspace_id': 'author', 'kind': 'document', 'state': 'submitted', 'summary': 'Synthetic proposal ready',
                'next_step': 'Review', 'basis': {'binding_revision': card['binding_revision'],
                 'task_fingerprint': card['items'][0]['task_fingerprint']}, 'sources': [ref]}

    def denial(self, code, action, args, caller=None):
        before = self.core.store.events()
        with self.assertRaises(GovernanceError) as error:
            self.call(action, args, caller)
        self.assertEqual(code, error.exception.code)
        self.assertEqual(before, self.core.store.events())


class WorkerChannelTests(WorkerFixture):
    def test_selected_source_and_live_overview_are_independent_grants(self):
        old = self.share('Public, first edition.')
        later = self.share('A new edition, outside the invitation.', revision=2)
        self.bind('designer', 'art', self.b, read_project_shared=False, read_references=[old])
        self.assertEqual('Public, first edition.', self.call('source_read', {'reference': old}, self.designer)['text'])
        self.denial('WORKER_SOURCE_DENIED', 'source_read', {'reference': later}, self.designer)
        self.denial('WORKER_SCOPE_DENIED', 'worker_brief', {'section': 'project_map'}, self.designer)
        self.bind('designer', 'art', self.b, read_project_shared=False, read_references=[old],
                  overview_roles=[{'role': 'Copy', 'responsibility': 'Prepare the public text.', 'task_id': 'copy'}])
        minimal = self.call('worker_brief', {'section': 'project_map'}, self.designer)['items']
        self.assertEqual(minimal, [{'role': 'Copy', 'responsibility': 'Prepare the public text.',
                                    'state': 'active', 'source': 'project_task'}])
        self.denial('WORKER_SCOPE_DENIED', 'worker_brief', {'section': 'tasks', 'task_id': 'copy'}, self.designer)
        self.denial('WORKER_SOURCE_DENIED', 'source_read', {'reference': later}, self.designer)
        self.execute('source_share', {'reference_id': 'draft', 'expected_revision': 2, 'revoke': True}, self.author)
        self.denial('WORKER_SOURCE_UNAVAILABLE', 'source_read', {'reference': old}, self.designer)

    def test_text_handback_rolls_back_publication_and_retries_one_exact_version(self):
        from taskcarry.worker_channel import WorkerChannel
        card = self.call('worker_brief', {'section': 'tasks', 'task_id': 'copy'}, self.author)
        args = {'mode': 'plan', 'reference_id': 'web-copy', 'handback_id': 'review-copy',
                'task_id': 'copy', 'workspace_id': 'author', 'expected_revision': 0, 'text': 'Review this draft.\n',
                'basis': {'binding_revision': 1, 'task_fingerprint': card['items'][0]['task_fingerprint']}}
        before = self.core.store.events()
        self.denial('WORKER_ACTION_DENIED', 'worker_submit_text', args, Caller('author', 'reader', self.pid))
        self.denial('WORKER_SCOPE_DENIED', 'worker_submit_text', args, self.designer)
        self.denial('FILE_TOO_LARGE', 'worker_submit_text', {**args, 'text': '句' * 4097}, self.author)
        plan = self.call('worker_submit_text', args, self.author)
        self.assertEqual(before, self.core.store.events())
        run = {'mode': 'execute', 'plan_id': plan['plan_id']}
        with patch.object(WorkerChannel, '_apply_worker_handback', side_effect=RuntimeError('interrupted')):
            with self.assertRaises(RuntimeError):
                self.call('worker_submit_text', run, self.author)
        self.assertEqual(before, self.core.store.events())
        self.assertIsNone(self.core.store.get('worker_sources', 'web-copy'))
        self.assertIsNone(self.core.store.get('worker_handbacks', 'review-copy'))
        receipt = self.call('worker_submit_text', run, self.author)
        self.assertEqual(self.call('worker_submit_text', args, self.author)['state'], 'completed')
        self.assertTrue(self.call('worker_submit_text', run, self.author)['reused'])
        self.assertEqual(args['text'], self.call('source_read', {'reference': receipt['reference']}, self.designer)['text'])
        self.assertEqual(len([e for e in self.core.store.events() if e['kind'] == 'project_sources_shared']), 1)
        pinned = Caller('author', 'worker', self.pid, 1)
        again = self.call('worker_submit_text', {**args, 'expected_revision': 1, 'text': 'Second draft.'}, pinned)
        self.bind('author', 'copy', self.a, share_project=False)
        self.denial('WORKER_BINDING_CHANGED', 'worker_submit_text', {'mode': 'execute', 'plan_id': again['plan_id']}, pinned)
        self.assertEqual(1, self.core.store.get('worker_sources', 'web-copy')['revision'])

    def test_recovery_preserves_source_versions_and_requires_new_local_bindings(self):
        from taskcarry.project_recovery import ProjectRecovery
        old = self.share('Original selected source')
        latest = self.share('Revised selected source', revision=2)
        pending = self.call('worker_report', {'mode': 'plan', 'report_id': 'before-restore',
            'task_id': 'copy', 'workspace_id': 'author', 'kind': 'progress',
            'summary': 'Historical pending operation', 'next_step': 'Review'}, self.author)
        recovery = ProjectRecovery(self.project)
        plan = recovery.recovery('backup_plan', destination=str(self.root / 'media'))
        backup = recovery.recovery('backup_execute', plan_id=plan['plan_id'])
        controller = ProjectRecovery(self.root / 'restore-controller')
        restore = controller.recovery('restore_plan', manifest=backup['manifest'],
            expected_sha256=backup['manifest_sha256'], destination=str(self.root / 'restored'))
        controller.recovery('restore_execute', plan_id=restore['plan_id'])
        restored = self.root / 'restored' / 'control'
        for ref, text in ((old, 'Original selected source'), (latest, 'Revised selected source')):
            self.assertEqual(text, invoke(restored, 'source_read', {'reference': ref})['text'])
        with self.assertRaises(GovernanceError) as error:
            invoke(restored, 'identify', caller=self.author)
        self.assertEqual('WORKER_REBIND_REQUIRED', error.exception.code)
        restored_recovery = ProjectRecovery(restored)
        activation = restored_recovery.recovery('activation_plan')
        source = restored_recovery.source()
        restored_recovery.recovery('activate', plan_id=activation['plan_id'],
            authorization='Synthetic exact-replica handoff', old_writer_stopped=True,
            old_replica_id=activation['old_replica_id'], native_evidence={
                'source_id': source['source_id'], 'replica_id': source['replica_id'],
                'control': str(restored), 'doctor': True, 'status': True,
                'evidence_ref': 'synthetic-native-attestation'})
        with self.assertRaises(GovernanceError) as error:
            invoke(restored, 'worker_report', {'mode': 'execute', 'plan_id': pending['plan_id']})
        self.assertEqual('RESTORED_PLAN_INERT', error.exception.code)
        self.project, self.core = restored, Core(restored)
        self.denial('WORKER_REBIND_REQUIRED', 'identify', {}, self.author)
        local = self.root / 'restored' / 'new-author'; local.mkdir()
        self.bind('new-author', 'copy', local)
        member = Caller('new-author', 'worker', self.pid)
        self.assertEqual('Revised selected source', self.call('source_read', {'reference': latest}, member)['text'])
        self.execute('worker_report', {'report_id': 'after-restore', 'task_id': 'copy',
            'workspace_id': 'new-author', 'kind': 'progress', 'summary': 'New local work',
            'next_step': 'Review'}, member)
        self.assertIsNone(Core(self.root / 'control').store.get('worker_reports', 'after-restore'))

    def test_replica_change_fences_binding_workspace_and_admin_plan(self):
        plan = self.call('worker_report', {'mode': 'plan', 'report_id': 'admin-plan',
            'task_id': 'copy', 'workspace_id': 'author', 'kind': 'progress',
            'summary': 'Before local identity change', 'next_step': 'Review'})
        config = self.core.store.get('config', 'project')
        self.core.store.put('config', 'project', {**config, 'replica_id': 'replica-synthetic-new'})
        self.denial('WORKER_REBIND_REQUIRED', 'identify', {}, self.author)
        self.denial('WORKER_PLAN_INERT', 'worker_report', {'mode': 'execute', 'plan_id': plan['plan_id']})
        self.denial('WORKER_REBIND_REQUIRED', 'worker_report', {'mode': 'plan', 'report_id': 'old-path',
            'task_id': 'copy', 'workspace_id': 'author', 'kind': 'progress',
            'summary': 'No silent mapping reuse', 'next_step': 'Review'})

    def test_end_to_end_plain_document_readback_and_idempotence(self):
        ref = self.share('A precise synthetic proposal')
        self.assertEqual('A precise synthetic proposal', self.call('source_read', {'reference': ref}, self.designer)['text'])
        record = self.handback(ref)
        plan = self.call('worker_handback', {'mode': 'plan', 'record': record, 'expected_revision': 0}, self.author)
        result = self.call('worker_handback', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.author)
        self.assertIsNone(result['stage_id'])
        self.assertFalse(result['business_accepted'])
        events = self.core.store.events()
        self.assertTrue(self.call('worker_handback', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.author)['reused'])
        self.assertEqual(events, self.core.store.events())
        self.assertEqual(1, self.call('worker_brief', {'section': 'handbacks', 'pending_only': True})['total'])
        disposition = {**self.base(), 'disposition_id': 'review', 'actor_binding_id': 'local-governor',
            'handback_id': 'copy-v1', 'handback_revision': 1, 'verdict': 'received', 'summary': 'Received for preview', 'sources': [ref]}
        self.execute('worker_disposition', {'record': disposition, 'expected_revision': 0})
        self.assertEqual(0, self.call('worker_brief', {'section': 'handbacks', 'pending_only': True})['total'])
        self.assertEqual('received', self.call('worker_brief', {'section': 'dispositions'}, self.author)['items'][0]['verdict'])
        self.assertEqual([], self.core.store.list('worker_reads'))
        read = {**self.base(), 'receipt_id': 'author-read', 'binding_id': 'author', 'reference': ref,
                'phase': 'read', 'evidence_refs': ['synthetic-conversation-turn-8'], 'summary': 'Read the actual returned content'}
        self.execute('worker_read', {'record': read, 'expected_revision': 0}, self.author)
        self.assertEqual('read', self.call('worker_brief', {'section': 'read_reports'})['items'][0]['phase'])
        self.assertEqual([], self.core.store.list('stages'))
        self.assertFalse((self.a / '.git').exists())

    def test_hidden_action_and_forged_scope_are_denied(self):
        self.denial('WORKER_ACTION_DENIED', 'task', {'task_id': 'art', 'state': 'complete'}, self.author)
        self.denial('WORKER_ACTION_DENIED', 'worker_binding', {'mode': 'get', 'binding_id': 'designer'}, self.author)
        self.denial('WORKER_ACTION_DENIED', 'worker_report', {'mode': 'get', 'report_id': 'x'}, Caller('author', 'reader'))
        self.denial('WORKER_SCOPE_DENIED', 'worker_report', {'mode': 'plan', 'report_id': 'forged', 'task_id': 'art',
            'workspace_id': 'designer', 'kind': 'progress', 'summary': 'No', 'next_step': 'No'}, self.author)
        server = Server(self.project, caller=self.author)
        initialized = server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
            'params': {'protocolVersion': '2025-11-25', 'clientInfo': {}, 'capabilities': {}}})
        self.assertIn('taskcarry_worker_brief', initialized['result']['instructions'])
        names = [t['name'] for t in server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})['result']['tools']]
        self.assertNotIn('taskcarry_task', names)
        response = server.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
            'params': {'name': 'taskcarry_task', 'arguments': {'task_id': 'art', 'state': 'complete'}}})
        self.assertTrue(response['result']['isError'])
        self.assertEqual('active', self.core._task('art')['state'])

    def test_assignment_changes_apply_without_restart_and_stop_planned_effects(self):
        plan = self.call('worker_report', {'mode': 'plan', 'report_id': 'p1', 'task_id': 'copy', 'workspace_id': 'author',
            'kind': 'progress', 'summary': 'Drafting', 'next_step': 'Review'}, self.author)
        self.bind('author', 'copy', self.a, assignments=[])
        self.denial('WORKER_BINDING_CHANGED', 'worker_report', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.author)
        self.assertEqual([], self.call('worker_brief', {'section': 'role'}, self.author)['items'])
        self.bind('author', 'copy', self.a, state='revoked')
        self.denial('WORKER_BINDING_INACTIVE', 'identify', {}, self.author)

    def test_selected_source_scope_versions_revocation_and_no_arbitrary_paths(self):
        ref = self.share(visibility='self')
        self.denial('WORKER_SOURCE_DENIED', 'source_read', {'reference': ref}, self.designer)
        self.denial('INVALID_ARGUMENT', 'source_read', {'reference': ref, 'path': str(self.a / 'draft.md')}, self.author)
        self.denial('UNSAFE_PATH', 'source_share', {'mode': 'plan', 'reference_id': 'escape', 'task_id': 'copy',
            'workspace_id': 'author', 'path': '../designer/secret.md', 'expected_revision': 0}, self.author)
        newer = self.share('Second version', revision=2)
        self.denial('WORKER_SOURCE_DENIED', 'source_read', {'reference': ref}, self.designer)
        self.assertEqual('Synthetic copy', self.call('source_read', {'reference': ref}, self.author)['text'])
        self.assertEqual('Second version', self.call('source_read', {'reference': newer}, self.designer)['text'])
        self.execute('source_share', {'reference_id': 'draft', 'expected_revision': 2, 'revoke': True}, self.author)
        self.denial('WORKER_SOURCE_UNAVAILABLE', 'source_read', {'reference': ref}, self.designer)

    def test_source_changed_between_plan_and_execute_has_no_publication(self):
        (self.a / 'draft.md').write_text('Before', encoding='utf-8')
        plan = self.call('source_share', {'mode': 'plan', 'reference_id': 'draft', 'task_id': 'copy', 'workspace_id': 'author',
            'path': 'draft.md', 'expected_revision': 0}, self.author)
        (self.a / 'draft.md').write_text('After', encoding='utf-8')
        self.denial('WORKER_SOURCE_CHANGED', 'source_share', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.author)
        self.assertIsNone(self.core.store.get('worker_sources', 'draft'))

    def test_unicode_pagination_and_mcp_wire_budget(self):
        original = ('中文项目与作者\n"exact"\\\t' * 2000)
        ref = self.share(original)
        cursor = None; pieces = []
        while True:
            reply = self.call('source_read', {'reference': ref, **({'cursor': cursor} if cursor else {})}, self.designer)
            pieces.append(reply['text'])
            wire = {'content': [{'type': 'text', 'text': json.dumps({'ok': True, 'result': reply}, ensure_ascii=False)}],
                    'structuredContent': {'ok': True, 'result': reply}}
            self.assertLessEqual(len(json.dumps(wire, ensure_ascii=False).encode('utf-8')), 16384)
            cursor = reply['next_cursor']
            if not cursor: break
        self.assertEqual(original, ''.join(pieces))
        self.assertEqual([], self.core.store.list('worker_reads'))

    def test_escape_heavy_text_keeps_actual_mcp_frames_bounded(self):
        original = ('"\\\n\t' * 4000)
        ref = self.share(original)
        server = Server(self.project, caller=self.designer)
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {}}})
        cursor, pieces = None, []
        while True:
            reply = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
                'name': 'taskcarry_source_read', 'arguments': {'reference': ref, **({'cursor': cursor} if cursor else {})}}})
            self.assertFalse(reply['result']['isError'])
            self.assertLessEqual(len(json.dumps(reply, ensure_ascii=False).encode('utf-8')), 16384)
            value = reply['result']['structuredContent']['result']
            pieces.append(value['text']); cursor = value['next_cursor']
            if not cursor: break
        self.assertEqual(original, ''.join(pieces))

    def test_directory_pagination_covers_all_tasks_and_detects_old_writer_change(self):
        for i in range(21): self.core.task('task-' + str(i), '合成任务' * 15)
        page = self.call('worker_brief', {'section': 'tasks', 'limit': 3}, self.author)
        keys = {x['task_id'] for x in page['items']}
        while page['next_cursor']:
            page = self.call('worker_brief', {'section': 'tasks', 'limit': 3, 'cursor': page['next_cursor']}, self.author)
            keys.update(x['task_id'] for x in page['items'])
        self.assertEqual(23, len(keys))
        old = self.call('worker_brief', {'section': 'tasks', 'limit': 1}, self.author)
        self.core.task('copy', state='paused')
        self.denial('WORKER_CURSOR_STALE', 'worker_brief', {'section': 'tasks', 'limit': 1, 'cursor': old['next_cursor']}, self.author)
        self.core.upgrade()
        new = self.call('worker_brief', {'section': 'tasks'}, self.author)
        self.assertNotEqual(old['fingerprint'], new['fingerprint'])

    def test_old_disposition_cannot_close_newer_handback_and_scan_is_not_ack(self):
        ref = self.share()
        self.execute('worker_handback', {'record': self.handback(ref), 'expected_revision': 0}, self.author)
        decision = {**self.base(), 'disposition_id': 'review', 'actor_binding_id': 'local-governor', 'handback_id': 'copy-v1',
            'handback_revision': 1, 'verdict': 'received', 'summary': 'Received', 'sources': [ref]}
        plan = self.call('worker_disposition', {'mode': 'plan', 'record': decision, 'expected_revision': 0})
        self.execute('worker_handback', {'record': self.handback(ref, 2), 'expected_revision': 1}, self.author)
        self.denial('WORKER_HANDBACK_CHANGED', 'worker_disposition', {'mode': 'execute', 'plan_id': plan['plan_id']})
        for _ in range(2): self.assertEqual(1, self.call('worker_brief', {'section': 'handbacks', 'pending_only': True})['total'])
        decision['handback_revision'] = 2; decision['verdict'] = 'needs_decision'
        self.execute('worker_disposition', {'record': decision, 'expected_revision': 0})
        self.assertEqual(1, self.call('worker_brief', {'section': 'handbacks', 'pending_only': True})['total'])

    def test_checkpoint_and_progress_preserve_git_layers(self):
        git(self.a, 'init'); git(self.a, 'config', 'user.name', 'Synthetic'); git(self.a, 'config', 'user.email', 'synthetic@example.invalid')
        (self.a / 'draft.md').write_text('committed', encoding='utf-8')
        git(self.a, 'add', 'draft.md'); git(self.a, 'commit', '-m', 'synthetic base')
        (self.a / 'draft.md').write_text('staged', encoding='utf-8'); git(self.a, 'add', 'draft.md')
        (self.a / 'draft.md').write_text('working', encoding='utf-8')
        before = [git(self.a, *a).stdout for a in [('rev-parse', 'HEAD'), ('ls-files', '--stage'), ('diff',), ('diff', '--cached')]]
        out = self.execute('worker_report', {'report_id': 'saved', 'task_id': 'copy', 'workspace_id': 'author',
            'kind': 'checkpoint', 'paths': ['draft.md'], 'summary': 'Preserve three layers', 'next_step': 'Review'}, self.author)
        cp = self.core.store.get('checkpoints', out['checkpoint_id'])
        self.assertEqual(3, len({cp['files'][0][k]['sha256'] for k in ['head', 'index', 'worktree']}))
        self.assertFalse(out['delivery'])
        after = [git(self.a, *a).stdout for a in [('rev-parse', 'HEAD'), ('ls-files', '--stage'), ('diff',), ('diff', '--cached')]]
        self.assertEqual(before, after)

    def test_acquire_preserves_conflicts_and_recovers_receipt_failure(self):
        ref = self.share(b'\x89PNG synthetic bytes', media='image/png')
        args = {'reference': ref, 'task_id': 'art', 'workspace_id': 'designer', 'path': 'preview.png'}
        plan = self.call('source_acquire', {'mode': 'plan', **args}, self.designer)
        original = Store.put
        def crash(store, collection, key, value):
            if collection == 'worker_plans' and value.get('state') == 'completed':
                raise RuntimeError('synthetic lost receipt')
            return original(store, collection, key, value)
        with patch.object(Store, 'put', crash), self.assertRaises(RuntimeError):
            self.call('source_acquire', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.designer)
        self.assertTrue((self.b / 'preview.png').exists())
        out = self.call('source_acquire', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.designer)
        self.assertTrue(out['file_reused']); self.assertFalse(out['read'])
        (self.b / 'preview.png').write_bytes(b'user change')
        self.denial('WORKER_DESTINATION_CONFLICT', 'source_acquire', {'mode': 'plan', **args}, self.designer)
        self.assertEqual(b'user change', (self.b / 'preview.png').read_bytes())

    def test_standby_and_unknown_binding_cannot_mutate(self):
        self.denial('WORKER_BINDING_INACTIVE', 'identify', {}, Caller('unknown', 'worker'))
        self.denial('WORKER_PROJECT_CHANGED', 'identify', {}, Caller('author', 'worker', 'another-project'))
        config = self.core.store.get('config', 'project')
        self.core.store.put('config', 'project', {**config, 'recovery_writer_state': 'standby'})
        self.denial('RECOVERY_STANDBY', 'worker_report', {'mode': 'plan', 'report_id': 'p', 'task_id': 'copy', 'workspace_id': 'author',
            'kind': 'progress', 'summary': 'Work', 'next_step': 'Next'}, self.author)
        self.assertTrue(self.call('worker_brief', {}, self.author)['read_only'])

    def test_cli_restricted_entrypoint_is_independent(self):
        result = subprocess.run([sys.executable, '-B', '-m', 'taskcarry', '--project', str(self.project),
            '--binding', 'author', '--role', 'worker', 'identify'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual('author', json.loads(result.stdout)['result']['binding_id'])

    def test_code_handback_reuses_original_git_stage_and_rejects_fake_receipt(self):
        from taskcarry.integration import Integration
        git(self.a, 'init'); git(self.a, 'config', 'user.name', 'Synthetic'); git(self.a, 'config', 'user.email', 'synthetic@example.invalid')
        (self.a / 'code.txt').write_text('base', encoding='utf-8')
        git(self.a, 'add', 'code.txt'); git(self.a, 'commit', '-m', 'synthetic base')
        base = git(self.a, 'rev-parse', 'HEAD').stdout.decode().strip()
        (self.a / 'code.txt').write_text('candidate', encoding='utf-8')
        git(self.a, 'add', 'code.txt'); git(self.a, 'commit', '-m', 'synthetic candidate')
        commit = git(self.a, 'rev-parse', 'HEAD').stdout.decode().strip()
        Integration(self.project).workspace('author', str(self.a))
        ref = self.execute('source_share', {'reference_id': 'code', 'task_id': 'copy', 'workspace_id': 'author',
            'path': 'code.txt', 'git_commit': commit, 'visibility': 'project', 'expected_revision': 0}, self.author)['reference']
        hb = {**self.handback(ref), 'kind': 'code', 'code': {'base': base, 'commit': commit, 'paths': ['code.txt']}}
        out = self.execute('worker_handback', {'record': hb, 'expected_revision': 0}, self.author)
        self.assertEqual(commit, self.core.store.get('stages', out['stage_id'])['commit'])
        decision = {**self.base(), 'disposition_id': 'code-review', 'actor_binding_id': 'local-governor',
            'handback_id': hb['handback_id'], 'handback_revision': 1, 'verdict': 'technically_received',
            'summary': 'Not yet integrated', 'sources': [ref]}
        plan = self.call('worker_disposition', {'mode': 'plan', 'record': decision, 'expected_revision': 0})
        self.denial('WORKER_TECHNICAL_RECEIPT_MISSING', 'worker_disposition', {'mode': 'execute', 'plan_id': plan['plan_id']})
        self.assertEqual('QUEUED', self.core.store.get('stages', out['stage_id'])['status'])

    def test_source_publication_fault_never_exposes_unregistered_object(self):
        (self.a / 'draft.md').write_text('synthetic unpublished', encoding='utf-8')
        plan = self.call('source_share', {'mode': 'plan', 'reference_id': 'draft', 'task_id': 'copy', 'workspace_id': 'author',
            'path': 'draft.md', 'visibility': 'project', 'expected_revision': 0}, self.author)
        original = Store.put
        def crash(store, collection, key, value):
            if collection == 'worker_versions': raise RuntimeError('synthetic publication interruption')
            return original(store, collection, key, value)
        with patch.object(Store, 'put', crash), self.assertRaises(RuntimeError):
            self.call('source_share', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.author)
        self.assertIsNone(self.core.store.get('worker_sources', 'draft'))
        self.assertEqual(0, self.call('worker_brief', {'section': 'sources'}, self.designer)['total'])
        out = self.call('source_share', {'mode': 'execute', 'plan_id': plan['plan_id']}, self.author)
        self.assertEqual('synthetic unpublished', self.call('source_read', {'reference': out['reference']}, self.designer)['text'])

    def test_cross_member_cursor_and_policy_revoke_during_read_are_rejected(self):
        ref = self.share('合成' * 5000)
        page = self.call('source_read', {'reference': ref}, self.author)
        self.denial('WORKER_CURSOR_INVALID', 'source_read', {'reference': ref, 'cursor': page['next_cursor']}, self.designer)
        self.share('new private version', revision=2, visibility='self')
        self.denial('WORKER_SOURCE_DENIED', 'source_read', {'reference': ref}, self.designer)
        self.assertTrue(self.call('source_read', {'reference': ref, 'cursor': page['next_cursor']}, self.author)['text'])

    def test_read_operations_are_physically_nonmutating_and_no_implicit_upgrade(self):
        ref = self.share()
        before = self.core.store.snapshot(['tasks', 'worker_sources', 'worker_reads', 'worker_plans'])
        events = self.core.store.events()
        for action, args in [('identify', {}), ('worker_brief', {}), ('worker_brief', {'section': 'sources'}),
                             ('source_read', {'reference': ref}), ('context', {'task_id': 'copy'})]:
            self.call(action, args, self.author)
        self.assertEqual(before, self.core.store.snapshot(before.keys()))
        self.assertEqual(events, self.core.store.events())
        old = self.root / 'old'
        Core.initialize(old, 'Synthetic legacy project')
        store = Core(old).store
        with self.assertRaises(GovernanceError) as error:
            invoke(old, 'worker_brief')
        self.assertEqual('WORKER_CHANNEL_NOT_READY', error.exception.code)
        with store._connect(readonly=True) as db:
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='worker_channel_schema'").fetchone())

    def test_symlink_source_is_never_shared(self):
        external = self.root / 'outside.txt'; external.write_text('outside', encoding='utf-8')
        try:
            (self.a / 'link.md').symlink_to(external)
        except OSError:
            self.skipTest('OS account cannot create symlinks')
        self.denial('SYMLINK_PATH', 'source_share', {'mode': 'plan', 'reference_id': 'linked', 'task_id': 'copy',
            'workspace_id': 'author', 'path': 'link.md', 'expected_revision': 0}, self.author)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows junction test')
    def test_windows_junction_directory_is_denied(self):
        import os
        outside = self.root / 'outside'; outside.mkdir(); (outside / 'secret.md').write_text('outside', encoding='utf-8')
        env = {**os.environ, 'TC_SYNTHETIC_LINK': str(self.a / 'linked'), 'TC_SYNTHETIC_TARGET': str(outside)}
        process = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command',
            'New-Item -ItemType Junction -Path $env:TC_SYNTHETIC_LINK -Target $env:TC_SYNTHETIC_TARGET | Out-Null'],
            env=env, capture_output=True, timeout=20)
        self.assertEqual(0, process.returncode, process.stderr)
        self.denial('SYMLINK_PATH', 'source_share', {'mode': 'plan', 'reference_id': 'linked', 'task_id': 'copy',
            'workspace_id': 'author', 'path': 'linked/secret.md', 'expected_revision': 0}, self.author)


if __name__ == '__main__':
    unittest.main()
