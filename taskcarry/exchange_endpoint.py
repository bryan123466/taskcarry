"""Local last-known view and outbox, without a second project database."""
from __future__ import annotations

import re
from pathlib import Path

from .core import _id, read_file_bytes, validate_relative_path
from .exchange_packets import build, inspect, sha, require, git_source, read_git, parse, MAX_PACKET, MAX_OBJECT
from .recovery_files import normal, safe, atomic, lock
from .remote_transfer import _git, _out
from .worker_channel import WorkerChannel, packed, fingerprint, MEDIA
from .worker_contracts import validate_record, _relative_path
from .store import GovernanceError


def git_layer(root, path, layer):
    if layer == 'index':
        rows = _git(root, 'ls-files', '--stage', '-z', '--', path).stdout.split(b'\0')
        rows = [x for x in rows if x]
        require(len(rows) <= 1, 'Resolve conflicted index stages before selected capture.')
        if not rows:
            return None
        meta, actual = rows[0].split(b'\t', 1)
        mode, oid, stage = meta.decode().split()
        require(stage == '0' and actual.decode('utf-8') == path, 'Unexpected index path/stage.')
    else:
        row = _git(root, 'ls-tree', '-z', 'HEAD', '--', path).stdout.rstrip(b'\0')
        if not row:
            return None
        meta, actual = row.split(b'\t', 1)
        mode, kind, oid = meta.decode().split()
        require(kind == 'blob' and actual.decode('utf-8') == path, 'Unexpected HEAD path/type.')
    require(mode in {'100644', '100755'}, 'Linked Git files are not captured.')
    require(int(_out(root, 'cat-file', '-s', oid)) <= MAX_OBJECT, 'Selected Git layer too large.')
    return _git(root, 'cat-file', 'blob', oid).stdout, mode


def validate_preservation(value, objects):
    require(isinstance(value, dict) and set(value) == {'task_id', 'workspace_id', 'head_commit', 'files'},
            'Invalid selected preservation.')
    _id(value['task_id'], 'Task'); _id(value['workspace_id'], 'Workspace')
    require(value['head_commit'] is None or isinstance(value['head_commit'], str)
            and re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', value['head_commit']), 'Invalid captured HEAD.')
    require(isinstance(value['files'], list) and 1 <= len(value['files']) <= 100, 'Select bounded exact files.')
    seen = set()
    for entry in value['files']:
        require(set(entry) == {'path', 'head', 'index', 'worktree'}, 'Invalid captured layer entry.')
        _relative_path(entry['path'])
        require(entry['path'].casefold() not in seen, 'Duplicate or case-colliding selected paths.')
        seen.add(entry['path'].casefold())
        for layer in ('head', 'index', 'worktree'):
            item = entry[layer]
            if item is None:
                continue
            require(isinstance(item, dict) and set(item) == {'sha256', 'size', 'mode'}
                    and item['sha256'] in objects and type(item['size']) is int
                    and len(objects[item['sha256']]) == item['size'] and item['mode'] in {'100644', '100755'},
                    'Missing or invalid selected layer bytes.')


class ExchangeEndpoint:
    def __init__(self, root):
        self.root = normal(root)
        require(self.root.is_dir(), 'Choose an existing independent endpoint directory.')
        require(not (self.root / '.taskcarry' / 'state.sqlite3').exists(), 'Use an endpoint directory, not a project control.')
        self.meta = safe(self.root, '.taskcarry-endpoint')

    def _json(self, name):
        path = safe(self.meta, name)
        return parse(read_file_bytes(path, MAX_PACKET)) if path.exists() else None

    def config(self):
        value = self._json('connection.json')
        require(value is not None, 'Join a reviewed project view first.', 'ENDPOINT_NOT_JOINED')
        require(value['endpoint_identity'] == self._identity(), 'Endpoint was relocated; explicitly rejoin.', 'ENDPOINT_REBIND_REQUIRED')
        return value

    def _identity(self):
        return [str(self.root), self.root.stat().st_dev, self.root.stat().st_ino]

    def view(self):
        config = self.config()
        body, objects = inspect(read_file_bytes(safe(self.meta, 'packets/' + config['packet_sha256'] + '.zip'), MAX_PACKET),
                                config['packet_sha256'])
        return config, body, objects

    def _plan(self, operation, payload, review):
        body = {'operation': operation, 'endpoint_identity': self._identity(), 'payload': payload,
                'before': fingerprint(self._json('connection.json'))}
        key = 'ep-' + fingerprint(body)
        atomic(safe(self.meta, 'plans/' + key + '.json'), packed(body))
        return {'plan_id': key, 'operation': operation, 'review': review, 'effects_executed': False}

    def invoke(self, action, plan_id=None, repository=None, remote=None, input_ref=None, packet_path=None,
               commit=None, expected_sha256=None, project_id=None, binding_id=None, invitation_id=None,
               workspaces=None, sources=None, handbacks=None, reads=None, preservations=None, output_path=None,
               section=None, reference=None, cursor=None, limit=5, max_bytes=4096,
               task_id=None, workspace_id=None, path=None, experience_feedback=None):
        if action == 'inspect':
            return self.brief(section or 'overview', limit, cursor)
        if action == 'read':
            return self.read(reference, cursor, max_bytes)
        if action in {'join_plan', 'refresh_plan'}:
            previous = self._json('connection.json')
            if action == 'refresh_plan':
                previous = self.config()
                source = previous['source']
                mappings = previous['workspaces']
                project_id, binding_id, invitation_id = (previous[x] for x in ('project_id', 'binding_id', 'invitation_id'))
                require(not any(x is not None for x in (repository, remote, input_ref, packet_path, workspaces)),
                        'Refresh keeps the trusted connection and local workspace mapping.')
            else:
                require(previous is None, 'Keep the existing endpoint; use refresh for a new view.', 'ENDPOINT_ALREADY_JOINED')
                source = git_source(repository, remote, input_ref, packet_path)
                mappings = []
                for item in workspaces or []:
                    root = normal(item['path'])
                    require(root.is_dir() and root != self.root and not root.is_relative_to(self.meta),
                            'Choose an existing separate work directory.')
                    mappings.append({'workspace_id': _id(item['workspace_id'], 'Workspace'), 'path': str(root),
                                     'identity': [root.stat().st_dev, root.stat().st_ino]})
                require(mappings and len({x['workspace_id'] for x in mappings}) == len(mappings), 'Map each selected workspace once.')
            require(isinstance(expected_sha256, str) and re.fullmatch('[0-9a-f]{64}', expected_sha256),
                    'Supply the independently reviewed view packet SHA-256.')
            data, origin = read_git(source, commit)
            body, objects = inspect(data, expected_sha256)
            require(body['kind'] == 'view' and body['project_id'] == project_id and body['binding_id'] == binding_id
                    and body['invitation_id'] == invitation_id, 'View differs from the selected project/member/invitation.', 'EXCHANGE_MEMBER_MISMATCH')
            require(body['view_id'] == fingerprint({k: v for k, v in body.items() if k != 'view_id'}), 'View fingerprint mismatch.')
            binding = validate_record('binding', body['binding'])
            require(binding['role'] == 'worker' and binding['state'] == 'active'
                    and binding['binding_id'] == binding_id and binding['project_id'] == project_id, 'Invalid invited role.')
            allowed = {x['workspace_id'] for x in binding['assignments']}
            require(all(x['workspace_id'] in allowed for x in mappings), 'A local mapping is not assigned to this member.')
            for record in body['sources']:
                value = validate_record('source', record)
                require(value['project_id'] == project_id and value['content_sha256'] in objects
                        and len(objects[value['content_sha256']]) == value['size'], 'Invalid view source.')
            if 'experience' in body:
                from .experience_exchange import validate_view
                validate_view(body, objects)
            if previous:
                require(_git(source['repository'], 'merge-base', '--is-ancestor', previous['origin']['commit'], commit,
                             check=False).returncode == 0, 'View history moved backwards or diverged.', 'ENDPOINT_VIEW_ROLLBACK')
                _, old, _ = self.view()
                require(body['binding']['revision'] >= old['binding']['revision']
                        and body['invitation_revision'] >= old['invitation_revision'], 'View scope revision moved backwards.')
            config = {'format': 1, 'source': source, 'project_id': project_id, 'binding_id': binding_id,
                      'invitation_id': invitation_id, 'workspaces': mappings, 'packet_sha256': sha(data),
                      'origin': origin, 'endpoint_identity': self._identity()}
            atomic(safe(self.meta, 'packets/' + sha(data) + '.zip'), data)
            return self._plan('join', {'connection': config}, {'project_id': project_id, 'binding_id': binding_id,
                              'view_id': body['view_id'], 'last_known': True, 'second_control_created': False})
        if action == 'reply_plan':
            return self.reply(sources or [], handbacks or [], reads or [], preservations or [], output_path, experience_feedback)
        if action == 'acquire_plan':
            config, view, objects = self.view()
            source = next((s for s in view['sources'] if
                {k: s[k] for k in ('reference_id', 'revision', 'content_sha256')} == reference), None)
            require(source is not None, 'Source is absent from the selected cache.', 'WORKER_SOURCE_UNAVAILABLE')
            root = self.workspace(config, view, task_id, workspace_id, 'handback')
            target = validate_relative_path(root, path)
            require(target.parent.is_dir(), 'Create the selected destination parent first.')
            require(not target.exists() or read_file_bytes(target) == objects[source['content_sha256']],
                    'Preserve existing different content.', 'WORKER_DESTINATION_CONFLICT')
            return self._plan('acquire', {'reference': reference, 'task_id': task_id, 'workspace_id': workspace_id,
                'path': path, 'packet_sha256': config['packet_sha256']},
                {'reference': reference, 'workspace_id': workspace_id, 'path': path, 'last_known': True})
        require(action == 'execute' and isinstance(plan_id, str), 'Use a supported endpoint action and exact plan.')
        require(not any(x is not None for x in (repository, remote, input_ref, packet_path, commit,
                    expected_sha256, project_id, binding_id, invitation_id, workspaces, sources,
                    handbacks, reads, preservations, output_path, section, reference, cursor, task_id, workspace_id, path, experience_feedback)),
                'Execute only the exact saved plan; no replacement fields.')
        _id(plan_id, 'Endpoint plan')
        with lock(safe(self.meta, 'endpoint.lock')):
            plan = self._json('plans/' + plan_id + '.json')
            require(plan and plan_id == 'ep-' + fingerprint(plan) and plan['endpoint_identity'] == self._identity(),
                    'Unknown or relocated endpoint plan.', 'ENDPOINT_PLAN_INVALID')
            receipt = self._json('receipts/' + plan_id + '.json')
            if receipt:
                if plan['operation'] == 'acquire':
                    config, view, objects = self.view()
                    payload = plan['payload']
                    root = self.workspace(config, view, payload['task_id'], payload['workspace_id'], 'handback')
                    target = validate_relative_path(root, payload['path'], allow_missing=False)
                    require(sha(read_file_bytes(target)) == payload['reference']['content_sha256'],
                            'Acquired file changed; preserve the edit.', 'WORKER_DESTINATION_CONFLICT')
                elif plan['operation'] == 'reply':
                    target = normal(plan['payload']['destination'])
                    require(target.exists() and sha(read_file_bytes(target, MAX_PACKET)) == plan['payload']['packet_sha256'],
                            'Completed output was modified; preserve the change.', 'EXCHANGE_OUTPUT_CHANGED')
                return {**receipt, 'reused': True, 'effects_executed': False}
            payload = plan['payload']
            current = self._json('connection.json')
            if plan['operation'] == 'join':
                require(fingerprint(current) == plan['before'] or current == payload['connection'],
                        'Endpoint changed after planning.', 'ENDPOINT_CHANGED')
                # Recheck pinned Git source, exact packet and local directory identities.
                data, _ = read_git(payload['connection']['source'], payload['connection']['origin']['commit'])
                inspect(data, payload['connection']['packet_sha256'])
                for mapping in payload['connection']['workspaces']:
                    root = normal(mapping['path'])
                    require(root.is_dir() and [root.stat().st_dev, root.stat().st_ino] == mapping['identity'], 'Local workspace changed.')
                atomic(safe(self.meta, 'connection.json'), packed(payload['connection']), replace=True)
                result = {'project_id': payload['connection']['project_id'], 'binding_id': payload['connection']['binding_id'],
                          'packet_sha256': payload['connection']['packet_sha256'], 'last_known': True, 'read_acknowledged': False}
            elif plan['operation'] == 'acquire':
                require(fingerprint(current) == plan['before'], 'Cached view changed; review a new acquisition.', 'ENDPOINT_CHANGED')
                config, view, objects = self.view()
                root = self.workspace(config, view, payload['task_id'], payload['workspace_id'], 'handback')
                target = validate_relative_path(root, payload['path'])
                data = objects[payload['reference']['content_sha256']]
                require(not target.exists() or read_file_bytes(target) == data,
                        'Preserve changed destination.', 'WORKER_DESTINATION_CONFLICT')
                atomic(target, data)
                require(read_file_bytes(target) == data, 'Acquired file verification failed.')
                result = {'reference': payload['reference'], 'workspace_id': payload['workspace_id'],
                          'path': payload['path'], 'last_known': True, 'acquired': True, 'read': False}
            else:
                require(plan['operation'] == 'reply', 'Unknown endpoint plan operation.')
                require(fingerprint(current) == plan['before'], 'Refresh changed the view; prepare a new reply.', 'ENDPOINT_CHANGED')
                source = current['source']
                require(git_source(source['repository'], source['remote'], source['ref'], source['path']) == source,
                        'Transport directory or remote changed.', 'EXCHANGE_SOURCE_CHANGED')
                data = read_file_bytes(safe(self.meta, 'packets/' + payload['packet_sha256'] + '.zip'), MAX_PACKET)
                inspect(data, payload['packet_sha256'])
                destination = normal(payload['destination'])
                before = sha(read_file_bytes(destination, MAX_PACKET)) if destination.exists() else None
                require(before in {payload['before'], payload['packet_sha256']}, 'Preserve changed outgoing file.', 'EXCHANGE_OUTPUT_CHANGED')
                # The outgoing packet contains frozen selected bytes, not a claim about later edits.
                atomic(destination, data, replace=True)
                require(sha(read_file_bytes(destination, MAX_PACKET)) == payload['packet_sha256'], 'Outgoing verification failed.')
                result = {'packet_sha256': payload['packet_sha256'], 'path': str(destination),
                          'git_published': False, 'governor_received': False, 'view_id': payload['view_id']}
            result['effects_executed'] = True
            atomic(safe(self.meta, 'receipts/' + plan_id + '.json'), packed(result))
            return result

    def workspace(self, config, view, task_id, workspace_id, action):
        require(any(x['task_id'] == task_id and x['workspace_id'] == workspace_id and action in x['write_actions']
                    for x in view['binding']['assignments']), 'This cached role does not assign this action.', 'WORKER_SCOPE_DENIED')
        mapping = next((x for x in config['workspaces'] if x['workspace_id'] == workspace_id), None)
        require(mapping is not None, 'Map the selected local workspace explicitly.')
        root = normal(mapping['path'])
        require(root.is_dir() and [root.stat().st_dev, root.stat().st_ino] == mapping['identity'], 'The mapped local directory changed.')
        return root

    def reply(self, selected, handbacks, reads, preservations, output_path, experience_feedback=None):
        config, view, _ = self.view()
        require(len(selected) <= 64 and len(handbacks) <= 64 and len(reads) <= 64 and len(preservations) <= 64,
                'Keep an outgoing reply bounded.')
        body = {k: view[k] for k in ('project_id', 'binding_id', 'invitation_id', 'invitation_revision', 'view_id')}
        body.update(kind='reply', sources=[], handbacks=[], reads=[], preservations=[])
        if experience_feedback is not None:
            from .experience_exchange import validate_reply
            validate_reply(view, experience_feedback)
            for value in experience_feedback:
                self.workspace(config, view, value['task_id'], value['workspace_id'], 'experience_feedback')
            body['experience_feedback'] = experience_feedback
        objects = {}
        for selection in selected:
            require(set(selection) <= {'reference_id', 'revision', 'task_id', 'workspace_id', 'path', 'visibility', 'media_type'},
                    'Unsupported source selection.')
            root = self.workspace(config, view, selection['task_id'], selection['workspace_id'], 'handback')
            path = validate_relative_path(root, selection['path'], allow_missing=False)
            data = read_file_bytes(path)
            visibility = selection.get('visibility', 'self')
            require(visibility != 'project' or view['binding']['share_project'], 'Project sharing is not granted.')
            value = validate_record('source', {'contract_version': 1, 'project_id': view['project_id'],
                'revision': selection['revision'], 'reference_id': selection['reference_id'],
                'owner_binding_id': view['binding_id'], 'task_id': selection['task_id'], 'state': 'active',
                'visibility': visibility, 'media_type': selection.get('media_type', 'text/markdown'),
                'content_sha256': sha(data), 'size': len(data), 'origin': {'kind': 'artifact',
                    'artifact_id': selection['reference_id'], 'artifact_revision': selection['revision']}})
            objects[sha(data)] = data
            body['sources'].append({'record': value, 'workspace_id': selection['workspace_id']})
        for records, kind, field in ((handbacks, 'handback', 'handbacks'), (reads, 'read_receipt', 'reads')):
            for value in records:
                record = validate_record(kind, value)
                require(record['project_id'] == view['project_id'] and record['binding_id'] == view['binding_id'],
                        'Only this member can author the outgoing record.', 'WORKER_ACTOR_MISMATCH')
                if kind == 'handback':
                    self.workspace(config, view, record['task_id'], record['workspace_id'], 'handback')
                    task = next((x for x in view['sections']['tasks'] if x['task_id'] == record['task_id']), None)
                    require(task and record['basis'] == {'binding_revision': view['binding']['revision'],
                            'task_fingerprint': task['task_fingerprint']}, 'Handback does not use the selected view.')
                body[field].append(record)
        for selection in preservations:
            require(set(selection) == {'task_id', 'workspace_id', 'paths'}, 'Select exact checkpoint paths.')
            root = self.workspace(config, view, selection['task_id'], selection['workspace_id'], 'checkpoint')
            require(isinstance(selection['paths'], list) and 1 <= len(selection['paths']) <= 100, 'Select bounded files.')
            probe = _git(root, 'rev-parse', '--verify', 'HEAD', check=False)
            head = probe.stdout.decode().strip() if probe.returncode == 0 else None
            is_git = _git(root, 'rev-parse', '--is-inside-work-tree', check=False).returncode == 0
            captured = {'task_id': selection['task_id'], 'workspace_id': selection['workspace_id'], 'head_commit': head, 'files': []}
            for relative in selection['paths']:
                path = validate_relative_path(root, relative)
                entry = {'path': relative}
                for layer in ('head', 'index', 'worktree'):
                    item = ((read_file_bytes(path), '100755' if path.stat().st_mode & 0o111 else '100644')
                            if layer == 'worktree' and path.exists() else
                            git_layer(root, relative, layer) if (layer == 'head' and head or layer == 'index' and is_git) else None)
                    if item is None:
                        entry[layer] = None
                    else:
                        data, mode = item; objects[sha(data)] = data
                        entry[layer] = {'sha256': sha(data), 'size': len(data), 'mode': mode}
                captured['files'].append(entry)
            # Re-read only the selected layers. Do not scan unrelated work or
            # accept a mixed capture if an editor/Git process changed them.
            for entry in captured['files']:
                path = validate_relative_path(root, entry['path'])
                for layer in ('head', 'index', 'worktree'):
                    item = ((read_file_bytes(path), '100755' if path.stat().st_mode & 0o111 else '100644')
                            if layer == 'worktree' and path.exists() else
                            git_layer(root, entry['path'], layer) if (layer == 'head' and head or layer == 'index' and is_git) else None)
                    check = {'sha256': sha(item[0]), 'size': len(item[0]), 'mode': item[1]} if item is not None else None
                    require(check == entry[layer], 'Selected layers changed during capture.', 'ENDPOINT_CAPTURE_CHANGED')
            final_head = _git(root, 'rev-parse', '--verify', 'HEAD', check=False)
            require((final_head.stdout.decode().strip() if final_head.returncode == 0 else None) == head,
                    'HEAD changed during preservation.', 'ENDPOINT_CAPTURE_CHANGED')
            validate_preservation(captured, objects)
            body['preservations'].append(captured)
        require(any(body.get(x) for x in ('sources', 'handbacks', 'reads', 'preservations', 'experience_feedback')), 'No outgoing work selected.')
        data = build(body, objects)
        destination = validate_relative_path(Path(config['source']['repository']), output_path)
        require(destination.parent.is_dir(), 'Create the selected output directory first.')
        before = sha(read_file_bytes(destination, MAX_PACKET)) if destination.exists() else None
        atomic(safe(self.meta, 'packets/' + sha(data) + '.zip'), data)
        return self._plan('reply', {'packet_sha256': sha(data), 'destination': str(destination), 'before': before,
                                  'view_id': view['view_id']}, {'packet_sha256': sha(data), 'view_id': view['view_id'],
                'counts': {key: len(body[key]) for key in ('sources', 'handbacks', 'reads', 'preservations', 'experience_feedback') if key in body},
                'last_known': True, 'central_acceptance': 'Pending current scope/version checks at governor.'})

    def brief(self, section='overview', limit=5, cursor=None):
        _, view, _ = self.view()
        require(type(limit) is int and 1 <= limit <= 20, 'Use a page limit from 1 to 20.')
        stamp = view['view_id']; selection = fingerprint([view['binding_id'], section])
        after = WorkerChannel._cursor(cursor, selection, stamp) if cursor else 0
        require(type(after) is int and after >= 0, 'Invalid endpoint directory cursor.')
        result = {'project_id': view['project_id'], 'binding_id': view['binding_id'], 'view_id': stamp,
                  'last_known': True, 'observed_at': view['created_at'], 'live_governor_checked': False,
                  'read_acknowledged': False, 'effects_executed': False, 'section': section}
        if section == 'overview':
            return {**result, 'overview': view['overview'], 'coverage': view['coverage']}
        rows = view['sources'] if section == 'sources' else view['sections'].get(section)
        require(isinstance(rows, list), 'Unknown cached directory section.')
        items = rows[after:after + limit]
        while items:
            end = after + len(items)
            response = {**result, 'items': items, 'total': len(rows), 'returned': len(items), 'has_more': end < len(rows),
                        'next_cursor': WorkerChannel._encode(selection, stamp, end) if end < len(rows) else None}
            try:
                WorkerChannel._budget(response); return response
            except GovernanceError as exc:
                if exc.code != 'WORKER_RESPONSE_TOO_LARGE' or len(items) == 1:
                    raise
                items.pop()
        return {**result, 'items': [], 'total': len(rows), 'returned': 0, 'has_more': False, 'next_cursor': None}

    def read(self, reference, cursor=None, max_bytes=4096):
        _, view, objects = self.view()
        require(type(max_bytes) is int and 256 <= max_bytes <= 4096, 'Use a bounded source read.')
        source = next((x for x in view['sources'] if {k: x[k] for k in ('reference_id', 'revision', 'content_sha256')} == reference), None)
        require(source is not None, 'Source is not part of the selected cached view.', 'WORKER_SOURCE_UNAVAILABLE')
        # Reuse the exact text pagination implementation; only the trusted source
        # lookup changes to this pinned last-known cache.
        class Reader:
            actor = view['binding_id']
            _cursor = staticmethod(WorkerChannel._cursor)
            _encode = staticmethod(WorkerChannel._encode)
            def _source(self, ref): return source
            def _bytes(self, value): return objects[value['content_sha256']]
        result = WorkerChannel.source_read(Reader(), reference, cursor, max_bytes)
        result.update(last_known=True, view_id=view['view_id'], live_governor_checked=False)
        WorkerChannel._budget(result)
        return result
