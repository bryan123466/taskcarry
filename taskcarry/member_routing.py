"""Select and verify the member connection for a working chat."""
import hashlib
import json
import os
from pathlib import Path
import re

from .setup import encoded, is_link, safe_target, validate_server_name


def member_server(project_id, binding_id, *, client=None):
    digest = hashlib.sha256(encoded([project_id, binding_id])).hexdigest()
    prefix = 'taskcarry-' if client == 'antigravity' else 'taskcarry-member-'
    return prefix + digest[:16]


def route_path(server):
    return '.taskcarry/member-routes/' + validate_server_name(server) + '.json'


def member_load_step(server, native_tool):
    return (f'In the original work folder, call {native_tool} through {server} and compare the project and '
            "role with the toolkit's local member_verify CLI action, passing that native role response "
            'as observed. A match means you can start work. If the new connection is missing '
            'or you are unsure it has loaded, fully quit and reopen the AI app (on Windows use Exit in '
            'the system tray if present; on macOS use Command-Q). Return to the same chat, accept the '
            'workspace or connection trust prompt if shown, and repeat the native identity check.')


def _route_paragraph(server, *, previous_wording=False):
    verify = ('`member_verify`' if previous_wording else
              "the toolkit's local `member_verify` CLI action with the native role response as `observed`")
    return (f'<!-- taskcarry-member: {server} -->\nWhen this chat is assigned to `{server}`, use only that TaskCarry '
            f'connection. Read `{route_path(server)}` in this workspace. On joining, reloading or '
            f'switching projects, compare the native role readback with this route using {verify} '
            'before sharing or writing. If it differs, stop and reselect the '
            'assigned connection. Other visible servers may belong to another chat.\n').encode()


def _replace_route_rule(raw, server, replacement):
    marker = f'<!-- taskcarry-member: {server} -->'.encode()
    if marker not in raw:
        return raw
    newline = b'\r\n' if marker + b'\r\n' in raw else b'\n'
    for wording in (_route_paragraph(server), _route_paragraph(server, previous_wording=True)):
        old = wording.replace(b'\n', newline)
        if raw.count(marker) == 1 and old in raw:
            return raw.replace(old, replacement.replace(b'\n', newline), 1)
    raise ValueError('The existing workspace member rule was edited. Preserve it and review the difference.')


def workspace_rule(raw, server, *, previous_server=None):
    """Replace only a recognized generated paragraph, preserving surrounding user bytes."""
    raw = raw or b''
    raw.decode('utf-8-sig')
    paragraph = _route_paragraph(server)
    marker = paragraph.split(b'\n', 1)[0]
    if previous_server and previous_server != server:
        raw = _replace_route_rule(raw, previous_server, b'' if marker in raw else paragraph)
    if marker in raw:
        return _replace_route_rule(raw, server, paragraph)
    return raw + (b'\n\n' if raw else b'') + paragraph


def host_directory(edition, home=None):
    if edition not in ('workbuddy', 'workbuddy-ai'):
        raise ValueError('Choose the installed WorkBuddy desktop edition.')
    override = os.environ.get('WORKBUDDY_CONFIG_DIR') if home is None else None
    base = Path(override) if override else (Path.home() if home is None else Path(home)) / ('.' + edition)
    if not base.is_absolute() or any(is_link(p) for p in (base, *base.parents)):
        raise ValueError('Choose a regular local WorkBuddy settings directory.')
    return base


def configuration_bytes(target):
    if not target.exists():
        return None
    if not target.is_file() or target.stat().st_size > 1024 * 1024:
        raise ValueError('Existing MCP configuration cannot be safely merged.')
    return target.read_bytes()


def parse_configuration(raw):
    config = json.loads(raw.decode('utf-8-sig')) if raw is not None else {}
    if not isinstance(config, dict) or not isinstance(config.get('mcpServers', {}), dict):
        raise ValueError('Preserve the existing MCP configuration and review its format.')
    return config


def read_configuration(target):
    return parse_configuration(configuration_bytes(target))


def workbuddy_scope(requested, prior, host, server):
    if requested in ('project', 'user'):
        return requested, 'explicit_choice'
    if requested != 'auto':
        raise ValueError('Choose auto, project or user for WorkBuddy settings.')
    if prior.get('settings_scope') in ('project', 'user'):
        return prior['settings_scope'], 'saved_workspace_choice'
    user_config = safe_target(host, 'mcp.json')
    try:
        servers = read_configuration(user_config).get('mcpServers', {})
    except (OSError, ValueError):
        return 'project', 'existing_user_settings_unreadable'
    for name in sorted(servers, key=lambda item: item != server):
        entry = servers[name]
        if (re.fullmatch(r'taskcarry-member-[a-f0-9]{16}', name) and isinstance(entry, dict)
                and entry.get('type') == 'streamableHttp' and str(entry.get('url', '')).startswith('https://')
                and str(entry.get('url')).endswith('/mcp') and isinstance(entry.get('headers'), dict)
                and re.fullmatch(r'Bearer [A-Za-z0-9_-]{32,128}', str(entry['headers'].get('Authorization', '')))):
            if name == server:
                return 'user', 'existing_user_member_connector'
            return 'user', 'previous_member_in_user_settings'
    return 'project', 'workspace_default'


def connector_path(root, host, scope):
    return safe_target(host, 'mcp.json') if scope == 'user' else safe_target(root, '.workbuddy/mcp.json')


def read_route(root, server):
    path = safe_target(root, route_path(server))
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size > 16384:
        raise ValueError('The workspace member route is invalid.')
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if (not isinstance(data, dict) or data.get('server') != server or
            not all(isinstance(data.get(k), str) and data[k] for k in ('project_id', 'binding_id', 'role'))):
        raise ValueError('The workspace member route is invalid.')
    return data


def verify_member(workspace, *, server, observed):
    route = read_route(Path(workspace).resolve(strict=True), server)
    if not route or not isinstance(observed, dict):
        raise ValueError('Supply the member route and the identity returned by the native connector.')
    fields = {'project_id': observed.get('project_id'), 'binding_id': observed.get('binding_id'),
              'role': observed.get('effective_role', observed.get('access'))}
    if route.get('transport') == 'https':
        fields['task_id'] = observed.get('task_id')
    if any(route.get(k) != value for k, value in fields.items()):
        raise ValueError('The native readback does not match this workspace member. Select the assigned connection before writing.')
    return {'state': 'matched', 'server': server, **fields, 'read_only': True, 'effects_executed': False}
