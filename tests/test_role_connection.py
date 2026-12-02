"""Generated role configuration preserves user settings and uses native stdio."""
import json
import subprocess
import tomllib
from unittest.mock import patch

from taskcarry.store import GovernanceError, Store
from tests.test_worker_channel import WorkerFixture


class RoleConnectionTests(WorkerFixture):
    def plan(self, client='fragment'):
        return self.call('worker_connect', {'mode': 'plan', 'binding_id': 'author',
            'workspace_id': 'author', 'role': 'worker', 'server_name': 'synthetic_worker', 'client': client})

    def apply(self, plan):
        return self.call('worker_connect', {'mode': 'execute', 'plan_id': plan['plan_id']})

    def test_project_merge_keeps_unrelated_and_assignments_are_dynamic(self):
        config = self.a / '.codex' / 'config.toml'; config.parent.mkdir()
        original = b'# User comment\nmodel = "synthetic-model"\n[mcp_servers.other]\ncommand = "other"\n'
        config.write_bytes(original)
        preview = self.plan('codex')
        self.assertEqual((preview['project_name'], preview['display_name'], preview['role'], preview['task_id']),
                         ('Synthetic glider project', 'author', 'worker', 'copy'))
        result = self.apply(preview)
        self.assertFalse(result['native_loading_verified'])
        invite = (self.a / '.taskcarry/member-author/JOIN.md').read_text(encoding='utf-8')
        self.assertIn('信任此文件夹', invite)
        self.assertIn(str(self.a), invite)
        self.assertIn('trust this folder', result['next_step'])
        self.assertIn('synthetic_worker', result['next_step'])
        raw = config.read_bytes(); self.assertTrue(raw.startswith(original))
        data = tomllib.loads(raw.decode())
        self.assertEqual('other', data['mcp_servers']['other']['command'])
        self.assertEqual('synthetic-model', data['model'])
        launch = data['mcp_servers']['synthetic_worker']
        self.assertIn('--binding', launch['args']); self.assertNotIn('--revision', launch['args'])
        self.bind('author', 'copy', self.a, share_project=False)
        # No regeneration/restart for task/permission revision. The generated
        # command starts the selected package and reads the current binding.
        requests = [ {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
                      'protocolVersion': '2025-11-25', 'clientInfo': {'name': 'synthetic', 'version': '1'}, 'capabilities': {}}},
                     {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
                      'name': 'taskcarry_identify', 'arguments': {}}},
                     {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {
                      'name': 'taskcarry_member_lookup', 'arguments': {'query': 'Designer'}}} ]
        proc = subprocess.run([launch['command'], *launch['args']], input=''.join(json.dumps(x) + '\n' for x in requests),
                              capture_output=True, text=True, cwd=self.b, timeout=30)
        self.assertEqual(0, proc.returncode, proc.stderr)
        responses = {r['id']: r for r in map(json.loads, proc.stdout.splitlines())}
        value = responses[2]['result']['structuredContent']['result']
        self.assertEqual(2, value['binding_revision']); self.assertEqual('worker', value['effective_role'])
        member = responses[3]['result']['structuredContent']['result']
        self.assertEqual((member['state'], member['items'][0]['binding_id']), ('matched', 'designer'))
        self.assertEqual(raw, config.read_bytes())

    def test_existing_unmanaged_server_and_modified_generated_file_preserved(self):
        config = self.a / '.codex' / 'config.toml'; config.parent.mkdir()
        config.write_text('[mcp_servers.synthetic_worker]\ncommand = "user-tool"\n', encoding='utf-8')
        before = config.read_bytes()
        with self.assertRaises(GovernanceError): self.plan('codex')
        self.assertEqual(before, config.read_bytes())
        self.apply(self.plan())
        generated = self.a / '.taskcarry/member-author/JOIN.md'
        generated.write_bytes(b'User amended role')
        with self.assertRaises(GovernanceError): self.plan()
        self.assertEqual(b'User amended role', generated.read_bytes())

    def test_postplan_change_is_preserved_before_writing_any_material(self):
        plan = self.plan()
        target = self.a / '.taskcarry/member-author/mcp.json'
        target.parent.mkdir(parents=True); target.write_bytes(b'User settings')
        with self.assertRaises(GovernanceError) as caught: self.apply(plan)
        self.assertEqual('CONNECTION_CONFIG_CHANGED', caught.exception.code)
        self.assertFalse((self.a / '.taskcarry/member-author/JOIN.md').exists())
        self.assertEqual(b'User settings', target.read_bytes())

    def test_interrupted_receipt_reuses_exact_files(self):
        plan = self.plan(); original = Store.put
        def fail_receipt(store, collection, key, value):
            if collection == 'worker_connections': raise OSError('Synthetic interruption')
            return original(store, collection, key, value)
        with patch.object(Store, 'put', fail_receipt), self.assertRaises(OSError): self.apply(plan)
        target = self.a / '.taskcarry/member-author/mcp.json'; before = target.read_bytes()
        result = self.apply(plan)
        self.assertTrue(result['effects_executed']); self.assertEqual(before, target.read_bytes())
        self.assertIsNotNone(self.core.store.get('worker_connections', 'author:author'))

    def test_worker_cannot_generate_another_connection(self):
        with self.assertRaises(GovernanceError) as caught:
            self.call('worker_connect', {'mode': 'plan', 'binding_id': 'designer', 'workspace_id': 'designer',
                                         'role': 'governor'}, self.author)
        self.assertEqual('WORKER_ACTION_DENIED', caught.exception.code)
