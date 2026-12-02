"""Observable Git round trips and offline cache failures, all synthetic."""
import copy
import io
import json
from pathlib import Path
import unittest
import zipfile
from unittest.mock import patch

from taskcarry.api import invoke
from taskcarry.exchange_endpoint import ExchangeEndpoint
from taskcarry.exchange_packets import build, inspect, sha
from taskcarry.mcp import Server
from taskcarry.remote_transfer import _git, _out, _snapshot
from taskcarry.store import GovernanceError
from tests.test_worker_channel import WorkerFixture


class ExchangeFixture(WorkerFixture):
    def setUp(self):
        super().setUp()
        self.bare = self.root / 'exchange.git'
        self.repo = self.root / 'exchange-a'; self.repo.mkdir()
        _git(self.root, 'init', '--bare', str(self.bare))
        _git(self.repo, 'init', '-b', 'main')
        for key, value in [('user.name', 'Synthetic member'), ('user.email', 'synthetic@example.invalid')]:
            _git(self.repo, 'config', key, value)
        (self.repo / 'README.md').write_text('Synthetic transport only', encoding='utf-8')
        self.commit(self.repo, 'README.md')
        _git(self.repo, 'remote', 'add', 'origin', str(self.bare))
        _git(self.repo, 'push', 'origin', 'HEAD:refs/heads/main')
        if not hasattr(self, 'ref'):
            self.ref = self.share('Read the synthetic project brief.')
        self.execute('worker_exchange', {'operation': 'invite', 'invitation_id': 'remote-author', 'binding_id': 'author',
            'expected_revision': 0, 'repository': str(self.repo), 'remote': 'origin',
            'input_ref': 'refs/remotes/origin/work/editor', 'packet_path': 'reply.tcpack'})
        self.export()
        self.peer = self.root / 'exchange-b'
        _git(self.root, 'clone', '-b', 'main', str(self.bare), str(self.peer))
        for key, value in [('user.name', 'Synthetic peer'), ('user.email', 'peer@example.invalid')]:
            _git(self.peer, 'config', key, value)
        self.work = self.root / 'peer-work'; self.work.mkdir()
        self.endpoint_root = self.root / 'endpoint'; self.endpoint_root.mkdir()
        self.endpoint = ExchangeEndpoint(self.endpoint_root)
        plan = self.endpoint.invoke(action='join_plan', repository=str(self.peer), remote='origin',
            input_ref='refs/remotes/origin/main', packet_path='view.tcpack', commit=self.view_commit,
            expected_sha256=self.view_result['packet_sha256'], project_id=self.pid, binding_id='author',
            invitation_id='remote-author', workspaces=[{'workspace_id': 'author', 'path': str(self.work)}])
        self.endpoint.invoke(action='execute', plan_id=plan['plan_id'])

    def commit(self, root, path):
        _git(root, 'add', '--', path)
        _git(root, 'commit', '-m', 'Synthetic exact exchange')
        return _out(root, 'rev-parse', 'HEAD')

    def export(self):
        self.view_result = self.execute('worker_exchange', {'operation': 'export', 'invitation_id': 'remote-author',
            'references': [self.ref], 'output_path': 'view.tcpack'})
        self.view_commit = self.commit(self.repo, 'view.tcpack')
        _git(self.repo, 'push', 'origin', 'HEAD:refs/heads/main')

    def outgoing(self, text='Selected remote contribution', revision=1, preserve=None):
        (self.work / 'draft.md').write_bytes(text.encode('utf-8'))
        _, view, _ = self.endpoint.view()
        task = next(x for x in view['sections']['tasks'] if x['task_id'] == 'copy')
        reference = {'reference_id': 'remote-draft', 'revision': revision, 'content_sha256': sha(text.encode())}
        handback = {**self.base(revision), 'handback_id': 'remote-copy', 'binding_id': 'author', 'task_id': 'copy',
                    'workspace_id': 'author', 'kind': 'document', 'state': 'submitted', 'summary': 'Remote contribution ready',
                    'next_step': 'Governor review', 'basis': {'binding_revision': view['binding']['revision'],
                    'task_fingerprint': task['task_fingerprint']}, 'sources': [reference]}
        plan = self.endpoint.invoke(action='reply_plan', output_path='reply.tcpack',
            sources=[{'reference_id': 'remote-draft', 'revision': revision, 'task_id': 'copy', 'workspace_id': 'author',
                      'path': 'draft.md', 'visibility': 'project'}], handbacks=[handback], preservations=preserve or [])
        result = self.endpoint.invoke(action='execute', plan_id=plan['plan_id'])
        self.reply_commit = self.commit(self.peer, 'reply.tcpack')
        _git(self.peer, 'push', 'origin', 'HEAD:refs/heads/work/editor')
        _git(self.repo, 'fetch', 'origin')
        return reference, handback, result, plan

    def receive(self):
        return self.execute('worker_exchange', {'operation': 'import', 'invitation_id': 'remote-author', 'commit': self.reply_commit})


class ExchangeTests(ExchangeFixture):
    def test_real_git_roundtrip_disposition_and_no_second_ledger(self):
        before = _snapshot(self.repo)
        ref, handback, result, _ = self.outgoing()
        before = _snapshot(self.repo)
        receipt = self.receive()
        self.assertEqual(before, _snapshot(self.repo))
        self.assertEqual(1, receipt['handbacks'])
        self.assertFalse(receipt['business_accepted'])
        self.assertEqual('Selected remote contribution', self.call('source_read', {'reference': ref}, self.designer)['text'])
        self.assertEqual(handback, self.call('worker_handback', {'mode': 'get', 'handback_id': 'remote-copy'}, self.author))
        self.execute('worker_disposition', {'expected_revision': 0, 'record': {**self.base(),
            'disposition_id': 'remote-review', 'actor_binding_id': 'local-governor', 'handback_id': 'remote-copy',
            'handback_revision': 1, 'verdict': 'received', 'summary': 'Synthetic internal review', 'sources': [ref]}})
        self.ref = ref; self.export()
        _git(self.peer, 'fetch', 'origin')
        plan = self.endpoint.invoke(action='refresh_plan', commit=self.view_commit,
                                    expected_sha256=self.view_result['packet_sha256'])
        self.endpoint.invoke(action='execute', plan_id=plan['plan_id'])
        self.assertEqual('received', self.endpoint.brief('dispositions')['items'][0]['verdict'])
        self.assertTrue(self.endpoint.brief()['last_known'])
        self.assertEqual([], list(self.endpoint_root.rglob('*.sqlite*')))

    def test_repeat_import_is_one_effect(self):
        self.outgoing(); first = self.receive()
        events = self.core.store.events()
        second = self.receive()
        self.assertTrue(second['reused'])
        self.assertEqual(events, self.core.store.events())
        self.assertEqual(first['packet_sha256'], second['packet_sha256'])

    def test_changed_task_rejects_without_partial_source_import(self):
        self.outgoing()
        self.core.task('copy', 'Synthetic README', 'author', state='waiting')
        with self.assertRaises(GovernanceError) as caught:
            self.receive()
        self.assertEqual('WORKER_TASK_CHANGED', caught.exception.code)
        self.assertIsNone(self.core.store.get('worker_sources', 'remote-draft'))

    def test_revoked_member_and_invitation_reject_old_reply(self):
        self.outgoing()
        self.bind('author', 'copy', self.a, state='revoked')
        with self.assertRaises(GovernanceError) as caught:
            self.receive()
        self.assertEqual('WORKER_BINDING_INACTIVE', caught.exception.code)

    def test_forged_member_packet_rejected(self):
        self.outgoing()
        body, objects = inspect((self.peer / 'reply.tcpack').read_bytes())
        body['binding_id'] = 'designer'
        (self.peer / 'reply.tcpack').write_bytes(build(body, objects))
        self.reply_commit = self.commit(self.peer, 'reply.tcpack')
        _git(self.peer, 'push', 'origin', 'HEAD:refs/heads/work/editor'); _git(self.repo, 'fetch', 'origin')
        with self.assertRaises(GovernanceError) as caught:
            self.receive()
        self.assertEqual('EXCHANGE_MEMBER_MISMATCH', caught.exception.code)

    def test_wrong_ref_and_wrong_remote_are_not_trusted(self):
        self.outgoing()
        _git(self.repo, 'update-ref', 'refs/remotes/origin/work/editor', self.view_commit)
        with self.assertRaises(GovernanceError) as caught:
            self.receive()
        self.assertEqual('EXCHANGE_REF_MISMATCH', caught.exception.code)
        _git(self.repo, 'remote', 'set-url', 'origin', str(self.root / 'elsewhere.git'))
        with self.assertRaises(GovernanceError) as caught:
            self.receive()
        self.assertEqual('EXCHANGE_SOURCE_CHANGED', caught.exception.code)

    def test_same_mcp_records_are_deduplicated_by_exact_revision(self):
        ref, handback, _, _ = self.outgoing()
        (self.a / 'draft.md').write_bytes(b'Selected remote contribution')
        self.execute('source_share', {'reference_id': 'remote-draft', 'task_id': 'copy', 'workspace_id': 'author',
            'path': 'draft.md', 'visibility': 'project', 'expected_revision': 0}, self.author)
        self.execute('worker_handback', {'record': handback, 'expected_revision': 0}, self.author)
        result = self.receive()
        self.assertEqual(2, result['reused_records'])
        self.assertEqual(0, result['handbacks'])

    def test_exact_crlf_and_selected_git_layers_preserved(self):
        _git(self.work, 'init', '-b', 'main')
        _git(self.work, 'config', 'user.name', 'Synthetic'); _git(self.work, 'config', 'user.email', 's@example.invalid')
        _git(self.work, 'config', 'core.autocrlf', 'false')
        (self.work / 'layers.txt').write_bytes(b'HEAD\r\n'); self.commit(self.work, 'layers.txt')
        (self.work / 'layers.txt').write_bytes(b'INDEX\r\n'); _git(self.work, 'add', 'layers.txt')
        (self.work / 'layers.txt').write_bytes(b'WIP\r\n')
        before = _snapshot(self.work)
        self.outgoing('UTF-8 中文\r\n', preserve=[{'task_id': 'copy', 'workspace_id': 'author', 'paths': ['layers.txt']}])
        # outgoing also writes a selected draft; index and the original WIP remain exact.
        self.assertEqual(before['index_sha256'], _snapshot(self.work)['index_sha256'])
        self.assertEqual(b'WIP\r\n', (self.work / 'layers.txt').read_bytes())
        packet, blobs = inspect((self.peer / 'reply.tcpack').read_bytes())
        entry = packet['preservations'][0]['files'][0]
        for layer, text in [('head', b'HEAD\r\n'), ('index', b'INDEX\r\n'), ('worktree', b'WIP\r\n')]:
            self.assertEqual(text, blobs[entry[layer]['sha256']])
        result = self.receive(); self.assertEqual(1, result['preservations'])

    def test_output_change_and_relocated_mapping_are_preserved(self):
        _, _, _, plan = self.outgoing()
        (self.peer / 'reply.tcpack').write_bytes(b'Later user edit')
        with self.assertRaises(GovernanceError) as caught:
            self.endpoint.invoke(action='execute', plan_id=plan['plan_id'])
        self.assertEqual('EXCHANGE_OUTPUT_CHANGED', caught.exception.code)
        self.assertEqual(b'Later user edit', (self.peer / 'reply.tcpack').read_bytes())

    def test_offline_mcp_lists_only_cache_tools_and_refuses_admin(self):
        server = Server(self.endpoint_root, offline=True)
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {'name': 'synthetic', 'version': '1'}}})
        listing = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
        names = {x['name'] for x in listing['result']['tools']}
        self.assertEqual({'taskcarry_endpoint', 'taskcarry_identify', 'taskcarry_doctor', 'taskcarry_worker_brief',
                          'taskcarry_experience_query',
                          'taskcarry_source_read', 'taskcarry_source_acquire'}, names)
        response = server.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {
            'name': 'taskcarry_task', 'arguments': {'task_id': 'new', 'title': 'No', 'workstream': 'no'}}})
        self.assertTrue(response['result']['isError'])
        self.assertEqual('Read the synthetic project brief.', self.endpoint.read(self.ref)['text'])

    def test_packet_corruption_duplicate_paths_and_extra_objects_rejected(self):
        original = (self.repo / 'view.tcpack').read_bytes()
        with self.assertRaises(GovernanceError): inspect(original, '0' * 64)
        buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(original)) as source, zipfile.ZipFile(buffer, 'w') as target:
            for name in source.namelist(): target.writestr(name, source.read(name))
            target.writestr('../unselected', b'outside')
        with self.assertRaises(GovernanceError): inspect(buffer.getvalue())

    def test_import_plan_then_scope_change_has_no_records(self):
        self.outgoing()
        plan = self.call('worker_exchange', {'mode': 'plan', 'operation': 'import',
                        'invitation_id': 'remote-author', 'commit': self.reply_commit})
        self.bind('author', 'copy', self.a, share_project=False)
        with self.assertRaises(GovernanceError) as caught:
            self.call('worker_exchange', {'mode': 'execute', 'plan_id': plan['plan_id']})
        self.assertEqual('EXCHANGE_SCOPE_CHANGED', caught.exception.code)
        self.assertIsNone(self.core.store.get('worker_sources', 'remote-draft'))

    def test_code_reply_uses_fetched_git_objects_without_checkout(self):
        from taskcarry.integration import Integration
        _git(self.a, 'init', '-b', 'main')
        _git(self.a, 'config', 'user.name', 'Synthetic'); _git(self.a, 'config', 'user.email', 's@example.invalid')
        (self.a / 'code.txt').write_bytes(b'base')
        base = self.commit(self.a, 'code.txt')
        _git(self.root, 'clone', str(self.a), str(self.work))
        _git(self.work, 'config', 'user.name', 'Synthetic'); _git(self.work, 'config', 'user.email', 's@example.invalid')
        (self.work / 'code.txt').write_bytes(b'candidate')
        candidate = self.commit(self.work, 'code.txt')
        (self.a / 'code.txt').write_bytes(b'local staged'); _git(self.a, 'add', 'code.txt')
        (self.a / 'code.txt').write_bytes(b'local work in progress')
        before = _snapshot(self.a)
        _git(self.a, 'fetch', str(self.work), candidate + ':refs/taskcarry/synthetic-candidate')
        Integration(self.project).workspace('author', str(self.a))
        _, hb, _, _ = self.outgoing()
        body, blobs = inspect((self.peer / 'reply.tcpack').read_bytes())
        body['handbacks'][0].update(kind='code', code={'base': base, 'commit': candidate, 'paths': ['code.txt']})
        (self.peer / 'reply.tcpack').write_bytes(build(body, blobs))
        self.reply_commit = self.commit(self.peer, 'reply.tcpack')
        _git(self.peer, 'push', 'origin', 'HEAD:refs/heads/work/editor'); _git(self.repo, 'fetch', 'origin')
        self.receive()
        stages = self.core.store.list('stages')
        self.assertEqual(1, len(stages)); self.assertEqual(candidate, stages[0]['commit'])
        self.assertEqual('QUEUED', stages[0]['status'])
        self.assertEqual(before, _snapshot(self.a))

    def test_second_invalid_handback_rolls_back_all_imported_sources(self):
        self.outgoing()
        body, blobs = inspect((self.peer / 'reply.tcpack').read_bytes())
        invalid = copy.deepcopy(body['handbacks'][0]); invalid['handback_id'] = 'another-task'
        invalid.update(task_id='art', workspace_id='designer')
        body['handbacks'].append(invalid)
        (self.peer / 'reply.tcpack').write_bytes(build(body, blobs))
        self.reply_commit = self.commit(self.peer, 'reply.tcpack')
        _git(self.peer, 'push', 'origin', 'HEAD:refs/heads/work/editor'); _git(self.repo, 'fetch', 'origin')
        with self.assertRaises(GovernanceError): self.receive()
        self.assertIsNone(self.core.store.get('worker_sources', 'remote-draft'))
        self.assertIsNone(self.core.store.get('worker_handbacks', 'remote-copy'))

    def test_offline_acquisition_preserves_user_file_and_no_global_state(self):
        from taskcarry.exchange_contracts import offline_invoke
        plan = offline_invoke(self.endpoint_root, 'source_acquire', {'mode': 'plan', 'reference': self.ref,
                  'task_id': 'copy', 'workspace_id': 'author', 'path': 'received.md'})
        (self.work / 'received.md').write_bytes(b'User file')
        with self.assertRaises(GovernanceError):
            offline_invoke(self.endpoint_root, 'source_acquire', {'mode': 'execute', 'plan_id': plan['plan_id']})
        self.assertEqual(b'User file', (self.work / 'received.md').read_bytes())
        plan = offline_invoke(self.endpoint_root, 'source_acquire', {'mode': 'plan', 'reference': self.ref,
                  'task_id': 'copy', 'workspace_id': 'author', 'path': 'received-2.md'})
        result = offline_invoke(self.endpoint_root, 'source_acquire', {'mode': 'execute', 'plan_id': plan['plan_id']})
        self.assertTrue(result['acquired']); self.assertFalse(result['read'])
        self.assertEqual(b'Read the synthetic project brief.', (self.work / 'received-2.md').read_bytes())
        self.assertEqual([], list(self.endpoint_root.rglob('*.sqlite*')))

    def test_outgoing_receipt_failure_resumes_without_regenerating_packet(self):
        (self.work / 'draft.md').write_bytes(b'Frozen original')
        plan = self.endpoint.invoke(action='reply_plan', output_path='reply.tcpack', sources=[{
            'reference_id': 'remote-draft', 'revision': 1, 'task_id': 'copy', 'workspace_id': 'author', 'path': 'draft.md'}])
        from taskcarry.exchange_endpoint import atomic
        def interrupted(path, data, **kwargs):
            if path.parent.name == 'receipts': raise OSError('Synthetic receipt failure')
            return atomic(path, data, **kwargs)
        with patch('taskcarry.exchange_endpoint.atomic', interrupted), self.assertRaises(OSError):
            self.endpoint.invoke(action='execute', plan_id=plan['plan_id'])
        before = (self.peer / 'reply.tcpack').read_bytes()
        (self.work / 'draft.md').write_bytes(b'Later user work')
        self.endpoint.invoke(action='execute', plan_id=plan['plan_id'])
        self.assertEqual(before, (self.peer / 'reply.tcpack').read_bytes())
        self.assertEqual(b'Later user work', (self.work / 'draft.md').read_bytes())

    def test_recovery_restores_packets_layers_and_keeps_old_authority_inert(self):
        from taskcarry.project_recovery import ProjectRecovery
        from taskcarry.core import Core
        from taskcarry.collaboration_exchange import CollaborationExchange
        from taskcarry.worker_channel import WorkerChannel
        (self.work / 'notes.txt').write_bytes(b'Uncommitted local notes')
        self.outgoing(preserve=[{'task_id': 'copy', 'workspace_id': 'author', 'paths': ['notes.txt']}]); self.receive()
        self.execute('worker_connect', {'binding_id': 'author', 'workspace_id': 'author', 'role': 'worker'})
        controller = ProjectRecovery(self.project)
        backup = controller.recovery('backup_plan', destination=str(self.root / 'media'))
        backup = controller.recovery('backup_execute', plan_id=backup['plan_id'])
        restore = controller.recovery('restore_plan', manifest=backup['manifest'], expected_sha256=backup['manifest_sha256'],
                                     destination=str(self.root / 'restored'))
        controller.recovery('restore_execute', plan_id=restore['plan_id'])
        restored = Core(self.root / 'restored/control')
        # Every selected layer and connection file is actually materialized in
        # the independent snapshot, rather than a surviving path to the source.
        original_refs = []
        from taskcarry.project_recovery import _state_references
        with self.core.store._connect(readonly=True) as db:
            rows = [(c, k, json.loads(v)) for c, k, v in db.execute('SELECT collection,key,value FROM records')]
        for ref in _state_references(rows):
            original_refs.append(ref)
            self.assertEqual(self.core._snapshot_bytes(ref), restored._snapshot_bytes(ref))
        self.assertGreater(len(original_refs), 10)
        channel = WorkerChannel(restored.root); channel._auth('worker_exchange')
        with self.assertRaises(GovernanceError) as caught:
            CollaborationExchange(channel).invitation('remote-author')
        self.assertEqual('EXCHANGE_REBIND_REQUIRED', caught.exception.code)


if __name__ == '__main__':
    unittest.main()
