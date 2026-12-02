"""Independent projects, roles and configuration choices on one synthetic installation."""
import json
from pathlib import Path
import secrets
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from taskcarry import member_join
from taskcarry.member_routing import member_server, read_route, verify_member
from taskcarry.mcp import tools_list
from taskcarry.store import GovernanceError
from tests.test_worker_channel import WorkerFixture


class WorkBuddyRoutingTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / 'validation/local'
        base.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / 'work'
        self.work.mkdir()
        self.home = self.root / 'home'
        self.user = self.home / '.workbuddy/mcp.json'
        self.user.parent.mkdir(parents=True)
        self.token = secrets.token_urlsafe(32)

    def preview(self, project='studio-a', member='editor', workspace=None, **options):
        offer = dict(schema='taskcarry.worker-invite.v2', project='Studio', project_id=project, binding_id=member,
                     binding_revision=1, role='worker', role_label='Editor', task_id='guide', expires_at=None,
                     membership_expires_at=None, endpoint='https://studio.example.test/mcp')
        def fetch(url, confirmation=None):
            result = dict(offer=offer, offer_id=member_join.fingerprint(offer))
            if confirmation:
                result['access_token'] = self.token
            return result
        args = dict(invitation='https://studio.example.test/join', fetch=fetch, home=self.home, **options)
        root = workspace or self.work
        plan = member_join.join_workspace(root, **args)
        return plan, lambda: member_join.join_workspace(root, mode='execute', plan_id=plan['plan_id'], **args)

    def test_workspace_default_rule_and_native_identity_comparison(self):
        raw = b'{"mcpServers":{"other":{"command":"elsewhere"}}}'
        self.user.write_bytes(raw)
        instructions = self.work / 'AGENTS.md'
        instructions.write_bytes(b'# Existing instructions\r\n')
        plan, apply = self.preview()
        self.assertEqual(('project', 'workspace_default'), (plan['settings_scope'], plan['scope_reason']))
        self.assertEqual(set(self.work.iterdir()), {instructions})
        result = apply()
        self.assertFalse(apply()['effects_executed'])
        self.assertEqual(self.user.read_bytes(), raw)
        self.assertTrue(instructions.read_bytes().startswith(b'# Existing instructions\r\n'))
        self.assertIn(result['server'], instructions.read_text())
        role = dict(project_id='studio-a', binding_id='editor', access='worker', task_id='guide')
        self.assertEqual(verify_member(self.work, server=result['server'], observed=role)['state'], 'matched')
        for change in (dict(project_id='studio-b'), dict(binding_id='artist'), dict(task_id='other'), dict(access='governor')):
            with self.assertRaisesRegex(ValueError, 'does not match'):
                verify_member(self.work, server=result['server'], observed={**role, **change})
        self.assertNotIn(self.token, (self.work/plan['route']).read_text())

    def test_two_similarly_named_projects_and_two_roles_share_user_settings(self):
        first, install = self.preview(settings_scope='user')
        install()
        before = json.loads(self.user.read_text())['mcpServers'][first['server']]
        for project, role in [('studio-b', 'editor'), ('studio-b', 'artist')]:
            desk = self.root / (project + role)
            desk.mkdir()
            plan, apply = self.preview(project, role, desk)
            self.assertEqual((plan['settings_scope'], plan['scope_reason']), ('user', 'previous_member_in_user_settings'))
            apply()
            self.assertFalse((desk/'.workbuddy/mcp.json').exists())
            self.assertEqual(read_route(desk, plan['server'])['binding_id'], role)
        servers = json.loads(self.user.read_text())['mcpServers']
        self.assertEqual(len(servers), 3)
        self.assertEqual(servers[first['server']], before)
        self.assertEqual(set(servers), {member_server(p, r) for p, r in
                         [('studio-a','editor'), ('studio-b','editor'), ('studio-b','artist')]})
        other = self.root/'explicit-project'; other.mkdir()
        plan, apply = self.preview('studio-c', workspace=other, settings_scope='project')
        apply()
        self.assertEqual(plan['settings_scope'], 'project')
        self.assertEqual(json.loads(self.user.read_text())['mcpServers'], servers)
        self.assertEqual(self.preview('studio-c', workspace=other)[0]['scope_reason'], 'saved_workspace_choice')

    def test_scope_change_after_preview_and_partial_write_preserve_originals(self):
        plan, apply = self.preview()
        old, install = self.preview('studio-z', 'designer', settings_scope='user')
        install()
        with self.assertRaisesRegex(ValueError, 'Preview again'):
            apply()
        plan, apply = self.preview()
        raw = self.user.read_bytes()
        existing_rule = (self.work/'AGENTS.md').read_bytes()
        original = member_join.atomic_write
        def fail_route(path, data):
            if path == self.work/plan['route']:
                raise OSError('synthetic interrupted installation')
            original(path, data)
        with patch.object(member_join, 'atomic_write', fail_route), self.assertRaises(OSError):
            apply()
        self.assertEqual(self.user.read_bytes(), raw)
        self.assertEqual((self.work/'AGENTS.md').read_bytes(), existing_rule)
        self.assertFalse((self.work/plan['route']).exists())
        self.assertTrue(apply()['effects_executed'])


class AntigravityRoutingTests(WorkerFixture):
    def test_legacy_alias_migrates_without_changing_membership_or_custom_settings(self):
        args = dict(binding_id='author', workspace_id='author', role='worker')
        old = member_server(self.pid, 'author')
        self.execute('worker_connect', {**args, 'client': 'fragment', 'server_name': old})
        entry = json.loads((self.a/'.taskcarry/member-author/mcp.json').read_bytes())['mcpServers'][old]
        config = self.a/'.agents/mcp_config.json'
        config.write_text(json.dumps({'mcpServers': {old: entry, 'other': {'command':'keep'}}}), encoding='utf-8')
        rule = self.a/'AGENTS.md'
        legacy_text = (f'<!-- taskcarry-member: {old} -->\nWhen this chat is assigned to `{old}`, use only that TaskCarry '
                       f'connection. Read `.taskcarry/member-routes/{old}.json` in this workspace. On joining, reloading or '
                       'switching projects, compare the native role readback with this route using `member_verify` before '
                       'sharing or writing. If it differs, stop and reselect the assigned connection. Other visible '
                       'servers may belong to another chat.\n')
        rule.write_bytes(b'Custom before\r\n' + legacy_text.replace('\n','\r\n').encode() + b'Custom after\r\n')
        custom_skill = self.a/'.agents/skills/taskcarry-project-setup/SKILL.md'
        custom_skill.write_bytes(b'Custom skill')

        params = {**args, 'client':'antigravity'}
        with self.assertRaises(GovernanceError) as failure:
            self.call('worker_connect', {**params, 'mode':'plan', 'server_name':old})
        self.assertEqual(failure.exception.code, 'CONNECTION_NAME_TOO_LONG')
        with self.subTest('a user-edited tool filter is preserved'):
            prior = config.read_bytes()
            restricted = json.loads(prior)
            restricted['mcpServers'][old]['disabledTools'] = ['taskcarry_discussion_update']
            config.write_text(json.dumps(restricted), encoding='utf-8')
            with self.assertRaises(GovernanceError):
                self.call('worker_connect', {**params,'mode':'plan'})
            self.assertEqual(json.loads(config.read_bytes()), restricted)
            config.write_bytes(prior)
        plan = self.call('worker_connect', {**params,'mode':'plan'})
        self.assertIn(custom_skill.relative_to(self.a).as_posix(), plan['preserved_skills'])
        server = self.call('worker_connect', {'mode':'execute','plan_id':plan['plan_id']})['server']
        self.assertEqual(json.loads(config.read_bytes())['mcpServers'], {server:entry,'other':{'command':'keep'}})
        self.assertEqual(verify_member(self.a, server=server, observed=self.call('worker_brief', {'section':'role'},
                                                                                self.author))['state'], 'matched')
        self.assertEqual(custom_skill.read_bytes(), b'Custom skill')
        rule_bytes = rule.read_bytes()
        self.assertTrue(rule_bytes.startswith(b'Custom before\r\n') and rule_bytes.endswith(b'Custom after\r\n'))
        self.assertNotIn(old.encode(), rule_bytes)
        self.assertIn(b'local `member_verify` CLI', rule_bytes)
        self.assertEqual(self.execute('worker_connect',params)['server'], server)
        self.assertEqual(rule.read_bytes(), rule_bytes)

    def test_per_workspace_launch_two_roles_and_verify_actual_stdio_tool(self):
        names = []
        for binding, workspace in [('author', self.a), ('designer', self.b)]:
            config = workspace/'.agents/mcp_config.json'
            config.parent.mkdir()
            config.write_text('{"theme":"custom","mcpServers":{"other":{"command":"custom"}}}')
            args = dict(binding_id=binding, workspace_id=binding, role='worker', client='antigravity')
            result = self.execute('worker_connect', args)
            server = result['server']
            self.assertTrue(all(len(f"mcp_{server}_{item['name']}") <= 64 for item in tools_list(self.author)))
            names.append(server)
            value = json.loads(config.read_bytes())
            self.assertEqual(value['theme'], 'custom')
            self.assertEqual(value['mcpServers']['other'], {'command':'custom'})
            self.assertEqual(set(value['mcpServers']), {'other', server})
            self.assertEqual(self.execute('worker_connect', args)['server'], server)
            self.assertIn(server, (workspace/'AGENTS.md').read_text())
            cmd = value['mcpServers'][server]
            request = {'jsonrpc':'2.0', 'id':7, 'method':'tools/call',
                       'params': {'name':'taskcarry_worker_brief','arguments':{'section':'role'}}}
            init = {'jsonrpc':'2.0','id':1,'method':'initialize','params':{
                    'protocolVersion':'2025-11-25','clientInfo':{'name':'fixture','version':'1'},'capabilities':{}}}
            proc = subprocess.run([cmd['command'], *cmd['args']], cwd=workspace, input=json.dumps(init)+'\n'+json.dumps(request)+'\n',
                                  text=True, capture_output=True, encoding='utf-8', check=True, timeout=30)
            observed = json.loads(proc.stdout.splitlines()[-1])['result']['structuredContent']['result']
            self.assertEqual(verify_member(workspace, server=server, observed=observed)['binding_id'], binding)
            with self.assertRaises(ValueError):
                verify_member(workspace, server=server, observed={**observed, 'binding_id':'different'})
        self.assertNotEqual(*names)
