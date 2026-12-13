"""Identify local Codex chats and confirm a final reply for an opted-in turn."""
from contextlib import closing
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from uuid import UUID

from .agy_turns import visible_body
from .codex_host import CodexHost
from .store import GovernanceError
from .core import _linked

_desktop_reader = None

def valid_id(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def local_path(value):
    if not isinstance(value, str):
        return None
    if os.name == 'nt' and value.startswith('\\\\?\\') and re.match(r'^[a-zA-Z]:\\', value[4:]):
        value = value[4:]
    path = Path(value)
    return path if path.is_absolute() else None


def chats(home, workspace, cid=None, *, archived=False, strict=False):
    """Index metadata only. A workspace must match a top-level user chat exactly."""
    codex_home = Path(os.getenv('CODEX_HOME') or Path(home) / '.codex')
    index_dir = Path(os.getenv('CODEX_SQLITE_HOME') or codex_home)
    if not index_dir.is_absolute() or not codex_home.is_absolute() or not index_dir.is_dir():
        return {}
    databases = [(int(m[1]), p) for p in index_dir.glob('state_*.sqlite')
                 if (m := re.fullmatch(r'state_(\d{1,5})\.sqlite', p.name))]
    if not databases:
        return {}
    db = max(databases)[1]
    if any(_linked(p) for p in (db, *db.parents)):
        return {}
    roots = [str(workspace)]
    if os.name == 'nt':
        roots.append('\\\\?\\' + str(workspace))
    marks = ','.join('?' for _ in roots)
    collate = ' COLLATE NOCASE' if os.name == 'nt' else ''
    query = ("SELECT id,rollout_path FROM threads WHERE archived=? AND thread_source IN ('user','agent_created_thread') "
             "AND source IN ('vscode','cli') AND agent_path IS NULL AND attached_thread_parent_id IS NULL "
             f"AND cwd{collate} IN ({marks})")
    if cid is not None:
        query += ' AND id=?'
        roots.append(cid)
    found = {}
    try:
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=0.25)) as conn:
            for ident, raw in conn.execute(query, [int(archived), *roots]):
                if archived:
                    if valid_id(ident):
                        found[ident] = None  # The archive flag remains authoritative if the rollout has moved.
                    continue
                path = local_path(raw)
                if not valid_id(ident) or not path or not path.is_relative_to(codex_home / 'sessions'):
                    continue
                parts = path.relative_to(codex_home / 'sessions').parts
                if (len(parts) == 4 and all(re.fullmatch(pattern, part) for pattern, part in
                        zip((r'\d{4}', r'\d{2}', r'\d{2}'), parts[:3]))
                        and path.name.startswith('rollout-') and path.name.endswith('-' + ident + '.jsonl')
                        and path.is_file() and not any(_linked(p) for p in (path, *path.parents))):
                    found[ident] = path
    except sqlite3.Error as exc:
        if strict and getattr(exc, 'sqlite_errorcode', None) in (sqlite3.SQLITE_ERROR, sqlite3.SQLITE_SCHEMA):
            raise GovernanceError('HOST_PROTOCOL_ERROR', 'The local Codex index has an unrecognized layout.') from exc
        return {}
    except OSError:
        return {}
    return found


def windows_app_reader():
    """Resolve the current user's registered Codex desktop package when PATH lacks its CLI."""
    system = os.environ.get('SystemRoot')
    if not system:
        return None
    powershell = Path(system) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    if not powershell.is_absolute() or not powershell.is_file():
        return None
    query = ("[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
             "$p=Get-AppxPackage -Name OpenAI.Codex -ErrorAction Stop | "
             "Where-Object PackageFamilyName -eq OpenAI.Codex_2p2nqsd0c76g0 | "
             "Sort-Object Version -Descending | Select-Object -First 1;"
             "if($p){[Console]::Write($p.InstallLocation)}")
    try:
        result = subprocess.run([str(powershell), '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', query],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=8,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True)
        install = Path(result.stdout.decode('utf-8').strip())
        binary = install / 'app/resources/codex.exe'
        return str(binary) if install.is_absolute() and binary.is_file() else None
    except (OSError, subprocess.SubprocessError, UnicodeError, ValueError):
        return None


def reader(home):
    global _desktop_reader
    executable = shutil.which('codex.exe' if os.name == 'nt' else 'codex')
    if not executable and os.name == 'nt':
        if not _desktop_reader or not Path(_desktop_reader).is_file():
            _desktop_reader = windows_app_reader()
        executable = _desktop_reader
    if not executable:
        raise GovernanceError('HOST_UNAVAILABLE', 'The local Codex history reader is unavailable.')
    host = CodexHost(executable, os.getenv('CODEX_HOME') or Path(home) / '.codex')
    if os.environ.get('CODEX_SQLITE_HOME'):
        host.env['CODEX_SQLITE_HOME'] = os.environ['CODEX_SQLITE_HOME']
    return host


def turns(host, cid, *, limit=32, cursor=None):
    """Read identifiers and completion states without loading message items."""
    page = host._run([('thread/turns/list', {'threadId': cid, 'limit': limit, 'cursor': cursor,
                        'sortDirection': 'desc', 'itemsView': 'notLoaded'})])['results'][0]
    host._validate_page(page, limit)
    rows = []
    for item in page['data']:
        if (not valid_id(item.get('id')) or item.get('items') != []
                or item.get('status') not in ('completed', 'inProgress', 'interrupted', 'failed')):
            raise GovernanceError('HOST_PROTOCOL_ERROR', 'Unexpected Codex turn metadata.')
        rows.append((item['id'], item['status']))
    return rows, page.get('nextCursor')


def new_turns(host, cid, frontier):
    """Stop at the consent boundary even if the local history has changed."""
    rows = []
    cursor = None
    seen = set()
    while True:
        page, cursor = turns(host, cid, cursor=cursor)
        for tid, state in page:
            if tid == frontier:
                return list(reversed(rows))
            if tid in seen:
                raise GovernanceError('HOST_PROTOCOL_ERROR', 'Duplicate turn while paging through Codex history.')
            seen.add(tid)
            rows.append((tid, state))
        if not cursor:
            if frontier is not None:
                raise GovernanceError('CAPTURE_HISTORY_CHANGED', 'The saved conversation boundary is unavailable.')
            return list(reversed(rows))
        if not page:
            raise GovernanceError('HOST_PROTOCOL_ERROR', 'Empty continuation page in Codex history.')


def visible_pair(host, cid, tid):
    """Project the visible question and final answer of one completed turn."""
    base = {'threadId': cid, 'turnId': tid, 'limit': 1,
            'deferOutput': {'commandExecution': True, 'mcpToolCall': True}}
    result = host._run([('thread/items/list', {**base, 'sortDirection': direction})
                        for direction in ('asc', 'desc')])['results']
    items = []
    for page in result:
        host._validate_page(page, 1)
        if not page['data']:
            return None
        row = page['data'][0]
        if row.get('turnId') != tid or not isinstance(row.get('item'), dict):
            raise GovernanceError('HOST_PROTOCOL_ERROR', 'Codex returned an unexpected turn item.')
        items.append(row['item'])
    question, answer = items
    for item in (question, answer):
        if not isinstance(item.get('type'), str) or not item['type']:
            raise GovernanceError('HOST_PROTOCOL_ERROR', 'Codex returned an item without its type.')
    if question['type'] != 'userMessage' or answer['type'] != 'agentMessage':
        known = {'userMessage', 'agentMessage', 'functionCallOutput', 'functionCall', 'commandExecution',
                 'reasoning', 'plan', 'fileChange', 'mcpToolCall', 'dynamicToolCall', 'collabAgentToolCall',
                 'webSearch', 'imageView', 'imageGeneration', 'enteredReviewMode', 'exitedReviewMode',
                 'contextCompaction', 'hookPrompt'}
        if question['type'] not in known or answer['type'] not in known:
            raise GovernanceError('HOST_PROTOCOL_ERROR', 'Codex returned an unrecognized turn boundary item.')
        return None
    moderation = answer.get('moderation')
    if ('phase' not in answer or answer['phase'] not in (None, 'commentary', 'final_answer')
            or moderation is not None and not isinstance(moderation, dict)):
        raise GovernanceError('HOST_PROTOCOL_ERROR', 'Codex returned an unrecognized answer visibility format.')
    if (answer['phase'] != 'final_answer' or answer.get('delivery') == 'async'
            or moderation and (moderation.get('moderated') or moderation.get('display'))):
        return None
    content = question.get('content')
    if (not isinstance(answer.get('text'), str) or not isinstance(content, list)
            or not all(isinstance(part, dict) and isinstance(part.get('type'), str)
                       and (part['type'] != 'text' or isinstance(part.get('text'), str)) for part in content)):
        raise GovernanceError('HOST_PROTOCOL_ERROR', 'Codex returned an unrecognized visible text format.')
    parts = [part['text'] for part in content if part.get('type') == 'text' and isinstance(part.get('text'), str)]
    user, user_gap = visible_body('\n'.join(parts))
    final, final_gap = visible_body(answer.get('text'))
    if user is None or final is None:
        return None
    return {'turn_id': tid, 'user': user, 'assistant': final,
            'omissions': user_gap or final_gap or len(parts) != len(content)}
