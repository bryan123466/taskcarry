"""Configure one WorkBuddy conversation in its working folder without creating another ledger."""
import base64
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys

from .member_join import checked_url, fingerprint, read_configuration
from .member_routing import connector_path, host_directory, read_route, workbuddy_scope
from .setup import atomic_write, encoded, safe_target, setup_lock
from .workbuddy_capture import CONFIG, EVENTS, STATUS, device_call, note, ordinary, read_json, session_id


def workspace_session(root, host, requested):
    if requested != 'auto':
        if session_id(requested):
            return requested
        raise ValueError('Use the native ID of this WorkBuddy chat.')
    for name in ('WORKBUDDY_SESSION_ID', 'CODEBUDDY_SESSION_ID'):
        native = os.environ.get(name)
        if session_id(native):
            return native
    # Only look under the selected workspace's project-folder name. An
    # unfamiliar layout requires an explicit host ID, never a guess from text.
    slugs = set()
    for raw in {str(root), root.as_posix()}:
        slugs.add(re.sub(r'[^\w-]', '-', raw).casefold())
        slugs.add(re.sub(r'[/\\:]', '-', raw).casefold())
        slugs.add(hashlib.sha256(raw.encode()).hexdigest())
    projects = host / 'projects'
    candidates = set()
    if projects.is_dir() and ordinary(projects):
        for directory in projects.iterdir():
            if directory.name.casefold() not in slugs or not ordinary(directory) or not directory.is_dir():
                continue
            for path in directory.glob('*.jsonl'):
                if not session_id(path.stem) or not ordinary(path) or not path.is_file():
                    continue
                with path.open('rb') as stream:
                    prefix = stream.read(131072)
                for line in prefix.splitlines()[:24]:
                    try:
                        row = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if isinstance(row, dict) and isinstance(row.get('cwd'), str) and Path(row['cwd']) == root:
                        if row.get('sessionId', path.stem) == path.stem:
                            candidates.add(path.stem)
                        break
    if len(candidates) != 1:
        raise ValueError("Supply this chat's native session_id from WorkBuddy. This folder has no unique matching session.")
    return candidates.pop()


def hook_command(root):
    location = base64.urlsafe_b64encode(str(root).encode('utf-8')).decode('ascii')
    args = '-I -B -X utf8 -m taskcarry.workbuddy_capture --workspace64 ' + location
    if os.name != 'nt':
        return shlex.quote(sys.executable) + ' ' + args
    # WorkBuddy can launch commands through different Windows shells. Do not
    # interpolate user paths in them; preserve the callback's byte streams.
    executable = sys.executable.replace("'", "''")
    script = ("$p=New-Object System.Diagnostics.ProcessStartInfo;"
              "$p.UseShellExecute=$false;$p.FileName='" + executable + "';$p.Arguments='" + args + "';"
              "$c=[System.Diagnostics.Process]::Start($p);$c.WaitForExit();exit $c.ExitCode")
    script64 = base64.b64encode(script.encode('utf-16le')).decode('ascii')
    return 'powershell.exe -NoLogo -NoProfile -NonInteractive -EncodedCommand ' + script64


def contents(path):
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError('Existing settings cannot be safely merged.')
    return path.read_bytes()


def hook_settings(raw, command, previous, enable):
    value = json.loads(raw.decode('utf-8-sig')) if raw is not None else {}
    if not isinstance(value, dict) or not isinstance(value.get('hooks', {}), dict):
        raise ValueError('Preserve existing WorkBuddy settings and review their format.')
    hooks = value.setdefault('hooks', {})
    def group(cmd):
        return {'matcher':'', 'hooks':[{'type':'command', 'command':cmd}]}
    for event in EVENTS:
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError('Preserve existing hook groups and review their format.')
        keep = [g for g in groups if g != group(command) and (not previous or g != group(previous))]
        if enable:
            keep.append(group(command))
        if keep or event in hooks:
            hooks[event] = keep
    if raw is not None and value == json.loads(raw.decode('utf-8-sig')):
        return raw
    return encoded(value) + b'\n'


def configure(workspace, *, mode='plan', server=None, conversation_id='auto', settings_scope='auto',
              edition='workbuddy', plan_id=None, home=None, call=device_call):
    selected = Path(workspace).absolute()
    if not ordinary(selected) or not selected.is_dir() or selected in (Path.home(), Path(selected.anchor)):
        raise ValueError("Select the working chat's own ordinary folder.")
    root = selected.resolve()
    local = safe_target(root, CONFIG)
    prior = read_json(local) if local.is_file() else {}
    if mode == 'status':
        status = safe_target(root, STATUS)
        return {'configured':bool(prior), 'session_id':prior.get('session_id'),
                'server':prior.get('server'), 'settings_scope':prior.get('settings_scope'),
                'last_event':read_json(status) if status.is_file() else None}
    if mode not in ('plan','execute') or settings_scope not in ('auto','project','user'):
        raise ValueError('Preview the project or user WorkBuddy settings before applying them.')
    host = host_directory(edition, home)
    sid = workspace_session(root, host, conversation_id)
    if not isinstance(server, str) or not re.fullmatch('taskcarry-member-[a-f0-9]{16}', server):
        raise ValueError('Use the exact server name returned by join_worker.')
    route = read_route(root, server)
    if route and route.get('edition') != edition:
        raise ValueError('Use the WorkBuddy edition selected for this invitation.')
    settings_scope, reason = workbuddy_scope(settings_scope, prior or route, host, server)
    target = connector_path(root, host, route.get('settings_scope', 'project'))
    entry = read_configuration(target).get('mcpServers', {}).get(server) or {}
    endpoint = entry.get('url', '')
    if not isinstance(endpoint, str) or not endpoint.endswith('/mcp'):
        raise ValueError('Join the invited team from this work folder first.')
    checked_url(endpoint[:-4] + '/join')
    if prior and (prior.get('session_id'), prior.get('server'), prior.get('host_home')) != (sid, server, str(host)):
        raise ValueError('This folder already belongs to a different chat. Select its own working folder.')
    command = hook_command(root)
    cfg = dict(server=server, endpoint=endpoint, session_id=sid, host_home=str(host),
               settings_scope=settings_scope, command=command)

    def prepare():
        if read_configuration(target).get('mcpServers', {}).get(server) != entry:
            raise ValueError('The project member connection changed. Preview again.')
        old_cfg = contents(local)
        if (json.loads(old_cfg) if old_cfg else {}) != prior:
            raise ValueError('The selected chat changed. Preview again.')
        targets = []
        scopes = {settings_scope}
        if prior:
            scopes.add(prior['settings_scope'])
        for scope in sorted(scopes):
            path = (safe_target(root, '.workbuddy/settings.json') if scope == 'project'
                    else safe_target(host, 'settings.json'))
            old = contents(path)
            if old is not None or scope == settings_scope:
                targets.append((path, old, hook_settings(old, command, prior.get('command'), scope == settings_scope)))
        effective_mcp = connector_path(root, host, settings_scope)
        if effective_mcp != target:
            old = contents(effective_mcp)
            existing = read_configuration(effective_mcp)
            servers = existing.setdefault('mcpServers', {})
            if server in servers and servers[server] != entry:
                raise ValueError('The installed connector differs. Preserve it and review the connection.')
            if server in servers:
                new = old
            else:
                servers[server] = entry
                new = encoded(existing) + b'\n'
            targets.append((effective_mcp, old, new))
        targets.append((local, old_cfg, encoded(cfg)))
        basis = [(str(path), hashlib.sha256(new).hexdigest()) for path, old, new in targets]
        return [(p, a, b) for p, a, b in targets if a != b], fingerprint([cfg, fingerprint(entry), basis])

    edits, plan = prepare()
    summary = {'server':server, 'session_id':sid, 'settings_scope':settings_scope, 'scope_reason':reason,
               'targets':[str(p) for p,_,_ in edits], 'plan_id':plan}
    if mode == 'plan':
        return {**summary, 'state':'planned', 'effects_executed':False}
    if plan != plan_id:
        raise ValueError('Preview the current WorkBuddy settings before applying them.')
    with ExitStack() as stack:
        stack.enter_context(setup_lock(root))
        if 'user' in (settings_scope, prior.get('settings_scope')):
            stack.enter_context(setup_lock(host))
        edits, current = prepare()
        if current != plan_id:
            raise ValueError('WorkBuddy settings changed. Preview again.')
        written = []
        try:
            for path, old, new in edits:
                if contents(path) != old:
                    raise ValueError('WorkBuddy settings changed while applying them.')
                atomic_write(path, new)
                written.append((path, old, new))
        except Exception:
            for path, old, new in reversed(written):
                if contents(path) == new:
                    if old is None:
                        path.unlink()
                    else:
                        atomic_write(path, old)
            raise
    # Repeating registration is safe if the response was lost after writing
    # the local settings. It never changes an existing board consent.
    try:
        state = call(root, cfg, 'register')
    except (OSError, ValueError):
        note(root, 'registration_pending')
        return {**summary, 'state':'registration_pending', 'effects_executed':bool(edits),
                'native_loading_verified':False,
                'next_step':'Local settings are in place. Restore the member connection, then preview and retry.'}
    if not safe_target(root, STATUS).is_file() or read_json(safe_target(root, STATUS)).get('status') == 'registration_pending':
        note(root, 'registered')
    return {**summary, 'state':'registered', 'effects_executed':True, 'sharing':state['state'],
            'conversation_id':state['conversation_id'], 'native_loading_verified':False}
