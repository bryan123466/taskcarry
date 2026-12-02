"""WorkBuddy's local visible-turn callbacks. The project board owns consent."""
import argparse
import base64
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from .agy_turns import MAX_MESSAGE, MAX_WINDOW
from .core import _linked
from .member_join import NoRedirect, checked_url, read_configuration
from .member_routing import connector_path
from .setup import SetupError, atomic_write, encoded, safe_target, setup_lock


CONFIG = '.taskcarry/workbuddy-chat.json'
PENDING = '.taskcarry/workbuddy-turn.json'
STATUS = '.taskcarry/workbuddy-chat-status.json'
EVENTS = ('UserPromptSubmit', 'Stop')
MAX_BODY = 1024 * 1024
END_WAIT_SECONDS = 10


@dataclass(frozen=True)
class AwaitingEnd:
    final_sha256: str
    observed_size: int


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def session_id(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', value) is not None


def device_call(root, cfg, action, **fields):
    target = connector_path(root, Path(cfg['host_home']), cfg.get('settings_scope', 'project'))
    entry = read_configuration(target).get('mcpServers', {}).get(cfg['server'])
    if not isinstance(entry, dict) or entry.get('url') != cfg['endpoint']:
        raise ValueError('The selected project connection changed.')
    url = checked_url(cfg['endpoint'].removesuffix('/mcp') + '/join')
    auth = entry.get('headers', {}).get('Authorization', '')
    if not re.fullmatch(r'Bearer [a-zA-Z0-9_-]{32,128}', auth):
        raise ValueError('Missing project member credential.')
    body = encoded(dict(action=action, session=digest(cfg['session_id']), **fields))
    if len(body) > MAX_BODY:
        raise ValueError('This exchange exceeds the device transport limit.')
    request = Request(cfg['endpoint'].removesuffix('/mcp') + '/member-capture', data=body,
                      headers={'Authorization':auth, 'Content-Type':'application/json', 'Accept':'application/json'})
    handlers = [NoRedirect()]
    if url.hostname.endswith('.ts.net'):
        handlers.append(ProxyHandler({}))
    for attempt in range(2):
        try:
            with build_opener(*handlers).open(request, timeout=3) as response:
                raw = response.read(8193)
                if len(raw) > 8192 or response.headers.get_content_type() != 'application/json':
                    raise ValueError('Unexpected project response.')
                result = json.loads(raw)
                if not isinstance(result, dict) or 'state' not in result:
                    raise ValueError('Incomplete project response.')
                return result
        except HTTPError as exc:
            if exc.code != 503 or attempt:
                raise
            time.sleep(0.12)


def ordinary(path):
    return not any(_linked(p) for p in (path, *path.parents))


def transcript(cfg, data):
    raw = data.get('transcript_path')
    if not isinstance(raw, str):
        return None
    path = Path(raw)
    project_files = Path(cfg['host_home']) / 'projects'
    if (not path.is_absolute() or '..' in path.parts or not ordinary(path)
            or not path.is_relative_to(project_files) or path.name != cfg['session_id'] + '.jsonl'):
        return None
    return path


def file_mark(path):
    try:
        stat = path.stat()
        return [stat.st_dev, stat.st_ino], stat.st_size
    except FileNotFoundError:
        return None, 0


def text_blocks(row, kind):
    blocks = row.get('content')
    if not isinstance(blocks, list):
        return None
    texts = [b['text'] for b in blocks if isinstance(b, dict) and b.get('type') == kind
             and isinstance(b.get('text'), str)]
    return '\n'.join(texts) if texts else None


def capture_input(prompt, host_turn):
    proof = {'prompt_hash': digest(prompt)}
    if os.name == 'nt' and isinstance(host_turn, str) and host_turn and len(prompt.encode('utf-8')) <= MAX_MESSAGE:
        # Only the active, authorized slot can contain input. Windows protects
        # it for this user between callbacks. The host's model input may differ.
        from .feishu.windows_secret import transform
        try:
            proof['sealed_input'] = base64.b64encode(transform(prompt.encode('utf-8'), encrypt=True)).decode('ascii')
        except OSError:
            pass  # Exact transcript matching still works without protected storage.
    return proof


def callback_input(start):
    if 'sealed_input' not in start or not start.get('host_turn') or os.name != 'nt':
        return None
    from .feishu.windows_secret import transform
    try:
        value = transform(base64.b64decode(start['sealed_input'], validate=True), encrypt=False).decode('utf-8')
    except (ValueError, OSError, UnicodeError):
        return None
    return value if digest(value) == start['prompt_hash'] else None


def bookkeeping(row):
    """After end_turn, a metadata-only tail cannot replace the completed answer."""
    kind = row.get('type')
    if not isinstance(kind, str) or any(word in kind.lower() for word in (
            'tool', 'function', 'reasoning', 'cancel', 'abort', 'interrupt', 'error', 'fail')):
        return False
    return not any(key in row for key in (
        'role', 'content', 'message', 'text', 'payload', 'input', 'output', 'tool_calls', 'error'))


def finished_pair(path, root, cfg, start, final_hint, submitted=None, *, report_pending_end=False, require_end=False):
    """Read one scoped, completed visible exchange after the submit callback."""
    identity, end = file_mark(path)
    if not identity or (start['identity'] is not None and identity != start['identity']) or end <= start['offset']:
        return None
    floor = max(0, end - MAX_WINDOW)
    with path.open('rb') as handle:
        handle.seek(floor)
        if floor:
            handle.readline(MAX_WINDOW)
        chunk = handle.read(end - handle.tell())
    if not chunk or not chunk.endswith(b'\n'):
        return None
    question = reply = reply_request = None
    native_input = new_user = ended = False
    position = end - len(chunk)
    for line in chunk.splitlines(keepends=True):
        position += len(line)
        try:
            row = json.loads(line)
        except (ValueError, UnicodeError):
            if position > start['offset']:
                return None
            question = reply = None
            continue
        if not isinstance(row, dict):
            return None
        if (row.get('sessionId') not in (None, cfg['session_id'])
                or (row.get('cwd') is not None and (not isinstance(row['cwd'], str) or Path(row['cwd']) != root))):
            if position > start['offset']:
                return None
            question = reply = None
            continue
        kind = row.get('type')
        if kind == 'message' and row.get('role') == 'user':
            question = reply = reply_request = None
            native_input = ended = False
            if row.get('isMeta') or row.get('isSidechain'):
                continue
            if position > start['offset']:
                if new_user:
                    return None
                new_user = True
            content = text_blocks(row, 'input_text')
            if not content:
                continue
            if digest(content) == start['prompt_hash']:
                question = content
            elif new_user and submitted is not None:
                question = submitted
                native_input = True
            else:
                # Older pending records have only the digest. Never recover
                # a different string from workspace instructions in this row.
                question = next((s for s in content.splitlines() if digest(s) == start['prompt_hash']), None)
        elif kind == 'message' and row.get('role') == 'assistant':
            reply = reply_request = None
            ended = False
            if not question or position <= start['offset'] or row.get('isSidechain') or row.get('isMeta'):
                continue
            blocks = row.get('content')
            if (not isinstance(blocks, list) or row.get('tool_calls')
                    or any(isinstance(b,dict) and b.get('type') in (
                        'function_call','tool_call','tool_use','function_call_output','tool_result') for b in blocks)):
                continue
            candidate = text_blocks(row, 'output_text')
            if row.get('status') == 'completed' or (row.get('status') is None and candidate == final_hint):
                reply = candidate
                reply_request = row.get('requestId')
        elif 'stopReason' in row:
            receipt = row.get('requestId')
            ended = bool(reply and row.get('stopReason') == 'end_turn' and isinstance(receipt, str) and receipt
                         and (not reply_request or reply_request == receipt) and not row.get('isSidechain')
                         and not any(k in row for k in ('error','role','content','tool_calls')))
            if not ended:
                reply = reply_request = None
        elif kind in ('usage', 'session_meta', 'turn_end', 'file-history-snapshot') or (ended and bookkeeping(row)):
            continue
        else:
            reply = reply_request = None
            ended = False
    if not question or not reply or (final_hint is not None and final_hint != reply):
        return None
    if (native_input or require_end) and not (new_user and ended):
        if new_user and report_pending_end:
            return AwaitingEnd(digest(reply), end)
        return None
    return question, reply


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def note(root, state, **metadata):
    atomic_write(safe_target(root, STATUS), encoded(dict(status=state, **metadata)))


@contextmanager
def capture_lock(root):
    # A local finalizer can briefly hold the same lock while retiring its slot.
    with ExitStack() as stack:
        for attempt in range(15):
            try:
                stack.enter_context(setup_lock(root))
                break
            except SetupError as exc:
                if exc.code != 'SETUP_BUSY' or attempt == 14:
                    raise
                time.sleep(0.025)
        yield


def launch_end_check(root, job):
    workspace = base64.urlsafe_b64encode(str(root).encode('utf-8')).decode('ascii')
    args = [sys.executable, '-I', '-B', '-X', 'utf8', '-m', 'taskcarry.workbuddy_capture',
            '--workspace64', workspace, '--finish']
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
    # WorkBuddy must see EOF on its hook pipes before it writes the terminal row.
    # Pass the protected question through a private pipe. No host handles or task text are inherited.
    process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               close_fds=True, **options)
    with process.stdin as pipe:
        pipe.write(encoded(job))


def matching_check(path, check_id):
    try:
        start = read_json(path)
    except FileNotFoundError:
        return None
    if start.get('end_check', {}).get('id') == check_id:
        return start
    return None


def finish_after_stop(root, job, call=device_call):
    """Confirm only the Stop callback's already visible candidate, after the host regains control."""
    check_id = job.get('id')
    if not isinstance(check_id, str) or not re.fullmatch(r'[0-9a-f]{32}', check_id):
        return
    pending = safe_target(root, PENDING)
    start = matching_check(pending, check_id)
    if not start:
        return
    check = start['end_check']
    cfg = read_json(safe_target(root, CONFIG))
    path = transcript(cfg, {'transcript_path': check['transcript']})
    until = time.monotonic() + min(END_WAIT_SECONDS, check['expires_at'] - time.time())
    seen = check['observed_size']
    outcome = 'complete_visible_pair_unavailable'
    details = {}
    try:
        if path is None or cfg['session_id'] != check['session_id']:
            return
        while time.monotonic() < until:
            if not matching_check(pending, check_id):
                return
            identity, size = file_mark(path)
            if not identity or (start['identity'] is not None and identity != start['identity']) or size < seen:
                break
            if size == seen:
                time.sleep(0.15)
                continue
            seen = size
            grant = call(root, cfg, 'status')
            if grant['state'] != 'active' or grant['generation'] != start['generation']:
                outcome = 'consent_changed'
                break
            submitted = callback_input({**start, 'sealed_input': job['protected_input']})
            if submitted is None:
                break
            pair = finished_pair(path, root, cfg, start, None, submitted, require_end=True)
            if not pair:
                continue
            if (digest(pair[1]) != check['final_sha256'] or time.monotonic() >= until
                    or not matching_check(pending, check_id)):
                break
            result = call(root, cfg, 'complete', request_id=start['request_id'], ticket=start['ticket'],
                          generation=start['generation'], user=pair[0], assistant=pair[1])
            outcome = 'shared' if result.get('accepted') else 'consent_changed'
            if result.get('accepted'):
                details['sha256'] = result['sha256']
            break
    except (OSError, ValueError, KeyError):
        outcome = 'project_or_host_unavailable'
    finally:
        with capture_lock(root):
            if matching_check(pending, check_id):
                pending.unlink(missing_ok=True)
                note(root, outcome, **details)


def handle(root, data, call=device_call, *, defer=launch_end_check):
    cfg = read_json(safe_target(root, CONFIG))
    event = data.get('hook_event_name')
    if (event not in EVENTS or data.get('session_id') != cfg['session_id'] or not data.get('cwd')
            or Path(data['cwd']) != root or data.get('agent_id') or data.get('subagent_id')):
        return
    path = transcript(cfg, data)
    with capture_lock(root):
        pending = safe_target(root, PENDING)
        if event == 'UserPromptSubmit':
            # Invalidate any prior unfinished exchange even when this request is offline.
            pending.unlink(missing_ok=True)
            prompt = data.get('prompt')
            if path is None or not isinstance(prompt, str) or not prompt.strip():
                return note(root, 'host_source_unavailable')
            ident, offset = file_mark(path)
            host_turn = data.get('generation_id') or data.get('turn_id')
            request_id = digest(host_turn) if isinstance(host_turn, str) and host_turn else secrets.token_hex(16)
            result = call(root, cfg, 'begin', request_id=request_id)
            ticket = result.get('ticket')
            if result['state'] != 'active' or not ticket:
                return note(root, 'sharing_off')
            atomic_write(pending, encoded(dict(request_id=request_id, host_turn=host_turn, ticket=ticket,
                         generation=result['generation'], identity=ident, offset=offset, **capture_input(prompt, host_turn))))
            return note(root, 'awaiting_final')
        if not pending.is_file():
            return
        start = read_json(pending)
        host_turn = data.get('generation_id') or data.get('turn_id')
        if start.get('host_turn') and host_turn and start['host_turn'] != host_turn:
            return
        if path is None or data.get('error') or data.get('interrupted') or data.get('stop_hook_active'):
            pending.unlink(missing_ok=True)
            return note(root, 'incomplete_exchange')
        grant = call(root, cfg, 'status')
        if grant['state'] != 'active' or grant['generation'] != start['generation']:
            pending.unlink(missing_ok=True)
            return note(root, 'consent_changed')
        if 'end_check' in start:
            if time.time() >= start['end_check']['expires_at']:
                pending.unlink(missing_ok=True)
                note(root, 'complete_visible_pair_unavailable')
            return
        submitted = callback_input(start)
        pair = None
        for delay in (0, 0.08, 0.2, 0.4):
            if delay:
                time.sleep(delay)
            pair = finished_pair(path, root, cfg, start, data.get('last_assistant_message') or None, submitted,
                                 report_pending_end=True)
            if isinstance(pair, AwaitingEnd):
                # The input and candidate are already identified. Some hosts append
                # end_turn only after this callback has exited.
                check_id = secrets.token_hex(16)
                protected = start.pop('sealed_input')
                start['end_check'] = dict(id=check_id, session_id=cfg['session_id'], transcript=str(path),
                                          final_sha256=pair.final_sha256, observed_size=pair.observed_size,
                                          expires_at=time.time() + END_WAIT_SECONDS)
                atomic_write(pending, encoded(start))
                note(root, 'awaiting_end_marker')
                try:
                    defer(root, {'id': check_id, 'protected_input': protected})
                except OSError:
                    pending.unlink(missing_ok=True)
                    note(root, 'project_or_host_unavailable')
                return
            if pair:
                break
        if pair is None:
            if start.pop('sealed_input', None) is not None:
                atomic_write(pending, encoded(start))
            return note(root, 'complete_visible_pair_unavailable')
        result = call(root, cfg, 'complete', request_id=start['request_id'], ticket=start['ticket'],
                      generation=start['generation'], user=pair[0], assistant=pair[1])
        pending.unlink(missing_ok=True)
        return note(root, 'shared' if result.get('accepted') else 'consent_changed',
                    sha256=result.get('sha256'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workspace64', required=True)
    parser.add_argument('--finish', action='store_true')
    args = parser.parse_args()
    root = None
    selected = False
    try:
        root = Path(base64.urlsafe_b64decode(args.workspace64).decode('utf-8'))
        raw = sys.stdin.buffer.read(MAX_BODY + 1)
        if len(raw) <= MAX_BODY and ordinary(root):
            data = json.loads(raw)
            if args.finish:
                if isinstance(data, dict):
                    finish_after_stop(root, data)
                return
            cfg = read_json(safe_target(root, CONFIG))
            selected = isinstance(data, dict) and data.get('session_id') == cfg['session_id'] and Path(data.get('cwd','')) == root
            if selected:
                handle(root, data)
    except Exception:
        # A disconnected project must not prevent the user from chatting or leak
        # the hook payload into host logs. Status contains only a fixed reason.
        if selected:
            try:
                note(root, 'project_or_host_unavailable')
            except Exception:
                pass
    print('{}')


if __name__ == '__main__':
    main()
