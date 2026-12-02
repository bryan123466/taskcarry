"""Version-addressed, permission-filtered reading on the existing project ledger."""
from __future__ import annotations

import json

from .store import GovernanceError
from .worker_channel import fail, fingerprint, packed, wire_size


KINDS = {
    'decision': ('governance_fact_history', ''),
    'observation': ('observation_history', ''),
    'checkpoint': ('checkpoints', ''),
    'source': ('worker_versions', 'source:'),
    'handback': ('worker_versions', 'handback:'),
    'disposition': ('worker_versions', 'disposition:'),
    'stage': ('stages', ''),
    'task': ('tasks', ''),
}


def bounded_text(value, label, maximum=240):
    if not isinstance(value, str) or not value.strip() or '\x00' in value or len(value) > maximum:
        fail('COLLABORATION_INVALID', 'Invalid ' + label + '.')
    return value.strip()


def teamscope(channel):
    return channel.binding['role'] == 'governor' or channel.binding['read_project_shared']


def reference(source):
    return {k: source[k] for k in ('reference_id', 'revision', 'content_sha256')}


def readable(channel, refs):
    try:
        for ref in refs:
            channel._source(ref)
        return True
    except GovernanceError:
        return False


def detail_page(data, offset, **metadata):
    """Return UTF-8 pages sized for the double-encoded MCP envelope."""
    if type(offset) is not int or not 0 <= offset <= len(data):
        fail('COLLABORATION_PAGE_INVALID', 'Use the returned byte offset.')
    if offset < len(data) and data[offset] & 0xc0 == 0x80:
        fail('COLLABORATION_PAGE_INVALID', 'The offset is not a UTF-8 boundary.')
    length = min(3072, len(data) - offset)
    while True:
        end = offset + length
        while end < len(data) and end > offset and data[end] & 0xc0 == 0x80:
            end -= 1
        result = dict(metadata, text=data[offset:end].decode('utf-8'), offset=offset, end=end,
                      next_offset=end if end < len(data) else None, complete=end == len(data), size=len(data))
        if wire_size(result) <= 15500 and len(packed(result)) <= 6600:
            return result
        if length < 4:
            fail('COLLABORATION_PAGE_INVALID', 'Metadata exceeds the page budget.')
        length //= 2


def list_page(channel, rows, selection, cursor, limit, **metadata):
    signature = fingerprint([channel.project_id, channel.actor, channel.binding['revision'], selection])
    after = channel._cursor(cursor, signature, signature) if cursor else ''
    if not isinstance(after, str):
        fail('WORKER_CURSOR_INVALID', 'Invalid collaboration cursor.')
    result = dict(metadata, items=[], has_more=False, next_cursor=None, read_only=True)
    for key, item in rows(after):
        candidate = {**result, 'items': result['items'] + [item]}
        if len(result['items']) >= limit or len(packed(candidate)) > 6200 or wire_size(candidate) > 14000:
            if not result['items']:
                fail('WORKER_RESPONSE_TOO_LARGE', 'Select a smaller item.')
            result.update(has_more=True, next_cursor=channel._encode(signature, signature, last))
            break
        result['items'].append(item)
        last = key
    result['returned'] = len(result['items'])
    return result


def _fields(value, names):
    return {name: value[name] for name in names.split() if name in value}


class ProjectHistory:
    def __init__(self, channel):
        self.channel = channel
        self.store = channel.store

    def project(self, kind, value):
        """Project only business evidence. Checkpoint file layers and private source bytes stay in their tools."""
        full = teamscope(self.channel)
        if kind == 'source':
            ref = reference(value)
            if value.get('state') != 'active' or not readable(self.channel, [ref]):
                return None
            return _fields(value, 'reference_id revision display_title content_sha256 media_type size task_id owner_binding_id')
        if not full:
            return None
        if kind == 'decision':
            return value if value.get('kind') == 'decision' else None
        if kind in ('handback', 'disposition'):
            refs = list(value.get('sources', []))
            if kind == 'disposition':
                base = self.store.get('worker_versions', 'handback:{}:{}'.format(
                    value['handback_id'], value['handback_revision']))
                if not base:
                    return None
                refs += base.get('sources', [])
                value = {**value, 'task_id': base['task_id']}
            if not readable(self.channel, refs):
                return None
            return _fields(value, 'task_id binding_id actor_binding_id handback_id handback_revision disposition_id revision kind state verdict summary next_step sources')
        fields = {
            'task': 'task_id title workstream state latest_checkpoint next_step updated_at',
            'checkpoint': 'checkpoint_id task_id state decision next_step created_at',
            'observation': 'observation_id task_id source_ref source_revision revision summary relations fingerprint recorded_at',
            'stage': 'stage_id task_id state status summary base commit created_at updated_at',
        }
        return _fields(value, fields[kind])

    def exact(self, kind, key, sha=None):
        if kind not in KINDS or not isinstance(key, str) or not 0 < len(key) <= 650:
            fail('COLLABORATION_UNAVAILABLE', 'The selected record is unavailable.')
        collection, prefix = KINDS[kind]
        value = self.store.get(collection, key) if key.startswith(prefix) else None
        item = self.project(kind, value) if value else None
        if item is None or (sha is not None and fingerprint(item) != sha):
            fail('COLLABORATION_UNAVAILABLE', 'The selected record is unavailable.')
        return item

    def read(self, kind=None, key=None, sha256=None, task_id=None, query=None, cursor=None, limit=8, offset=0):
        if key is not None:
            item = self.exact(kind, key, sha256)
            return detail_page(packed(item), offset, kind=kind, key=key, sha256=fingerprint(item))
        if sha256 or offset:
            fail('COLLABORATION_INVALID', 'Select one version to read its content.')
        needle = (query or '').strip().casefold()
        def rows(after):
            for category in sorted([kind] if kind else KINDS):
                if not teamscope(self.channel) and category != 'source':
                    continue
                collection, prefix = KINDS[category]
                previous, _, start = after.partition('|')
                if after and category < previous:
                    continue
                with self.store._connect(readonly=True) as db:
                    records = db.execute('SELECT key,value FROM records WHERE collection=? AND key GLOB ? '
                                         'AND key>? ORDER BY key', (collection, prefix + '*', start if previous == category else ''))
                    for rid, raw in records:
                        item = self.project(category, json.loads(raw))
                        if item is None or (task_id and item.get('task_id') != task_id):
                            continue
                        if needle and needle not in (rid + ' ' + json.dumps(item, ensure_ascii=False)).casefold():
                            continue
                        title = next((item[k] for k in ('statement','display_title','title','summary','decision','next_step')
                                      if isinstance(item.get(k), str) and item[k]), rid)
                        yield category + '|' + rid, {
                            'kind': category, 'key': rid, 'sha256': fingerprint(item), 'title': title[:190],
                            **_fields(item, 'task_id fact_id source_id source_revision revision standing verdict state'),
                        }
        return list_page(self.channel, rows, ['history', kind, task_id, needle], cursor, limit,
                         scope='authorized project records', project_id=self.channel.project_id)
