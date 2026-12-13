"""Curated snapshots, team discussions and targeted reads of consented turns."""
from __future__ import annotations

import json
import re
from unicodedata import normalize
from datetime import datetime, timedelta, timezone

from .conversation_capture import SHARED_TURN_LIMIT, host_archived, recent_turns
from .core import _id
from .project_history import ProjectHistory, bounded_text, detail_page, list_page, readable, teamscope
from .store import GovernanceError, now
from .worker_channel import fail, fingerprint, packed
from .worker_tools import TURN_READ_GUIDANCE


class SharedTurnUnavailable(GovernanceError):
    """The same public response for missing, outdated and inaccessible turns."""

    def __init__(self):
        super().__init__('COLLABORATION_UNAVAILABLE', 'The requested material is unavailable to this member.',
                         {'if_turn_missing': TURN_READ_GUIDANCE})


def unavailable():
    fail('COLLABORATION_UNAVAILABLE', 'The requested material is unavailable to this member.')

def sharing_state(store, epoch, owner, *, archived=None):
    enabled = generation = 0
    with store._connect(readonly=True) as db:
        for (raw,) in db.execute("""SELECT value FROM records WHERE collection='capture_sessions'
                AND json_extract(value,'$.owner')=? AND json_extract(value,'$.epoch')=?""", (owner, epoch)):
            s = json.loads(raw)
            generation += s['generation']
            if s['state'] == 'active':
                if not host_archived(store, s):
                    enabled += 1
                    continue
                generation += 1  # Same settings revision once the watcher persists retirement.
            elif s['state'] != 'retired':
                continue
            if archived is not None:
                archived.add(s['conversation_id'])
    return {'mode':'recent_turns', 'retention_limit':SHARED_TURN_LIMIT, 'enabled_chats':enabled, 'settings_revision':generation,
            'lookup':'taskcarry_turn_read'}


def check_fields(record, allowed):
    if not isinstance(record, dict) or set(record) - set(allowed.split()):
        fail('COLLABORATION_INVALID', 'Unexpected collaboration record fields.')


class ProjectCollaboration:
    def __init__(self, channel):
        self.channel = channel
        self.store = channel.store
        self.history = ProjectHistory(channel)

    def project_history(self, **args):
        return self.history.read(**args)

    def member_lookup(self, query, limit=8, cursor=None):
        """Resolve a label without loading any chat or revealing another project's roster."""
        if not teamscope(self.channel):
            unavailable()
        name = bounded_text(query, 'member name', 160)
        needle = normalize('NFKC', name).casefold()
        with self.store._connect(readonly=True) as db:
            members = db.execute("""SELECT key, json_extract(value,'$.display_name'), json_extract(value,'$.role')
                FROM records WHERE collection='worker_bindings' AND json_extract(value,'$.project_id')=?
                AND json_extract(value,'$.state')='active' ORDER BY key""", (self.channel.project_id,)).fetchall()
            published = self.published_role_labels(db, {key for key, label, _ in members if not label})
        candidates = {}
        for key, display_name, role in members:
            label = display_name or published.get(key, key)
            item = {'binding_id': key, 'display_name': label, 'role': role}
            if name == key:
                candidates = {key: item}
                break
            names = {key, label, label.partition(' · ')[0]}
            short = re.match(r'^([a-z]+\d+)-', key, re.I)
            if short:
                names.add(short[1])
            if any(normalize('NFKC', value.strip()).casefold() == needle for value in names):
                candidates[key] = item
        count = len(candidates)
        state = 'not_found' if not count else ('matched' if count == 1 else 'ambiguous')
        return list_page(self.channel, lambda after: ((k, v) for k, v in candidates.items() if k > after),
                         ['member_lookup', needle, list(candidates.values())], cursor, limit,
                         state=state, total=count, raw_turns_loaded=0)

    def published_role_labels(self, db, unnamed):
        """Recover an older role's label only from an unambiguous published workline."""
        if not unnamed:
            return {}
        entries = self.store.get("project_snapshots", "current", {}).get("entries", [])
        if not entries:
            return {}
        owners = {}
        for (key,) in db.execute("SELECT key FROM records WHERE collection='worker_bindings' "
                                 "AND json_extract(value,'$.project_id')=?", (self.channel.project_id,)):
            owners.setdefault(key.casefold(), set()).add(key)
            short = re.match(r"^([a-z]+\d+)-", key, re.I)
            if short:
                owners.setdefault(short[1].casefold(), set()).add(key)
        labels = {}
        for entry in entries:
            owner = entry.get("owner", "").strip().casefold()
            keys = owners.get(owner, set())
            if entry["kind"] != "workline" or len(keys) != 1 or keys.isdisjoint(unnamed):
                continue
            prefix, separator, name = entry["title"].partition(" · ")
            if separator and name.strip() and prefix.strip().casefold() == owner and self.visible(entry):
                key, = keys
                labels.setdefault(key, set()).add(entry["title"])
        return {key: next(iter(titles)) for key, titles in labels.items() if len(titles) == 1}

    def ref_list(self, value):
        if not isinstance(value, list) or len(value) > 16:
            fail('COLLABORATION_INVALID', 'Select up to 16 exact shared sources.')
        for ref in value:
            if not isinstance(ref, dict) or set(ref) != {'reference_id','revision','content_sha256'}:
                fail('COLLABORATION_INVALID', 'Supply exact source references.')
            version = self.channel._source(ref)
            current = self.store.get('worker_sources', ref['reference_id'])
            if any(s['state'] != 'active' or s['visibility'] != 'project' for s in (current, version)):
                unavailable()
        return value

    def visible(self, record):
        refs = record.get('sources', [])
        if not readable(self.channel, refs):
            return False
        return teamscope(self.channel) or (record.get('audience') == 'selected' and bool(refs)
            and all(ref in self.channel.binding.get('read_references', ()) for ref in refs))

    def decision(self, pointer, *, current=False):
        if not isinstance(pointer, dict) or set(pointer) != {'kind','key','sha256'} or pointer['kind'] != 'decision':
            fail('COLLABORATION_DECISION_REQUIRED', 'Link the exact registered decision and fingerprint.')
        item = self.history.exact('decision', pointer['key'], pointer['sha256'])
        if current:
            base, _, _ = pointer['key'].rpartition(':')
            latest = self.store.get('governance_facts', base)
            if not latest or latest['revision'] != item['revision'] or latest['standing'] != 'current':
                fail('COLLABORATION_DECISION_REQUIRED', 'Use the effective decision revision.')
        return pointer

    def entry(self, data):
        check_fields(data, 'id kind title summary owner state task_id sources decision audience')
        result = {'id': _id(data.get('id'), 'Entry'), 'kind': data.get('kind'),
                  'title': bounded_text(data.get('title'), 'title', 100),
                  'summary': bounded_text(data.get('summary'), 'summary', 440),
                  'audience': data.get('audience', 'internal'),
                  'sources': self.ref_list(data.get('sources', []))}
        if result['kind'] not in ('workline','milestone','decision') or result['audience'] not in ('internal','selected'):
            fail('COLLABORATION_INVALID', 'Unknown entry kind or audience.')
        if result['audience'] == 'selected' and (not result['sources'] or data.get('decision')):
            fail('COLLABORATION_SCOPE_DENIED', 'An external entry needs approved source versions only.')
        for key in ('owner','state'):
            if key in data:
                result[key] = bounded_text(data[key], key, 120)
        if 'task_id' in data:
            self.channel.core._task(data['task_id'])
            result['task_id'] = data['task_id']
        if 'decision' in data:
            result['decision'] = self.decision(data['decision'])
        return result

    def overview_publish(self, mode, expected_revision=None, entries=None, plan_id=None):
        self.channel._governor()
        if mode == 'execute':
            return self.channel._execute('overview_publish', plan_id)
        if mode != 'plan' or not isinstance(entries, list) or len(entries) > 128:
            fail('COLLABORATION_INVALID', 'Plan a snapshot with up to 128 entries.')
        rows = [self.entry(entry) for entry in entries]
        if len({row['id'] for row in rows}) != len(rows):
            fail('COLLABORATION_INVALID', 'Snapshot entry IDs must be unique.')
        head = self.store.get('project_snapshots', 'current') or {}
        if expected_revision != head.get('revision', 0):
            fail('WORKER_REVISION_CONFLICT', 'Read the current snapshot before updating it.')
        result = self.channel._plan('overview_publish', {'entries': rows}, {'expected': expected_revision})
        result['review'] = {'entry_count': len(rows), 'entries_sha256': fingerprint(rows), 'expected_revision': expected_revision}
        return result

    def apply_overview(self, payload, guards):
        self.channel._governor()
        rows = [self.entry(row) for row in payload['entries']]
        head = self.store.get('project_snapshots', 'current') or {}
        if head.get('revision', 0) != guards['expected']:
            fail('WORKER_REVISION_CONFLICT', 'The snapshot has changed.')
        digest = fingerprint(rows)
        if head.get('sha256') == digest:
            return {'revision': head['revision'], 'sha256': digest, 'effects_executed': False}
        snap = {'revision': guards['expected'] + 1, 'entries': rows, 'sha256': digest, 'updated_at': now()}
        snap['event_position'] = self.store._local.connection.execute('SELECT coalesce(max(sequence),0) FROM events').fetchone()[0]
        self.store.put('project_snapshots', str(snap['revision']), snap)
        self.store.put('project_snapshots', 'current', snap)
        self.store.event('project_snapshot_published', {'revision': snap['revision'], 'sha256': digest})
        return {'revision': snap['revision'], 'sha256': digest, 'effects_executed': True}

    def project_overview(self, revision=None, entry_id=None, limit=8, cursor=None):
        full = teamscope(self.channel)
        if revision is not None and not full:
            unavailable()
        head = self.store.get('project_snapshots', 'current') or {'revision': 0, 'entries': []}
        snap = head if revision is None else self.store.get('project_snapshots', str(revision))
        if snap is None:
            unavailable()
        def projected(row):
            if not self.visible(row):
                return False
            if revision is not None:
                live = by_id.get(row['id'])
                return live is None or self.visible(live)
            return True
        by_id = {row['id']: row for row in head['entries']}
        shown = sorted((row for row in snap['entries'] if projected(row)), key=lambda row: row['id'])
        stamp = fingerprint(shown)
        info = {'view_sha256': stamp, 'entry_count': len(shown),
                'project': self.store.get('config', 'project')['name']}
        if full:
            info.update(revision=snap['revision'], updated_at=snap.get('updated_at'), published=bool(snap['revision']))
            if snap.get('event_position') is not None:
                with self.store._connect(readonly=True) as db:
                    info['later_evidence'] = bool(db.execute("SELECT 1 FROM events WHERE sequence>? AND kind IN "
                        "('governance_fact_recorded','worker_handback','worker_disposition','stage_received') LIMIT 1",
                        (snap['event_position'],)).fetchone())
        if entry_id:
            entry = next((row for row in shown if row['id'] == entry_id), None)
            if not entry:
                unavailable()
            return {**info, 'entry': entry}
        def rows(after):
            for row in shown:
                if row['id'] > after:
                    yield row['id'], {k: row[k] for k in ('id','title','kind','summary','owner','state') if k in row}
        return list_page(self.channel, rows, ['snapshot', stamp], cursor, limit, **info)

    def _topic(self, topic_id, revision=None):
        head = self.store.get('discussion_topics', _id(topic_id, 'Topic'))
        if not head or not self.visible(head):
            unavailable()
        if revision is None:
            return head
        item = self.store.get('discussion_versions', f'{topic_id}:{revision}')
        if not item or not self.visible(item):
            unavailable()
        return item

    def discussion(self, topic_id=None, revision=None, state=None, task_id=None, participant=None,
                   query=None, since=None, until=None, limit=8, cursor=None, offset=None):
        if topic_id:
            topic = self._topic(topic_id, revision)
            pointer = self.store.get('discussion_turn_links', f"{topic_id}:{topic['revision']}")
            if pointer:
                session = self.store.get('capture_sessions', pointer['conversation_id'])
                entries = self.turn_index(session) if teamscope(self.channel) else []
                if not any(all(entry[k] == pointer[k] for k in ('turn_id','revision','sha256')) for entry in entries):
                    pointer = None
            result = {'topic': topic, 'turn': pointer, 'sha256': fingerprint(topic), 'raw_turns_loaded': 0}
            if offset is not None or len(packed(result)) > 6000:
                return detail_page(packed(result), offset or 0, topic_id=topic_id, revision=topic['revision'],
                                   sha256=fingerprint(topic), raw_turns_loaded=0)
            return result
        if revision is not None:
            unavailable()
        needle = (query or '').strip().casefold()
        recent = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        def rows(after):
            with self.store._connect(readonly=True) as db:
                sql = ("SELECT key,value FROM records WHERE collection='discussion_topics' ORDER BY "
                       "json_extract(value,'$.updated_at') DESC,key")
                for id_, raw in db.execute(sql):
                    item = json.loads(raw)
                    # Inverting timestamp digits gives a sortable key for newest-first pagination.
                    order = item['updated_at'].translate(str.maketrans('0123456789','9876543210')) + '|' + id_
                    if order <= after or not self.visible(item):
                        continue
                    if (state and item['state'] != state) or (not state and item['state'] == 'archived'):
                        continue
                    if not state and item['state'] == 'resolved' and item['updated_at'] < recent:
                        continue
                    if task_id and item['task_id'] != task_id or participant and participant not in item['participants']:
                        continue
                    if since and item['updated_at'] < since or until and item['updated_at'] > until:
                        continue
                    if needle and needle not in (item['title'] + ' ' + item['summary'] + ' ' + id_).casefold():
                        continue
                    preview = {k: item[k] for k in ('topic_id','task_id','title','state','revision','owner','author','updated_at')}
                    yield order, {**preview, 'summary': item['summary'][:220]}
        return list_page(self.channel, rows, ['topics',state,task_id,participant,needle,since,until], cursor, limit,
                         raw_turns_loaded=0)

    def discussion_update(self, mode, topic_id=None, task_id=None, workspace_id=None, expected_revision=None,
                          record=None, plan_id=None):
        if mode == 'execute':
            return self.channel._execute('discussion_update', plan_id)
        if mode != 'plan':
            fail('COLLABORATION_INVALID', 'Use discussion to read a topic.')
        payload = {'topic_id': topic_id, 'task_id': task_id, 'workspace_id': workspace_id, 'record': record}
        topic = self.prepare_topic(payload, expected_revision)
        guards = {'expected': expected_revision}
        if record.get('include_current_turn'):
            cid = topic['conversation_id']
            session = self.store.get('capture_sessions', cid)
            capture = {'conversation_id': cid, 'generation': session['generation'], 'start': session['cursor']}
            if session['provider'] == 'codex':
                from pathlib import Path
                from . import codex_capture
                root = self.channel._assignment(task_id, workspace_id, 'progress')[0]
                if cid not in codex_capture.chats(Path.home(), root, cid):
                    unavailable()
                rows, _ = codex_capture.turns(codex_capture.reader(Path.home()), cid, limit=1)
                if (not rows or rows[0][0] == session.get('frontier')
                        or rows[0][1] not in ('inProgress', 'interrupted')):
                    fail('CAPTURE_UNAVAILABLE', 'Start a new turn in the selected chat after enabling capture.')
                capture['turn_id'] = rows[0][0]
            guards['capture'] = capture
        result = self.channel._plan('discussion_update', payload, guards)
        result['review'] = {k:topic[k] for k in ('topic_id','title','action','revision','summary','audience')}
        return result

    def prepare_topic(self, payload, expected):
        self.channel._assignment(payload['task_id'], payload['workspace_id'], 'progress')
        if not teamscope(self.channel) or not self.channel.binding.get('share_project'):
            unavailable()
        tid = _id(payload['topic_id'], 'Topic')
        record = payload['record']
        check_fields(record, 'action title summary sources decision conversation_id include_current_turn notify audience')
        prior = self.store.get('discussion_topics', tid)
        if prior and not self.visible(prior):
            unavailable()
        if type(expected) is not int or expected != (prior['revision'] if prior else 0):
            fail('WORKER_REVISION_CONFLICT', 'Read the current topic before replying.')
        action = record.get('action')
        if (not prior and action != 'open') or (prior and action not in ('update','reply','resolve','archive','reopen')):
            fail('COLLABORATION_INVALID', 'Use open for a new topic and an explicit action for a revision.')
        actor = self.channel.actor
        if prior and (action != 'reply' or 'title' in record) and prior['owner'] != actor:
            self.channel._governor()
        if prior and prior['state'] != 'open' and action not in ('reopen','archive'):
            fail('COLLABORATION_INVALID', 'Reopen the topic before continuing the discussion.')
        audience = record.get('audience', prior['audience'] if prior else 'internal')
        if audience not in ('selected','internal'):
            fail('COLLABORATION_INVALID', 'Unknown audience.')
        if audience == 'selected' or prior and audience != prior['audience']:
            self.channel._governor()
        sources = self.ref_list(record.get('sources', prior.get('sources', []) if prior else []))
        if prior and any(ref not in sources for ref in prior['sources']) and action == 'reply':
            fail('COLLABORATION_SCOPE_DENIED', 'A reply must retain its parent source scope.')
        if audience == 'selected' and (not sources or (prior and prior['audience'] == 'internal')
                or record.get('conversation_id') or record.get('include_current_turn') or action == 'resolve'):
            fail('COLLABORATION_SCOPE_DENIED', 'Externally selected topics may cite approved source versions only.')
        decision = None
        if action == 'resolve':
            decision = self.decision(record.get('decision'), current=True)
        elif 'decision' in record:
            fail('COLLABORATION_INVALID', 'Attach the effective decision when resolving the topic.')
        conversation = record.get('conversation_id', prior.get('conversation_id') if prior else None)
        attach = record.get('include_current_turn', False)
        if type(attach) is not bool:
            fail('COLLABORATION_INVALID', 'include_current_turn must be boolean.')
        if attach:
            choices = [s for s in self.store.list('capture_sessions') if s['owner'] == actor
                       and s['task_id'] == payload['task_id'] and s['state'] == 'active'
                       and s['epoch'] == self.channel._epoch()
                       and (not record.get('conversation_id') or s['conversation_id'] == record['conversation_id'])
                       and not host_archived(self.store, s)]
            if not choices:
                fail('CAPTURE_UNAVAILABLE', 'Open Tasks & people on the local board and turn on Save transcript '
                     'for this chat on the member card. Then retry the discussion update in a new turn.')
            if len(choices) > 1:
                fail('CAPTURE_UNAVAILABLE', 'Several chats have capture enabled for this role. '
                     'Supply the current conversation_id to attach this turn.')
            conversation = choices[0]['conversation_id']
        if conversation and (not prior or conversation != prior.get('conversation_id')):
            session = self.store.get('capture_sessions', _id(conversation, 'Conversation'))
            if not session or session['owner'] != actor or session['task_id'] != payload['task_id']:
                unavailable()
        if 'notify' in record and type(record['notify']) is not bool:
            fail('COLLABORATION_INVALID', 'notify must be a boolean.')
        title = bounded_text(record.get('title', prior['title'] if prior else None), 'title', 96)
        return {'topic_id': tid, 'revision': expected + 1, 'parent_revision': expected or None,
                'task_id': prior['task_id'] if prior else payload['task_id'], 'reply_task_id': payload['task_id'],
                'owner': prior['owner'] if prior else actor, 'author': actor, 'title': title, 'audience': audience,
                'participants': sorted(set((prior['participants'] if prior else []) + [actor])),
                'action': action, 'summary': bounded_text(record.get('summary'), 'memo', 1200), 'sources': sources,
                'state': {'resolve':'resolved','archive':'archived','reopen':'open'}.get(action, 'open'),
                'decision': decision or (prior.get('decision') if prior and action == 'archive' else None),
                'conversation_id': conversation}

    def apply_discussion(self, payload, guards):
        item = self.prepare_topic(payload, guards['expected'])
        capture = guards.get('capture')
        if payload['record'].get('include_current_turn'):
            cid = item['conversation_id']
            session = self.store.get('capture_sessions', cid)
            if (not capture or capture['conversation_id'] != cid or capture['generation'] != session['generation']
                    or (session['provider'] != 'codex' and capture['start'] != session['cursor'])):
                fail('CAPTURE_CHANGED', 'The selected turn changed. Prepare a new discussion update.')
        item['updated_at'] = now()
        key = item['topic_id']
        self.store.put('discussion_versions', f"{key}:{item['revision']}", item)
        self.store.put('discussion_topics', key, item)
        if capture:
            self.store.put('capture_topic_requests', f"{cid}:{key}:{item['revision']}",
                           {**capture, 'topic': key, 'revision': item['revision']})
            if capture.get('turn_id'):
                meta = self.store.get('capture_turn_index', cid + ':' + capture['turn_id'])
                if meta:
                    self.store.put('discussion_turn_links', f"{key}:{item['revision']}",
                                   {'conversation_id': cid, 'turn_id': capture['turn_id'],
                                    'revision': meta['revision'], 'sha256': meta['sha256']})
        event = {'project_id': self.channel.project_id, 'topic_id': key, 'revision': item['revision'],
                 'actor': self.channel.actor, 'sha256': fingerprint(item)}
        self.store.event('discussion_shared', event)
        if payload['record'].get('notify'):
            self.store.event('discussion_attention', event)
        return {**event, 'state': item['state'], 'effects_executed': True}

    def turn_index(self, session):
        if not session or session.get('epoch') != self.channel._epoch():
            return []
        return recent_turns(self.store, session)

    def turn_read(self, conversation_id=None, turn_id=None, revision=None, limit=8, cursor=None, offset=0, owner=None):
        if not teamscope(self.channel):
            raise SharedTurnUnavailable()
        owner = _id(owner, 'Member') if owner is not None else None
        epoch = self.channel._epoch()
        if conversation_id is None:
            if turn_id is not None or revision is not None or offset:
                raise SharedTurnUnavailable()
            member = owner or self.channel.actor
            archived = set()
            scope = sharing_state(self.store, epoch, member, archived=archived)
            def sessions(after):
                with self.store._connect(readonly=True) as db:
                    for cid, raw in db.execute("""SELECT key,value FROM records WHERE collection='capture_sessions'
                        AND json_extract(value,'$.epoch')=? AND json_extract(value,'$.owner')=? AND key>? ORDER BY key""",
                                               (epoch, member, after)):
                        s = json.loads(raw)
                        entries = self.turn_index(s)
                        if not entries and (member != self.channel.actor or cid in archived):
                            continue
                        yield cid, {'conversation_id':cid, 'sharing':'on' if s['state']=='active' and cid not in archived else 'off',
                                    'latest':entries[0] if entries else None, 'retained_turns':len(entries)}
            return list_page(self.channel, sessions, ['sharing',member,epoch,scope['settings_revision']], cursor, limit,
                             owner=member, **scope, raw_turns_loaded=0, if_turn_missing=TURN_READ_GUIDANCE)
        cid = _id(conversation_id, 'Conversation')
        session = self.store.get('capture_sessions', cid)
        if not session or session['epoch'] != epoch or (owner and session['owner'] != owner):
            raise SharedTurnUnavailable()
        entries = self.turn_index(session)
        if turn_id:
            key = cid + ':' + _id(turn_id, 'Turn')
            meta = next((entry for entry in entries if entry['turn_id'] == turn_id), None)
            if not meta or revision not in (None,meta['revision']):
                raise SharedTurnUnavailable()
            rev = meta['revision']
            item = self.store.get('capture_turn_versions', f'{key}:{rev}')
            if not item:
                raise SharedTurnUnavailable()
            return detail_page(packed(item), offset, conversation_id=cid, turn_id=turn_id, revision=rev,
                               sha256=fingerprint(item), if_turn_missing=TURN_READ_GUIDANCE)
        if offset or revision is not None:
            raise SharedTurnUnavailable()
        def rows(after):
            for rank, entry in enumerate(entries, 1):
                key = str(rank).zfill(2)
                if key > after:
                    yield key, entry
        return list_page(self.channel, rows, ['recent-turns',cid,epoch,fingerprint(entries)], cursor, limit,
                         raw_turns_loaded=0, mode='recent_turns', retention_limit=SHARED_TURN_LIMIT,
                         sharing='on' if session['state']=='active' and not host_archived(self.store, session) else 'off',
                         if_turn_missing=TURN_READ_GUIDANCE)
