"""Per-conversation consent and workspace-scoped capture of completed visible turns."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time

from . import codex_capture
from .agy_turns import MAX_WINDOW, completed_turn, indexed_chats, indexed_pair, indexed_run, transcript_path, workspace_path
from .core import _linked
from .governance_cycle import _os_lock
from .store import GovernanceError, now
from .worker_channel import Caller, WorkerChannel, channel_epoch, fail, fingerprint


STATES = {'enable': (('available', 'closed'), 'active'), 'pause': (('active',), 'paused'),
          'resume': (('paused',), 'active'), 'close': (('active', 'paused'), 'closed')}
PROVIDERS = ('antigravity', 'antigravity-cli', 'antigravity-ide')
SHARED_TURN_LIMIT = 8
CODEX_READER_MODE = 'codex_app_server_v2'


def recent_turns(store, session):
    """Newest retained pointers in capture order, without loading conversation text."""
    cid = session['conversation_id']
    with store._connect(readonly=True) as db:
        rows = db.execute("""SELECT value FROM records WHERE collection='capture_turn_index'
            AND key>=? AND key<? AND (json_type(value,'$.sequence')='integer' OR key=?)
            ORDER BY json_extract(value,'$.sequence') DESC,
            json_extract(value,'$.captured_at') DESC, rowid DESC LIMIT ?""",
            (cid + ':', cid + ';', cid + ':' + (session.get('last_turn') or ''), SHARED_TURN_LIMIT))
        return [json.loads(row[0]) for row in rows]


def hook_group(project_id, owner):
    return 'taskcarry-visible-turns-' + fingerprint([project_id, owner])[:16]


def workspace_hook_state(root, name):
    config = root / '.agents' / 'hooks.json'
    if any(_linked(p) for p in (config, config.parent)):
        return 'unavailable'
    try:
        cfg = json.loads(config.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return 'missing'
    except (ValueError, OSError):
        return 'unavailable'
    if not isinstance(cfg, dict):
        return 'unavailable'
    if name not in cfg:
        return 'missing'
    group = cfg[name]
    return ('ready' if isinstance(group, dict) and group.get('enabled', True) is True
            and all(group.get(event) for event in ('PreInvocation', 'Stop')) else 'unavailable')


def atomic_json(path, value):
    if any(_linked(p) for p in (path, *path.parents)):
        raise ValueError('Select an ordinary local path.')
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf-8') as tmp:
        try:
            json.dump(value, tmp, ensure_ascii=False, indent=2)
            tmp.write('\n')
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def mark(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return [0, 0], 0
    if not path.is_file():
        raise ValueError('Invalid transcript.')
    return [stat.st_dev, stat.st_ino], stat.st_size


def host_archived(store, session, home=None):
    """Only a positive archive record from the member's exact local workspace is evidence."""
    provider = session.get('provider')
    if provider not in (*PROVIDERS, 'codex'):
        return False
    mapping = store.get('worker_workspaces', session['workspace_id'])
    if not mapping or mapping.get('epoch') != session['epoch']:
        return False
    cid, root = session['conversation_id'], Path(mapping['path'])
    if provider == 'codex':
        return cid in codex_capture.chats(home or Path.home(), root, cid, archived=True)
    return cid in indexed_chats(home or Path.home(), provider, root, cid, archived=True)


def retire_chat(store, cid, successor, task, workspace):
    """Retire capture in the same transaction as the published handoff."""
    epoch = channel_epoch(store)
    store.put('capture_retirements', cid, dict(conversation_id=cid, successor=successor, epoch=epoch,
                                               reason='workbench_handoff' if successor else 'host_archived',
                                               task_id=task, workspace_id=workspace))
    s = store.get('capture_sessions', cid)
    if s and s['epoch'] == epoch and (s['task_id'], s['workspace_id']) == (task, workspace) and s['state'] != 'retired':
        s.update(state='retired', generation=s['generation'] + 1, updated_at=now(), waiting_for_start=False)
        s.pop('remote_pending', None)
        s.pop('pending', None)
        store.put('capture_sessions', cid, s)


class Capture:
    def __init__(self, control, home=None, *, caller=None):
        self.channel = WorkerChannel(control, caller)
        self.store = self.channel.store
        self.home = Path(home) if home else Path.home()

    def member(self, owner, task, workspace):
        channel = WorkerChannel(self.store.root, Caller(owner, 'worker', self.channel.project_id))
        channel._auth('discussion_update')
        if not channel.binding['read_project_shared'] or not channel.binding['share_project']:
            fail('CAPTURE_SCOPE', 'This role cannot share project discussions.')
        return channel._assignment(task, workspace, 'progress')[0]

    def sessions(self):
        return [{k: s.get(k) for k in ('conversation_id','provider','owner','task_id','workspace_id','state',
                                       'generation','updated_at','last_turn','coverage','saved_turns','waiting_for_start',
                                       'reader_issue','reader_version')}
                for s in self.store.list('capture_sessions')
                if s['epoch'] == self.channel._epoch()]

    def options(self):
        """Local board inventory. Finding a chat does not register or enable it."""
        sessions = self.sessions()
        known = {s['conversation_id'] for s in self.store.list('capture_sessions')}
        choices = {}
        connected = set()
        epoch = self.channel._epoch()
        retired = {r['conversation_id'] for r in self.store.list('capture_retirements') if r['epoch'] == epoch}
        roots = {}
        for binding in self.store.list('worker_bindings'):
            owner = binding['binding_id']
            if binding.get('state') != 'active' or binding.get('project_id') != self.channel.project_id:
                continue
            for assignment in binding['assignments']:
                task, workspace = assignment['task_id'], assignment['workspace_id']
                mapping = self.store.get('worker_workspaces', workspace)
                if mapping:
                    roots.setdefault(Path(mapping['path']), []).append((owner, task, workspace))
        for intended, assignments in roots.items():
            for owner, task, workspace in assignments:
                try:
                    root = self.member(owner, task, workspace)
                except GovernanceError:
                    continue
                if root != intended:
                    continue
                for provider in (*PROVIDERS, 'codex'):
                    if provider == 'codex':
                        retired.update(codex_capture.chats(self.home, root, archived=True))
                    else:
                        retired.update(indexed_chats(self.home, provider, root, archived=True))
                    if provider == 'codex':
                        if len(assignments) != 1:
                            continue
                        hook = 'native_reader'
                    else:
                        hook = workspace_hook_state(root, hook_group(self.channel.project_id, owner))
                    if hook == 'unavailable' or (len(assignments) != 1 and hook != 'ready'):
                        continue
                    if hook == 'ready':
                        connected.add(owner)
                    ids = codex_capture.chats(self.home, root) if provider == 'codex' else indexed_chats(self.home, provider, root)
                    for cid in ids:
                        if cid not in known:
                            choices.setdefault(cid, []).append(dict(conversation_id=cid, owner=owner,
                                task_id=task, workspace_id=workspace, provider=provider, state='available',
                                generation=0, saved_turns=0, setup_required=hook == 'missing'))
        # A workspace shared by multiple assignments cannot establish which role owns a chat.
        sessions.extend(items[0] for items in choices.values() if len(items) == 1)
        return {'sessions': [s for s in sessions if s['conversation_id'] not in retired and s['state'] != 'retired'],
                'connected': sorted(connected)}

    def new_session(self, cid, provider, owner, task, workspace):
        return dict(conversation_id=cid, provider=provider, owner=owner, task_id=task, workspace_id=workspace,
                    state='available', epoch=self.channel._epoch(), generation=0, updated_at=now(), saved_turns=0)

    def change(self, cid, action, generation, owner=None):
        candidate = None
        if owner and action == 'enable' and generation == 0 and not self.store.get('capture_sessions', cid):
            candidate = next((s for s in self.options()['sessions'] if s['conversation_id'] == cid
                              and s['owner'] == owner and s['state'] == 'available'), None)
        selected = self.store.get('capture_sessions', cid) or candidate
        frontier = None
        if selected and selected['provider'] == 'codex' and action in ('enable', 'resume'):
            if (owner and owner != selected['owner']) or selected['generation'] != generation:
                fail('CAPTURE_CHANGED', 'Refresh the selected conversation.')
            root = self.member(selected['owner'], selected['task_id'], selected['workspace_id'])
            if cid not in codex_capture.chats(self.home, root, cid, strict=True):
                fail('CAPTURE_UNAVAILABLE', 'The selected local Codex conversation is unavailable.')
            recent, _ = codex_capture.turns(codex_capture.reader(self.home), cid, limit=1)
            frontier = recent[0][0] if recent else None
        with self.store.transaction():
            if (self.store.get('capture_retirements', cid) or {}).get('epoch') == self.channel._epoch():
                fail('CAPTURE_UNAVAILABLE', 'This conversation has retired from the workbench.')
            s = self.store.get('capture_sessions', cid)
            if s is None and candidate:
                root = self.member(owner, candidate['task_id'], candidate['workspace_id'])
                provider = candidate['provider']
                ids = codex_capture.chats(self.home, root, cid) if provider == 'codex' else indexed_chats(self.home, provider, root, cid)
                if cid in ids:
                    s = self.new_session(cid, provider, owner, candidate['task_id'], candidate['workspace_id'])
            if not s or (owner and owner != s['owner']) or s['epoch'] != self.channel._epoch() or action not in STATES:
                fail('CAPTURE_UNAVAILABLE', 'Select a registered local conversation.')
            before, target = STATES[action]
            if s['generation'] != generation or s['state'] not in before:
                fail('CAPTURE_CHANGED', 'Refresh the conversation before changing its setting.')
            if target == 'active':
                root = self.member(s['owner'], s['task_id'], s['workspace_id'])
                if s['provider'] in PROVIDERS and indexed_chats(self.home, s['provider'], root, cid, archived=True):
                    fail('CAPTURE_UNAVAILABLE', 'The selected conversation was archived by its host.')
            if s['provider'] == 'workbuddy-remote':
                # This source belongs to the member's device. Only the board
                # changes consent; never discover or launch a reader on this PC.
                if target == 'active':
                    binding = self.store.get('worker_bindings', s['owner'])
                    if binding['revision'] != s['binding_revision']:
                        fail('CAPTURE_CHANGED', 'Reconnect this conversation with its current membership.')
                s.pop('remote_pending', None)
                s.pop('remote_receipt', None)
                s['coverage'] = 'awaiting_turn' if target == 'active' else 'sharing_off'
                identity, offset = [], 0
            elif s['provider'] == 'codex':
                if target == 'active':
                    s.update(reader_mode=CODEX_READER_MODE, frontier=frontier, coverage='awaiting_turn')
                s.pop('pending', None)
                identity, offset = [], 0
            else:
                identity, offset = mark(transcript_path(self.home, s['provider'], cid))
                if target == 'active':
                    args = self.store.root, s['owner'], s['task_id'], s['workspace_id']
                    plan = install(*args)
                    if plan['changed']:
                        if plan['group_exists'] and not plan['managed']:
                            fail('CAPTURE_HOOK_CHANGED', 'The workspace capture hook has been customized.')
                        install(*args, expected=plan['expected'])
            changed_at = now()
            if target == 'active' and s['provider'] in PROVIDERS:
                s['consent_since'] = changed_at
            s.update(state=target, generation=generation+1, identity=identity, cursor=offset, updated_at=changed_at,
                     waiting_for_start=(target == 'active' and s['provider'] in PROVIDERS))
            self.store.put('capture_sessions', cid, s)
        if target == 'active' and (s['provider'] == 'codex' or self.has_agy_index(s)):
            try:
                self.start_reader(cid, generation + 1)
            except OSError:
                self.change(cid, 'close', generation + 1, s['owner'])
                fail('CAPTURE_UNAVAILABLE', 'The local reader could not start. Please try again.')
        return {'conversation_id': cid, 'state': target, 'generation': generation+1}

    def start_reader(self, cid, generation):
        subprocess.Popen([sys.executable, '-I', '-B', '-m', 'taskcarry.conversation_capture',
                          '--project', str(self.store.root), 'watch', '--conversation', cid,
                          '--generation', str(generation)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                         start_new_session=os.name != 'nt', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def resume_readers(self):
        for session in self.store.list('capture_sessions'):
            if session['state'] == 'retired' or session['epoch'] != self.channel._epoch():
                continue
            cid = session['conversation_id']
            if self.retire_archived(session) or session['state'] != 'active':
                continue
            if session['provider'] != 'codex':
                if self.has_agy_index(session):
                    self.start_reader(cid, session['generation'])
                continue
            if session.get('reader_mode') == 'codex_app_server':
                # Retire the single-turn reader without changing consent or its last processed turn.
                with self.store.transaction():
                    session = self.store.get('capture_sessions', cid)
                    if (not session or session['state'] != 'active' or session['epoch'] != self.channel._epoch()
                            or session.get('reader_mode') != 'codex_app_server'):
                        continue
                    session['reader_mode'] = CODEX_READER_MODE
                    self.store.put('capture_sessions', cid, session)
            if session.get('reader_mode') == CODEX_READER_MODE:
                self.start_reader(cid, session['generation'])

    def retire_archived(self, session):
        if not host_archived(self.store, session, self.home):
            return False
        cid = session['conversation_id']
        with self.store.transaction():
            live = self.store.get('capture_sessions', cid)
            if (live and live['epoch'] == session['epoch'] == self.channel._epoch()
                    and live['generation'] == session['generation'] and live['state'] != 'retired'):
                retire_chat(self.store, cid, None, live['task_id'], live['workspace_id'])
        return True

    def has_agy_index(self, session):
        if session['provider'] not in PROVIDERS:
            return False
        try:
            root = self.member(session['owner'], session['task_id'], session['workspace_id'])
            return indexed_run(self.home, session['provider'], root, session['conversation_id']) is not None
        except (GovernanceError, OSError, ValueError):
            return False

    def sync_agy(self, cid, generation, inspected=None):
        """Recover a completed visible turn when the App delivered no lifecycle hook."""
        s = self.store.get('capture_sessions', cid)
        if (not s or s['state'] != 'active' or s['generation'] != generation
                or s['provider'] not in PROVIDERS or s['epoch'] != self.channel._epoch()):
            return False
        root = self.member(s['owner'], s['task_id'], s['workspace_id'])
        if self.retire_archived(s):
            return False
        path = transcript_path(self.home, s['provider'], cid)
        identity, end = mark(path)
        start = s['cursor']
        if (s['identity'] not in ([0, 0], identity) or end < start):
            # A replacement file is a new boundary. Never import its earlier contents.
            with self.store.transaction():
                live = self.store.get('capture_sessions', cid)
                if live == s and live['epoch'] == self.channel._epoch():
                    live.update(identity=identity, cursor=end, consent_since=now(), coverage='file_changed')
                    self.store.put('capture_sessions', cid, live)
            return True
        if start == end:
            return True
        run = indexed_run(self.home, s['provider'], root, cid)
        if not run or run[:3] != ('CASCADE_RUN_STATUS_IDLE', 0, 0):
            return True
        try:
            began = datetime.fromisoformat(run[3])
            consent = datetime.fromisoformat(s.get('consent_since') or s['updated_at'])
            if began.tzinfo is None or consent.tzinfo is None or began <= consent:
                return True
        except (ValueError, TypeError):
            return True
        full_path = path.with_name('transcript_full.jsonl')
        full_mtime = full_path.stat().st_mtime_ns if not _linked(full_path) and full_path.is_file() else None
        signature = (start, *identity, end, path.stat().st_mtime_ns, full_mtime, run)
        if inspected is not None and inspected.get('incomplete') == signature:
            return True
        offset = max(start, end - MAX_WINDOW)
        with path.open('rb') as handle:
            handle.seek(offset)
            data = handle.read(end - offset)
        if offset != start:
            data = data.partition(b'\n')[2]
        found = indexed_pair(data, run[4], run[5], full_path)
        if mark(path) != (identity, end) or indexed_run(self.home, s['provider'], root, cid) != run:
            return True
        if not found:
            if inspected is not None:
                inspected['incomplete'] = signature
            return True
        turn, single_user = found
        with self.store.transaction():
            live = self.store.get('capture_sessions', cid)
            if live != s or live['epoch'] != self.channel._epoch():
                return True
            self.member(live['owner'], live['task_id'], live['workspace_id'])
            live.setdefault('consent_since', s['updated_at'])
            self.save_turn(live, start if single_user and offset == start else None, turn)
            live.update(identity=identity, cursor=end, waiting_for_start=False, coverage='visible_pair',
                        last_capture_method='agy_indexed_completion', updated_at=now())
            self.store.put('capture_sessions', cid, live)
        return True

    def watch(self, cid, generation):
        if not codex_capture.valid_id(cid) or type(generation) is not int:
            return
        session = self.store.get('capture_sessions', cid)
        if not session or session['provider'] not in PROVIDERS:
            return self.watch_codex(cid, generation)
        try:
            with _os_lock(self.store.directory, f'capture:agy_index:{cid}:{generation}'):
                inspected = {}
                while True:
                    try:
                        if not self.sync_agy(cid, generation, inspected):
                            return
                    except GovernanceError as exc:
                        if exc.code not in ('BUSY', 'CYCLE_BUSY'):
                            return
                    except (OSError, sqlite3.OperationalError):
                        pass
                    time.sleep(2)
        except GovernanceError as exc:
            if exc.code != 'CYCLE_BUSY':
                raise

    def codex_grant(self, cid, generation):
        s = self.store.get('capture_sessions', cid)
        if (not s or s['provider'] != 'codex' or s.get('reader_mode') != CODEX_READER_MODE
                or s['state'] != 'active' or s['generation'] != generation or s['epoch'] != self.channel._epoch()):
            return None
        self.member(s['owner'], s['task_id'], s['workspace_id'])
        return s

    def codex_status(self, cid, generation, issue, version=None):
        session = self.codex_grant(cid, generation)
        if not session or (session.get('reader_issue') == issue and
                           (version is None or session.get('reader_version') == version)):
            return
        with self.store.transaction():
            live = self.codex_grant(cid, generation)
            if live:
                live['reader_issue'] = issue
                if isinstance(version, str):
                    live['reader_version'] = version
                self.store.put('capture_sessions', cid, live)

    def sync_codex(self, cid, generation):
        session = self.codex_grant(cid, generation)
        if session is None:
            return True
        root = self.member(session['owner'], session['task_id'], session['workspace_id'])
        if cid not in codex_capture.chats(self.home, root, cid, strict=True):
            if self.retire_archived(session):
                return True
            self.codex_status(cid, generation, 'source_unavailable')
            fail('CAPTURE_UNAVAILABLE', 'The selected conversation is unavailable in this workspace.')
        host = codex_capture.reader(self.home)
        try:
            caught_up = self._read_codex(session, host)
        except GovernanceError as exc:
            if exc.code in ('HOST_PROTOCOL_ERROR', 'HOST_REQUEST_FAILED'):
                self.codex_status(cid, generation, 'host_contract' if exc.code == 'HOST_PROTOCOL_ERROR'
                                  or ((exc.details or {}).get('original_error') or {}).get('code') in (-32601, -32602)
                                  else 'host_request', getattr(host, 'reported_version', None))
            raise
        self.codex_status(cid, generation, None, getattr(host, 'reported_version', None))
        return caught_up

    def _read_codex(self, session, host):
        cid, generation = session['conversation_id'], session['generation']
        frontier = session['frontier']
        pending = codex_capture.new_turns(host, cid, frontier)
        for index, (tid, status) in enumerate(pending):
            if status == 'inProgress' or (status == 'interrupted' and index == len(pending) - 1):
                return False
            grant = self.codex_grant(cid, generation)
            if not grant or grant['frontier'] != frontier:
                return False
            turn = codex_capture.visible_pair(host, cid, tid) if status == 'completed' else None
            with self.store.transaction():
                current = self.codex_grant(cid, generation)
                if not current or current['frontier'] != frontier:
                    return False
                if turn:
                    self.save_turn(current, None, turn)
                current.update(frontier=tid, updated_at=now(), coverage='visible_pair' if turn else 'unconfirmed_gap')
                self.store.put('capture_sessions', cid, current)
            frontier = tid
        return True

    def watch_codex(self, cid, generation):
        if not codex_capture.valid_id(cid) or type(generation) is not int:
            return
        try:
            with _os_lock(self.store.directory, f'capture:{CODEX_READER_MODE}:{cid}:{generation}'):
                stamp = None
                retry_at = 0
                while True:
                    try:
                        session = self.codex_grant(cid, generation)
                        if not session:
                            return
                        root = self.member(session['owner'], session['task_id'], session['workspace_id'])
                        path = codex_capture.chats(self.home, root, cid, strict=True).get(cid)
                        if not path:
                            if self.retire_archived(session):
                                return
                            self.codex_status(cid, generation, 'source_unavailable')
                            stamp = None
                            time.sleep(15)
                            continue
                        stat = path.stat()
                        current = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
                        if stamp != current or (retry_at and time.monotonic() >= retry_at):
                            caught_up = self.sync_codex(cid, generation)
                            stamp = current
                            retry_at = 0 if caught_up else time.monotonic() + 15
                    except (OSError, sqlite3.OperationalError, GovernanceError) as exc:
                        if isinstance(exc, GovernanceError) and exc.code == 'HOST_PROTOCOL_ERROR':
                            self.codex_status(cid, generation, 'host_contract')
                        if isinstance(exc, GovernanceError) and exc.code == 'CAPTURE_HISTORY_CHANGED':
                            self.codex_status(cid, generation, 'history_changed')
                        if isinstance(exc, GovernanceError) and exc.code in (
                                'CAPTURE_SCOPE', 'WORKER_BINDING_REVOKED', 'WORKER_BINDING_INACTIVE',
                                'WORKER_SCOPE_DENIED', 'STALE_REPLICA', 'CAPTURE_HISTORY_CHANGED'):
                            return
                        time.sleep(60 if isinstance(exc, GovernanceError) and
                                   exc.code in ('HOST_PROTOCOL_ERROR', 'HOST_REQUEST_FAILED') else 5)
                    time.sleep(2)
        except GovernanceError as exc:
            if exc.code != 'CYCLE_BUSY':
                raise

    def hook(self, event, data, owner, task, workspace):
        cid = data.get('conversationId')
        raw_path = data.get('transcriptPath')
        if event not in {'PreInvocation','Stop'} or not isinstance(cid, str) or not isinstance(raw_path, str):
            return
        root = self.member(owner, task, workspace)
        workspaces = data.get('workspacePaths')
        if not isinstance(workspaces, list) or root not in [workspace_path(p) for p in workspaces]:
            return
        actual_path = (Path(raw_path).expanduser() if raw_path.startswith('~') else workspace_path(raw_path))
        provider = next((p for p in PROVIDERS if transcript_path(self.home, p, cid) == actual_path), None)
        if not provider:
            return
        if indexed_chats(self.home, provider, root, cid, archived=True):
            return
        path = transcript_path(self.home, provider, cid)
        s = self.store.get('capture_sessions', cid)
        if s is None:
            with self.store.transaction():
                if self.store.get('capture_sessions', cid) is None:
                    self.store.put('capture_sessions', cid, self.new_session(cid, provider, owner, task, workspace))
            return
        if (s['epoch'],s['owner'],s['task_id'],s['workspace_id'],s['provider'],s['state']) != (
                self.channel._epoch(),owner,task,workspace,provider,'active'):
            return
        if s.get('waiting_for_start'):
            if event != 'PreInvocation' or data.get('invocationNum') != 0:
                return
            with self.store.transaction():
                fresh = self.store.get('capture_sessions',cid)
                if fresh['generation'] != s['generation'] or fresh['state'] != 'active':
                    return
                self.store.put('capture_sessions',cid,{**fresh,'waiting_for_start':False})
        # A pending entry contains only the original consent generation and file boundary.
        queue = self.store.directory / 'capture-pending' / cid
        if event == 'Stop' and data.get('fullyIdle') is True:
            identity, end = mark(path)
            # A desktop host can deliver Stop while its transcript writer is flushing.
            # Sample only this conversation's newly consented range, outside the write lock.
            if data.get('terminationReason') in ('NO_TOOL_CALL','TERMINAL_STEP_TYPE') and not data.get('error'):
                for _ in range(4):
                    fresh = self.store.get('capture_sessions',cid)
                    if fresh['generation'] != s['generation'] or fresh['state'] != 'active':
                        return
                    if s['identity'] in ([0,0],identity) and 0 < end - s['cursor'] <= MAX_WINDOW:
                        with path.open('rb') as handle:
                            handle.seek(s['cursor'])
                            if completed_turn(handle.read(end - s['cursor'])) is not None:
                                break
                    time.sleep(0.08)
                    identity, end = mark(path)
            if end > s['cursor'] or identity != s['identity']:
                pending = queue / f"{s['generation']:012d}-{end:020d}.json"
                terminal = data.get('terminationReason') in ('NO_TOOL_CALL','TERMINAL_STEP_TYPE') and not data.get('error')
                atomic_json(pending, {'generation': s['generation'], 'identity': identity, 'end': end, 'terminal': terminal})
        if queue.is_dir():
            if _linked(queue) or _linked(queue.parent):
                raise ValueError('Invalid local retry directory.')
            for item in sorted(queue.glob('*.json')):
                if _linked(item):
                    continue
                try:
                    job = json.loads(item.read_text(encoding='utf-8'))
                    self.consume(cid, path, job)
                    item.unlink(missing_ok=True)
                except FileNotFoundError:
                    continue

    def consume(self, cid, path, job):
        with self.store.transaction():
            s = self.store.get('capture_sessions', cid)
            if (not s or s['state'] != 'active' or s['generation'] != job['generation']
                    or self.channel._epoch() != s['epoch']):
                return
            self.member(s['owner'], s['task_id'], s['workspace_id'])
            identity, current_end = mark(path)
            end = job['end']
            if s['identity'] not in ([0,0],identity) or identity != job['identity'] or current_end < end:
                s.update(identity=identity, cursor=current_end, coverage='file_changed', generation=s['generation']+1)
            elif end <= s['cursor']:
                return
            else:
                turn = None
                start = s['cursor']
                if job['terminal'] and end - s['cursor'] <= MAX_WINDOW:
                    with path.open('rb') as handle:
                        handle.seek(s['cursor'])
                        turn = completed_turn(handle.read(end - s['cursor']))
                if turn:
                    self.save_turn(s, start, turn)
                s.update(identity=identity, cursor=end, coverage='visible_pair' if turn else 'unconfirmed_gap')
            s['updated_at'] = now()
            self.store.put('capture_sessions', cid, s)

    def save_turn(self, s, start, turn):
        """Keep the most recent completed exchanges and their current revisions atomically."""
        cid = s['conversation_id']
        key = cid + ':' + turn['turn_id']
        if 'capture_sequence' not in s:
            # An older release exposed only last_turn. Carry forward just that shared pointer.
            s['capture_sequence'] = 0
            old_key = cid + ':' + (s.get('last_turn') or '')
            last = self.store.get('capture_turn_index', old_key)
            if last:
                self.store.put('capture_turn_index', old_key, {**last, 'sequence': 0})
        prior = self.store.get('capture_turn_index', key)
        if prior and prior.get('sequence') is None:
            prior = None
        digest = fingerprint(turn)
        revision = prior['revision'] if prior else 0
        if not prior or digest != prior['sha256']:
            revision += 1
            if prior is None:
                s['capture_sequence'] += 1
            self.store.put('capture_turn_versions', f'{key}:{revision}', turn)
            self.store.put('capture_turn_index', key, {'turn_id': turn['turn_id'], 'revision': revision,
                'sha256': digest, 'captured_at': prior.get('captured_at') if prior else now(),
                'sequence': prior.get('sequence') if prior else s['capture_sequence'], 'omissions': turn['omissions']})
        retained = recent_turns(self.store, s)
        keys = [cid + ':' + entry['turn_id'] for entry in retained]
        versions = [f"{name}:{entry['revision']}" for name, entry in zip(keys, retained)]
        for collection, keep in (('capture_turn_index', keys), ('capture_turn_versions', versions)):
            self.store.prune_records(collection, cid + ':', cid + ';', keep)
        s['saved_turns'] = len(retained)
        s['last_turn'] = retained[0]['turn_id']
        for link in self.store.list('capture_topic_requests'):
            same_turn = (link.get('turn_id') == turn['turn_id'] if s['provider'] == 'codex'
                         else start is not None and link.get('start') == start)
            if same_turn and (link['conversation_id'], link['generation']) == (cid, s['generation']):
                self.store.put('discussion_turn_links', f"{link['topic']}:{link['revision']}",
                               {'conversation_id':cid,'turn_id':turn['turn_id'],'revision':revision,'sha256':digest})



def install(control, owner, task, workspace, expected=None):
    capture = Capture(control)
    root = capture.member(owner, task, workspace)
    config = root / '.agents' / 'hooks.json'
    if any(_linked(p) for p in (config, config.parent)):
        raise ValueError('Select an ordinary workspace hook file.')
    previous = config.read_bytes() if config.exists() else b''
    digest = hashlib.sha256(previous).hexdigest()
    cfg = json.loads(previous.decode('utf-8-sig')) if previous else {}
    if not isinstance(cfg, dict):
        raise ValueError('Unexpected hook configuration.')
    executable = Path(sys.executable)
    if os.name == 'nt' and executable.name.lower() == 'pythonw.exe':
        executable = executable.with_name('python.exe')
    args = [str(executable), '-I', '-m', 'taskcarry.conversation_capture', '--project', str(capture.store.root),
            '--owner', owner, '--task', task, '--workspace', workspace, 'hook']
    name = hook_group(capture.channel.project_id, owner)
    hook = {}
    for event in ('PreInvocation', 'Stop'):
        command_args = [*args, '--event', event]
        command = (subprocess.list2cmdline([arg.replace('\\', '/') for arg in command_args])
                   if os.name == 'nt' else shlex.join(command_args))
        hook[event] = [{'type':'command', 'command':command, 'timeout':8}]
    existing = cfg.get(name)
    # A previous installation can differ only in its Python path. Retain user-edited hooks.
    managed = isinstance(existing, dict) and set(existing) == set(hook)
    for event, commands in hook.items():
        if not managed:
            break
        previous_commands = existing[event]
        if not isinstance(previous_commands, list) or len(previous_commands) != 1 or not isinstance(previous_commands[0], dict):
            managed = False
            break
        previous_command = previous_commands[0].get('command')
        suffix = ' -I -m taskcarry.conversation_capture '
        managed = (isinstance(previous_command, str) and suffix in previous_command
                   and previous_command.partition(suffix)[2] == commands[0]['command'].partition(suffix)[2]
                   and {**previous_commands[0], 'command': commands[0]['command']} == commands[0])
    result = {'path': str(config), 'expected': digest, 'changed': existing != hook, 'group_exists': name in cfg,
              'managed': managed}
    if expected is not None:
        if expected != digest:
            fail('CAPTURE_CHANGED', 'Review the updated workspace hook file first.')
        if result['changed']:
            atomic_json(config, {**cfg, name: hook})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description='Manage visible-turn capture for selected local conversations.')
    parser.add_argument('--project', required=True)
    for key in ('owner','task','workspace'):
        parser.add_argument('--' + key)
    parser.add_argument('action', choices=['install','status','hook','watch',*STATES])
    parser.add_argument('--expected')
    parser.add_argument('--conversation')
    parser.add_argument('--event', choices=('PreInvocation', 'Stop'))
    parser.add_argument('--generation', type=int)
    args = parser.parse_args(argv)
    if args.action == 'watch':
        Capture(args.project).watch(args.conversation, args.generation)
        return
    if args.action == 'hook':
        try:
            raw = sys.stdin.buffer.read(1024*1024 + 1)
            if len(raw) <= 1024*1024:
                data = json.loads(raw)
                event = data.get('hookEventName') or args.event
                if not args.event or event == args.event:
                    Capture(args.project).hook(event, data, args.owner, args.task, args.workspace)
        except (ValueError, OSError, GovernanceError, TypeError) as error:
            print(getattr(error,'code',type(error).__name__), file=sys.stderr)
        print('{}')
        return
    if args.action == 'install':
        value = install(args.project,args.owner,args.task,args.workspace,args.expected)
    elif args.action == 'status':
        value = Capture(args.project).sessions()
    else:
        value = Capture(args.project).change(args.conversation,args.action,args.generation)
    print(json.dumps(value, ensure_ascii=True))


if __name__ == '__main__':
    main()
