"""Reviewed stable-role launch materials, preserving unrelated client settings."""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

from .core import _id, read_file_bytes
from .exchange_packets import require, sha
from .member_routing import member_load_step, member_server, read_configuration, read_route, route_path, workspace_rule
from .setup import mcp_launch_args, safe_target, atomic_write, validate_server_name, skill_files, codex_trust_step, entry_diagnostics
from .worker_channel import Caller, WorkerChannel, allowed_tools, packed, fingerprint


def launch(control, binding_id=None, role=None, project_id=None, offline=False):
    args = mcp_launch_args(control)
    if offline:
        args[-1:-1] = ['--offline']
    else:
        args[-1:-1] = ['--binding', binding_id, '--role', role, '--project-id', project_id]
    return {'command': sys.executable, 'args': args}


def fragments(control, server, binding_id=None, role=None, project_id=None, offline=False):
    command = launch(control, binding_id, role, project_id, offline)
    quote = lambda x: json.dumps(x, ensure_ascii=False)
    toml = ('[mcp_servers.' + server + ']\ncommand = ' + quote(command['command']) + '\nargs = ['
            + ', '.join(quote(x) for x in command['args']) + ']\n').encode('utf-8')
    raw = packed({'mcpServers': {server: command}})
    return toml, raw, command


class RoleConnection:
    def __init__(self, channel):
        self.channel, self.store = channel, channel.store

    def invoke(self, mode, plan_id=None, binding_id=None, workspace_id=None, role=None, server_name=None, client='fragment'):
        self.channel._governor()
        if mode == 'execute':
            return self.channel._execute('worker_connect', plan_id)
        require(mode == 'plan', 'Use plan or execute.')
        _id(binding_id, 'Binding'); _id(workspace_id, 'Workspace')
        previous = self.store.get('worker_connections', binding_id + ':' + workspace_id) or {}
        default_server = member_server(self.channel.project_id, binding_id, client=client)
        legacy_server = member_server(self.channel.project_id, binding_id)
        if server_name is None:
            original = previous.get('server') if previous.get('client') == client else None
            server_name = default_server if not original or original == legacy_server else original
        validate_server_name(server_name)
        require(role in {'governor', 'worker', 'reader'}, 'Choose an explicit role ceiling.')
        member = WorkerChannel(self.channel.core.root, Caller(binding_id, role, self.channel.project_id))
        member.core.store = member.store = self.store; member._auth('identify')
        require(member.binding['role'] == role, 'Role ceiling exceeds the effective assigned role.')
        assignment = next((x for x in member.binding['assignments'] if x['workspace_id'] == workspace_id), None)
        require(assignment is not None, 'The target directory must be assigned to this member.')
        root, _ = member._assignment(assignment['task_id'], workspace_id)
        require(root != Path.home().resolve() and root.name.casefold() != '.codex', 'Choose a project directory, not user-level configuration.')
        route = dict(project_id=self.channel.project_id, binding_id=binding_id, role=role, transport='stdio',
                     workspace_id=workspace_id)
        retiring = None
        if client == 'antigravity':
            require(all(len(f'mcp_{server_name}_taskcarry_{action}') <= 64 for action in allowed_tools(member.caller)),
                    'The connection name is too long for the qualified Antigravity tool names. Use the generated name or a shorter alias.',
                    'CONNECTION_NAME_TOO_LONG')
            if (server_name == default_server
                    and read_route(root, legacy_server) == {**route, 'server': legacy_server}):
                retiring = legacy_server
        toml, raw, command = fragments(self.channel.core.root, server_name, binding_id, role, self.channel.project_id)
        prefix = '.taskcarry/member-' + binding_id + '/'
        files = {prefix + 'codex.mcp.toml': toml, prefix + 'mcp.json': raw,
                 route_path(server_name): packed({**route, 'server': server_name}),
                 prefix + 'JOIN.md': ('# Join the existing project\n\n'
                    'Use the generated connection for this member; keep the original conversation and task.\n'
                    f'Project: {self.channel.project_id}\nMember: {binding_id}\nRole ceiling: {role}\n\n'
                    f'If you use Codex, follow these steps. {codex_trust_step(root)}\n'
                    f'使用 Codex 时，请将邀请指定的工作目录 `{root}` 作为项目打开。若提示信任此文件夹，'
                    f'请选择信任，再回到原对话调用 `{server_name}` 核对自己的岗位。如果仍找不到服务，'
                    '重新加载项目连接后再试。\n\n'
                    'After applying the connection and any required client reload, call native identify, worker_brief '
                    '(role/tasks/sources), and source_read for the exact current sources. Report actual returned identities '
                    'and missing evidence. Configuration files alone do not prove native loading.\n'
                    'Assignments are checked on each call; ordinary task changes do not require client configuration edits.\n'
                    'Work inside assigned directories. Preserve existing task, staged files and work in progress. '
                    'Share selected exact sources, hand back their revisions, then read the governor disposition. '
                    'A checkpoint is not delivery; receipt is not business acceptance. User drives work; scheduling is optional.\n').encode('utf-8')}
        # Skills come from this selected package, with their original paths. Never
        # overwrite a user's modified copy just to generate a role connection.
        skills = skill_files()
        files.update(skills)
        file_records = []
        preserved_skills = []
        for relative, data in files.items():
            target = safe_target(root, relative)
            before = read_file_bytes(target) if target.exists() else None
            prior_hash = previous.get('files', {}).get(relative)
            if retiring and relative in skills and before not in (None, data) and prior_hash != sha(before):
                preserved_skills.append(relative)
                continue
            require(before is None or before == data or prior_hash == sha(before),
                    'A generated file has user changes; preserve it and review the conflict.', 'CONNECTION_CONFLICT')
            file_records.append({'path': relative, 'before': sha(before) if before is not None else None,
                                 'object': self.channel.core._snapshot(data)})
        if client == 'codex':
            target = safe_target(root, '.codex/config.toml')
            before = read_file_bytes(target, 1024 * 1024) if target.exists() else b''
            try:
                existing = tomllib.loads(before.decode('utf-8-sig')) if before else {}
                servers = existing.get('mcp_servers', {})
                require(isinstance(servers, dict), 'Invalid MCP table.', 'CONNECTION_CONFLICT')
                if server_name not in servers:
                    after = before + (b'\n' if before and not before.endswith(b'\n') else b'') + toml
                elif servers[server_name] == command:
                    after = before
                else:
                    old_fragment = previous.get('fragment', '').encode('utf-8')
                    require(old_fragment and before.count(old_fragment) == 1 and previous.get('server') == server_name,
                            'The existing server block is not an unchanged managed block.', 'CONNECTION_CONFLICT')
                    after = before.replace(old_fragment, toml, 1)
                expected = {**existing, 'mcp_servers': {**servers, server_name: command}}
                require(tomllib.loads(after.decode('utf-8-sig')) == expected,
                        'Connection merge would change other settings.', 'CONNECTION_CONFLICT')
            except (ValueError, UnicodeError) as exc:
                from .store import GovernanceError
                raise GovernanceError('CONNECTION_CONFLICT', 'Keep the existing invalid or incompatible TOML unchanged.') from exc
            file_records.append({'path': '.codex/config.toml', 'before': sha(before) if target.exists() else None,
                                 'object': self.channel.core._snapshot(after)})
        elif client == 'antigravity':
            relative = '.agents/mcp_config.json'
            target = safe_target(root, relative)
            before = read_file_bytes(target, 1024 * 1024) if target.exists() else None
            existing = read_configuration(target)
            servers = existing.setdefault('mcpServers', {})
            renamed = retiring in servers
            if renamed:
                prior_commands = tomllib.loads(previous.get('fragment', '')).get('mcp_servers', {})
                require(servers[retiring] == command or servers[retiring] == prior_commands.get(retiring),
                        'The old workspace connection was customized. Preserve it and review the rename.',
                        'CONNECTION_CONFLICT')
                del servers[retiring]
            if server_name in servers and servers[server_name] != command:
                old = tomllib.loads(previous.get('fragment', '')).get('mcp_servers', {}).get(server_name)
                require(old is not None and old == servers[server_name],
                        'The existing workspace connector differs. Preserve it and review the conflict.', 'CONNECTION_CONFLICT')
            if not renamed and servers.get(server_name) == command:
                after = before
            else:
                servers[server_name] = command
                after = packed(existing) + b'\n'
            file_records.append({'path': relative, 'before': sha(before) if before is not None else None,
                                 'object': self.channel.core._snapshot(after)})
        else:
            require(client == 'fragment', 'Choose a project Codex/Antigravity connection or portable fragments.')
        if client in ('codex', 'antigravity'):
            target = safe_target(root, 'AGENTS.md')
            before = read_file_bytes(target, 1024 * 1024) if target.exists() else None
            file_records.append({'path': 'AGENTS.md', 'before': sha(before) if before is not None else None,
                                 'object': self.channel.core._snapshot(workspace_rule(before, server_name, previous_server=retiring))})
        payload = {'binding_id': binding_id, 'workspace_id': workspace_id, 'task_id': assignment['task_id'],
                   'role': role, 'server': server_name, 'client': client, 'files': file_records, 'fragment': toml.decode()}
        # Large skill payloads stay in the selected object store, not MCP text.
        manifest = self.channel.core._snapshot(packed(payload))
        self.store.put('worker_connection_materials', manifest['sha256'], {'manifest': manifest,
                       'files': file_records})
        result = self.channel._plan('worker_connect', {'manifest': manifest, 'binding_id': binding_id,
            'workspace_id': workspace_id, 'client': client, 'file_count': len(file_records)},
            {'member_revision': member.binding['revision']})
        result['files'] = [{'path': x['path'], 'before': x['before'],
                            'after': x['object']} for x in file_records]
        result.update(server=server_name, project_id=self.channel.project_id,
                      project_name=self.store.get('config', 'project')['name'], role=role,
                      display_name=member.binding.get('display_name') or binding_id, binding_id=binding_id,
                      task_id=assignment['task_id'], workspace=str(root), client=client,
                      entry_diagnostics=entry_diagnostics())
        if preserved_skills:
            result['preserved_skills'] = preserved_skills
        return result

    def apply(self, payload, guards):
        from .exchange_packets import parse
        blob = read_file_bytes(self.store.directory / 'objects' / payload['manifest']['sha256'])
        require(sha(blob) == payload['manifest']['sha256'], 'Connection material manifest changed.')
        plan = parse(blob)
        member = WorkerChannel(self.channel.core.root, Caller(plan['binding_id'], plan['role'], self.channel.project_id))
        member.core.store = member.store = self.store; member._auth('identify')
        require(member.binding['revision'] == guards['member_revision'], 'Member changed after connection planning.', 'WORKER_BINDING_CHANGED')
        root, _ = member._assignment(plan['task_id'], plan['workspace_id'])
        # Check every destination before any write. Exact already-applied files
        # allow an interrupted filesystem effect to finish its missing receipt.
        for entry in plan['files']:
            target = safe_target(root, entry['path'])
            current = sha(read_file_bytes(target, 1024 * 1024)) if target.exists() else None
            require(current in {entry['before'], entry['object']['sha256']},
                    'Preserve changes made after the connection plan.', 'CONNECTION_CONFIG_CHANGED')
        for entry in plan['files']:
            target = safe_target(root, entry['path'])
            data = read_file_bytes(self.store.directory / 'objects' / entry['object']['sha256'])
            require(sha(data) == entry['object']['sha256'] and len(data) == entry['object']['size'], 'Connection object mismatch.')
            current = sha(read_file_bytes(target, 1024 * 1024)) if target.exists() else None
            require(current in {entry['before'], entry['object']['sha256']}, 'Target changed during merge.', 'CONNECTION_CONFIG_CHANGED')
            if current != entry['object']['sha256']:
                target.parent.mkdir(parents=True, exist_ok=True); safe_target(root, entry['path'])
                atomic_write(target, data)
            require(sha(read_file_bytes(target, 1024 * 1024)) == entry['object']['sha256'], 'Connection file verification failed.')
        result = {'binding_id': plan['binding_id'], 'workspace_id': plan['workspace_id'], 'server': plan['server'],
                  'client': plan['client'], 'files': {x['path']: x['object']['sha256'] for x in plan['files']},
                  'fragment': plan['fragment']}
        self.store.put('worker_connections', plan['binding_id'] + ':' + plan['workspace_id'], result)
        next_step = member_load_step(plan['server'], 'native worker_brief (role)')
        if plan['client'] == 'codex':
            next_step = codex_trust_step(root) + ' ' + next_step
        elif plan['client'] == 'fragment':
            next_step = 'Apply the connection in your AI tool. If you use Codex, ' + codex_trust_step(root) + ' ' + next_step
        return {k: v for k, v in {**result, 'effects_executed': True, 'native_loading_verified': False,
                 'next_step': next_step}.items()
                if k not in {'fragment', 'files'}}
