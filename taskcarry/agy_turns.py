"""Select the two visible messages from completed Antigravity transcript steps."""
import json
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit
from urllib.request import url2pathname
from uuid import UUID

from .core import _linked


MAX_WINDOW = 8 * 1024 * 1024
MAX_MESSAGE = 256 * 1024
USER = re.compile(r'\s*<USER_REQUEST>(.*?)</USER_REQUEST>\s*(?:<(?:ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>.*)?\Z', re.S)
FENCE = re.compile(r'(?ms)^([~' + chr(96) + r']{3,})([^\n]*)\n(.*?)^\1[ \t]*\r?$')
LOG_LINE = re.compile(r'(?im)^\s*(?:Traceback \(most recent call last\)|File "[^"]+", line \d+|at \S+ \(|PS [^\n]*>|(?:DEBUG|INFO|ERROR|WARN)\s*[:\[])')
BACKGROUND_ID = r'(?P<task>[A-Za-z0-9._-]{1,128}/task-(?P<step>[0-9]{1,16}))'
HOST_TIME = r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.+Z-]{8,40}'
BACKGROUND_START = re.compile(
    rf'(?:Created At: {HOST_TIME}\n)?(?:Tool is running as a background task with task id: |'
    rf'Background task is running: ){BACKGROUND_ID}(?:\n|$)')
COMPACT_RESULT = re.compile(rf'Host system notice: task {BACKGROUND_ID} finished with exit code (?P<code>-?\d+)\.')
SYSTEM_PREFIX = ('The following is a <SYSTEM_MESSAGE> not actually sent by the user. '
                 'It is provided by the system as important information to pay attention to.\n\n<SYSTEM_MESSAGE>\n')
SYSTEM_END = '\n</SYSTEM_MESSAGE>'
BACKGROUND_RESULT = re.compile(rf'Task id "{BACKGROUND_ID}" (?P<state>finished|failed|was canceled) with result:\n')
RESULT_CODE = re.compile(rf'(?:Created At: {HOST_TIME}\n)?(?:Completed At: {HOST_TIME}\n)?'
                         r'(?:The command|Command) exited with code (?P<code>-?\d+)\.(?:\n|$)')


def transcript_path(home, provider, cid):
    if provider not in {'antigravity', 'antigravity-cli', 'antigravity-ide'} or str(UUID(cid)) != cid:
        raise ValueError('Unrecognized conversation identity.')
    base = Path(home).absolute() / '.gemini' / provider / 'brain'
    path = base / cid / '.system_generated' / 'logs' / 'transcript.jsonl'
    if any(_linked(p) for p in (path, *path.parents)):
        raise ValueError('The selected history must be an ordinary local file.')
    return path


def workspace_path(value):
    """AGY uses both absolute paths and escaped local file URIs for a workspace."""
    if not isinstance(value, str):
        return None
    if value.lower().startswith('file:'):
        uri = urlsplit(value)
        if uri.netloc or uri.query or uri.fragment:
            return None
        # Windows clients also encode the drive separator; urllib checks for it before unquoting.
        uri_path = re.sub(r'^/([a-zA-Z])%3[aA]/', r'/\1:/', uri.path)
        value = url2pathname(uri_path)
    path = Path(value)
    return path if path.is_absolute() else None


def indexed_chats(home, provider, workspace, cid=None, *, archived=False):
    """Read only root conversation identities for exactly this workspace, never titles or bodies."""
    db_path = Path(home) / '.gemini' / provider / 'conversation_summaries.db'
    if not db_path.is_file() or any(_linked(p) for p in (db_path, *db_path.parents)):
        return []

    def matches(value):
        try:
            roots = json.loads(value)
            return isinstance(roots, list) and len(roots) == 1 and workspace_path(roots[0]) == workspace
        except (ValueError, TypeError, OSError):
            return False

    query = """SELECT conversation_id FROM conversation_summaries
               WHERE coalesce(parent_conversation_id, '') = '' AND coalesce(nesting_depth, 0) = 0
                 AND matches_workspace(workspace_uris)"""
    args = ()
    if cid is not None:
        query += ' AND conversation_id = ?'
        args = (cid,)
    found = []
    try:
        with closing(sqlite3.connect(db_path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
            db.create_function('matches_workspace', 1, matches)
            columns = {row[1] for row in db.execute('PRAGMA table_info(conversation_summaries)')}
            flags = [f'coalesce({name},0)=1' for name in ('archived', 'is_archived') if name in columns]
            if 'status' in columns:
                flags.append("upper(coalesce(status,'')) IN ('ARCHIVED','CONVERSATION_STATUS_ARCHIVED')")
            if flags:
                query += ' AND (' + ' OR '.join(flags) + ') = ?'
                args += (int(archived),)
            elif archived:
                return []
            for (ident,) in db.execute(query, args):
                try:
                    if str(UUID(ident)) == ident and (archived or transcript_path(home, provider, ident).is_file()):
                        found.append(ident)
                except (TypeError, AttributeError, ValueError, OSError):
                    continue
    except sqlite3.Error:
        # Some clients only implement lifecycle hooks and have no compatible index.
        return []
    return sorted(found)


def indexed_run(home, provider, workspace, cid):
    """Read the host's run boundary for one root chat in its exact workspace."""
    transcript_path(home, provider, cid)
    path = Path(home) / '.gemini' / provider / 'conversation_summaries.db'
    if not path.is_file() or any(_linked(p) for p in (path, *path.parents)):
        return None
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as db:
            row = db.execute("""SELECT workspace_uris, status, not_fully_idle, killed,
                last_user_input_time, last_user_input_step_index, step_count
                FROM conversation_summaries WHERE conversation_id=?
                AND coalesce(parent_conversation_id, '')='' AND coalesce(nesting_depth, 0)=0""",
                (cid,)).fetchone()
        if row is None:
            return None
        roots = json.loads(row[0])
        if not isinstance(roots, list) or len(roots) != 1 or workspace_path(roots[0]) != workspace:
            return None
    except (sqlite3.Error, OSError, TypeError, ValueError):
        return None
    return row[1:]


def recent_lines(stream):
    end = stream.seek(0, 2)
    if not end:
        return
    stream.seek(end - 1)
    if stream.read(1) != b'\n':
        return
    position = end - 1
    floor = max(0, end - MAX_WINDOW)
    partial = b''
    while position > floor:
        start = max(floor, position - 65536)
        stream.seek(start)
        lines = (stream.read(position - start) + partial).split(b'\n')
        yield from reversed(lines[1:])
        partial, position = lines[0], start
    if floor == 0 and partial:
        yield partial


def restore_visible_rows(path, rows):
    """Resolve only the two visible step bodies when the short transcript elided their middle."""
    needed = {row['step_index']: row for row in rows if 'content' in (row.get('truncated_fields') or ())}
    if not needed:
        return rows
    if path is None or _linked(path) or not path.is_file():
        return None
    restored = {}
    with path.open('rb') as stream:
        for line in recent_lines(stream):
            try:
                full = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if not isinstance(full, dict) or type(full.get('step_index')) is not int:
                continue
            index = full['step_index']
            row = needed.get(index)
            if row is None:
                continue
            if (index in restored or not row.get('created_at') or
                    any(full.get(k) != row.get(k) for k in ('type','source','status','created_at')) or
                    'content' in (full.get('truncated_fields') or ()) or full.get('tool_calls')):
                return None
            short, body = row.get('content'), full.get('content')
            if not isinstance(short, str) or not isinstance(body, str):
                return None
            parts = re.split(r'\n<truncated ([0-9]{1,12}) bytes>\n', short)
            if (len(parts) != 3 or not parts[0] or not parts[2] or not body.startswith(parts[0])
                    or not body.endswith(parts[2]) or
                    len(body.encode('utf-8')) != len((parts[0]+parts[2]).encode('utf-8')) + int(parts[1])):
                return None
            restored[index] = {**row, 'content':body, 'truncated_fields':[]}
            if len(restored) == len(needed):
                break
    if restored.keys() != needed.keys():
        return None
    return [restored.get(row['step_index'], row) for row in rows]


def background_receipt(content):
    """Read the host's result header. Command output can contain arbitrary text."""
    compact = COMPACT_RESULT.fullmatch(content)
    if compact:
        return compact['task'], compact['code'] == '0'
    if not content.startswith(SYSTEM_PREFIX) or not content.endswith(SYSTEM_END):
        return None
    header = BACKGROUND_RESULT.match(content, len(SYSTEM_PREFIX))
    if not header:
        return None
    code = RESULT_CODE.match(content, header.end(), len(content) - len(SYSTEM_END))
    return header['task'], bool(header['state'] == 'finished' and code and code['code'] == '0')


def accept_step(row, intermediate, background):
    """Remember unfinished tools until this root turn supplies their own receipts."""
    status, kind, source = row.get('status'), row.get('type'), row.get('source')
    if status == 'DONE' and not (background and (kind, source) == ('SYSTEM_MESSAGE', 'SYSTEM')):
        return True
    if status != 'DONE':
        if not intermediate or kind != 'GENERIC':
            return False
        if status == 'ERROR':
            # An intermediate tool error may still be followed by a valid visible answer.
            return True
        if status != 'RUNNING' or source != 'MODEL':
            return False
    content = row.get('content')
    if not isinstance(content, str) or row.get('tool_calls') or 'content' in (row.get('truncated_fields') or ()):
        return status == 'DONE'  # This notice provides no completion evidence.
    content = content.replace('\r\n', '\n')
    if status == 'RUNNING':
        start = BACKGROUND_START.match(content)
        if not start or start['step'] != str(row['step_index']):
            return False
        background[start['task']] = False
    else:
        receipt = background_receipt(content.rstrip('\n'))
        if receipt and receipt[0] in background:
            task, succeeded = receipt
            if not succeeded:
                return False
            background[task] = True
    return True


def indexed_pair(data, first, count, full_path=None):
    """Require a contiguous run ending in the host index's exact final step."""
    if type(first) is not int or type(count) is not int or not 0 <= first < count or not data.endswith(b'\n'):
        return None
    user = None
    expected = first
    users = 0
    background = {}
    for line in data.splitlines(keepends=True):
        try:
            row = json.loads(line)
        except (ValueError, UnicodeError):
            if user is not None:
                return None
            continue
        if not isinstance(row, dict) or type(row.get('step_index')) is not int:
            return None
        users += row.get('type') == 'USER_INPUT'
        if row['step_index'] < first and user is None:
            continue
        if row['step_index'] != expected or not accept_step(row, first < expected < count - 1, background):
            return None
        if expected == first:
            if (row.get('type'), row.get('source')) != ('USER_INPUT', 'USER_EXPLICIT'):
                return None
            user = row
        if expected > first and row.get('type') == 'USER_INPUT':
            return None
        expected += 1
    if (expected != count or user is None or not all(background.values())
            or (row.get('type'), row.get('source')) != ('PLANNER_RESPONSE','MODEL')
            or row.get('tool_calls')):
        return None
    visible = restore_visible_rows(full_path, (user, row))
    if not visible:
        return None
    question, answer = visible
    pair = visible_pair(first, user_visible(question.get('content')), answer.get('content'))
    return (pair, users == 1) if pair else None


def user_visible(content):
    if not isinstance(content, str):
        return None
    match = USER.fullmatch(content)
    if not match or content.count('<USER_REQUEST>') != 1 or content.count('</USER_REQUEST>') != 1:
        return None
    return match[1].removeprefix('\r\n').removeprefix('\n').removesuffix('\r\n').removesuffix('\n')


def visible_body(value):
    if not isinstance(value, str) or not value.strip() or len(value.encode('utf-8')) > MAX_MESSAGE:
        return None, True
    omitted = False
    def redact(match):
        nonlocal omitted
        body = match[3]
        if (len(body) > 900 or body.count('\n') > 15) and (match[2].strip().lower() in {
                'log', 'console', 'terminal', 'shell', 'powershell', 'bash', 'sh', 'stdout', 'stderr',
                'text', 'plaintext', ''} or LOG_LINE.search(body)):
            omitted = True
            return '[terminal output omitted]'
        return match[0]
    text = FENCE.sub(redact, value)
    if len(text) > 900 and len(LOG_LINE.findall(text)) >= 3:
        return None, True
    return text, omitted


def completed_turn(data):
    """Extract a visible pair; the caller establishes the host's terminal boundary."""
    if not data.endswith(b'\n'):
        return None
    user = final = None
    for line in data.splitlines():
        try:
            row = json.loads(line)
        except (ValueError, UnicodeError):
            user = final = None
            continue
        if not isinstance(row, dict):
            return None
        if row.get('type') == 'USER_INPUT':
            final = user = None
            if row.get('source') == 'USER_EXPLICIT' and row.get('status') == 'DONE':
                text = user_visible(row.get('content'))
                if text is not None and type(row.get('step_index')) is int and 'content' not in (row.get('truncated_fields') or ()):
                    user = (row['step_index'], text)
        elif row.get('type') == 'PLANNER_RESPONSE':
            final = None
            if (row.get('source') == 'MODEL' and row.get('status') == 'DONE' and not row.get('tool_calls')
                    and isinstance(row.get('content'), str) and 'content' not in (row.get('truncated_fields') or ())):
                final = row['content']
        elif row.get('type') == 'GENERIC':
            final = None
    if user is None or final is None:
        return None
    return visible_pair(user[0], user[1], final)


def visible_pair(index, prompt, final):
    question, q_gap = visible_body(prompt)
    answer, a_gap = visible_body(final)
    if question is None or answer is None:
        return None
    return {'turn_id': f'turn-{index:012d}', 'user': question, 'assistant': answer,
            'omissions': q_gap or a_gap}
