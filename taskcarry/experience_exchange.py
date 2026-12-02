"""Selected experience in pinned Git views, with no remote task database."""
import json
from types import SimpleNamespace

from .experience_notes import ExperienceNotes
from .experience_contracts import validate_record
from .experience_storage import feedback_scope
from .worker_contracts import validate_record as validate_worker_record
from .worker_channel import WorkerChannel, fingerprint, packed, wire_size
from .exchange_packets import require


def export_selected(member, references, sources, objects):
    require(isinstance(references, list) and len(references) <= 32, 'Select at most 32 exact experiences.')
    engine = ExperienceNotes(member)
    notes, current, feedback, decisions = {}, {}, {}, {}
    source_map = {(s['reference_id'], s['revision']): s for s in sources}

    def add_source(ref):
        source = member._source(ref)
        source_map[(source['reference_id'], source['revision'])] = source
        objects[source['content_sha256']] = member._bytes(source)

    def add_record(record):
        for ref in engine.references(record):
            add_source(ref)
        for ref in record.get('decision_refs', []):
            old, latest = engine.decision(ref, True), engine.decision(ref)
            for value in (old, latest):
                require(value is not None, 'A selected decision dependency is unavailable.', 'EXPERIENCE_DECISION_MISSING')
                decisions[(value['source_id'], value['fact_id'], value['revision'])] = {
                    k: value[k] for k in ('source_id', 'fact_id', 'revision', 'kind', 'standing', 'task_id')}

    for ref in references:
        require(set(ref) == {'experience_id', 'revision', 'content_sha256'}, 'Use an exact experience identity.')
        note = engine.note(ref['experience_id'], ref['revision'])
        require(fingerprint(note) == ref['content_sha256'], 'Selected experience content changed.', 'EXPERIENCE_REVISION_CONFLICT')
        notes[(note['experience_id'], note['revision'])] = note
        latest = engine.note(note['experience_id'])
        current[latest['experience_id']] = latest
        add_record(note); add_record(latest)
        where, params = feedback_scope(member)
        with member.store._connect(readonly=True) as db:
            rows = []
            for row in db.execute("SELECT value FROM records f WHERE collection='experience_feedback' AND json_extract(value,'$.experience_id')=? AND json_extract(value,'$.note_revision')=? AND " + where + ' ORDER BY key', [note['experience_id'], note['revision'], *params]):
                value = validate_record('feedback', json.loads(row[0]))
                if engine.feedback_readable(value):
                    rows.append(value)
                    require(len(rows) <= 64, 'Select a smaller feedback closure; this experience exceeds one packet.')
        for value in rows:
            feedback[(value['feedback_id'], value['revision'])] = value
            add_record(value)
            if value.get('application_ref'):
                applied = engine.application(value)
                feedback[(applied['feedback_id'], applied['revision'])] = applied
                add_record(applied)
    require(len(source_map) <= 256 and len(feedback) <= 128, 'Select a smaller experience closure.')
    sources[:] = sorted(source_map.values(), key=lambda s: (s['reference_id'], s['revision']))
    heads = []
    for key in sorted({s['reference_id'] for s in sources}):
        latest = member.store.get('worker_sources', key)
        member._source({k: latest[k] for k in ('reference_id', 'revision', 'content_sha256')})
        heads.append(latest)
    return {'version': 1, 'notes': list(notes.values()), 'current_notes': list(current.values()),
            'feedback': list(feedback.values()), 'decisions': list(decisions.values()), 'source_heads': heads,
            'coverage': 'Explicit selected revisions and their accessible dependencies; not all project experience.'}


def validate_view(view, objects):
    value = view.get('experience')
    require(isinstance(value, dict) and set(value) == {'version', 'notes', 'current_notes', 'feedback', 'decisions', 'source_heads', 'coverage'}
            and value['version'] == 1, 'Conditional experience packet is unsupported.', 'EXPERIENCE_CAPABILITY_MISSING')
    require(isinstance(value['notes'], list) and len(value['notes']) <= 32
            and isinstance(value['current_notes'], list) and len(value['current_notes']) <= 32
            and isinstance(value['feedback'], list) and len(value['feedback']) <= 128
            and isinstance(value['decisions'], list) and len(value['decisions']) <= 256, 'Experience view is too large.')
    refs = {(r['reference_id'], r['revision'], r['content_sha256']) for r in view['sources']}
    require(isinstance(value['source_heads'], list) and len(value['source_heads']) <= 256, 'Source policy proof must be bounded.')
    heads = {}
    for supplied in value['source_heads']:
        head = validate_worker_record('source', supplied)
        require(head['reference_id'] not in heads and head['project_id'] == view['project_id']
                and head['state'] == 'active', 'Invalid current source policy proof.')
        heads[head['reference_id']] = head
    require(set(heads) == {s['reference_id'] for s in view['sources']}, 'Current source policy coverage is incomplete.')
    for source in view['sources']:
        head = heads[source['reference_id']]
        require(head['revision'] >= source['revision'] and
                (head['revision'] != source['revision'] or head == source), 'Conflicting current source proof.')
    for kind, records in [('note', value['notes']), ('note', value['current_notes']), ('feedback', value['feedback'])]:
        seen = {}
        for supplied in records:
            record = validate_record(kind, supplied)
            key = (ExperienceNotes.identity(kind, record), record['revision'])
            require(key not in seen, 'Duplicate experience identities in a view.')
            seen[key] = record
            require(record['project_id'] == view['project_id'], 'Experience project mismatch.')
            require(all((r['reference_id'], r['revision'], r['content_sha256']) in refs for r in ExperienceNotes.references(record)), 'Experience evidence closure is incomplete.')
    current = {n['experience_id']: n for n in value['current_notes']}
    require(len(current) == len(value['current_notes']), 'A view has only one current revision per experience.')
    for note in value['notes']:
        latest = current.get(note['experience_id'])
        require(latest is not None and latest['revision'] >= note['revision'], 'Current experience policy is missing.')
        require(all(latest[k] == note[k] for k in ('project_id','owner_binding_id','task_id','workspace_id')), 'Experience identity changed.')
        require(latest['revision'] != note['revision'] or latest == note, 'One revision has conflicting contents.')
    pairs = {(n['experience_id'], n['revision']) for n in value['notes']}
    require(all((f['experience_id'], f['note_revision']) in pairs for f in value['feedback']), 'Feedback targets an unselected revision.')
    decisions = {}
    for d in value['decisions']:
        require(isinstance(d, dict) and set(d) == {'source_id','fact_id','revision','kind','standing','task_id'}
                and d.get('source_id') == view['project_id'] and isinstance(d.get('fact_id'), str)
                and type(d.get('revision')) is int and d['revision'] > 0 and d.get('kind') == 'decision'
                and d.get('standing') in {'current','superseded','historical','disputed'}, 'Invalid decision dependency.')
        key = (d['source_id'], d['fact_id'], d['revision'])
        require(key not in decisions, 'Duplicate decision dependency.')
        decisions[key] = d
    require(all((r['source_id'], r['fact_id'], r['revision']) in decisions
                for n in value['notes'] + value['current_notes'] for r in n.get('decision_refs', [])), 'Missing exact decision dependency.')
    # Ordinary source validation verifies every selected byte/hash at endpoint join.
    return value


def validate_reply(view, records):
    require('experience' in view, 'Refresh to an experience-enabled view before reporting results.', 'EXPERIENCE_CAPABILITY_MISSING')
    require(isinstance(records, list) and len(records) <= 32, 'A reply contains at most 32 selected experience results.')
    selected = {(n['experience_id'], n['revision']) for n in view['experience']['notes']}
    seen = set()
    for supplied in records:
        record = validate_record('feedback', supplied)
        require(record['feedback_id'] not in seen, 'Select one revision per feedback identity.')
        seen.add(record['feedback_id'])
        require(record['project_id'] == view['project_id'] and record['owner_binding_id'] == view['binding_id'],
                'A reply cannot author another member result.', 'WORKER_ACTOR_MISMATCH')
        require((record['experience_id'], record['note_revision']) in selected, 'Feedback needs the exact selected experience revision.', 'EXPERIENCE_VERSION_MISSING')
        require(any(a['task_id'] == record['task_id'] and a['workspace_id'] == record['workspace_id'] and
                    'experience_feedback' in a['write_actions'] for a in view['binding']['assignments']),
                'The cached member does not have result-reporting scope.', 'WORKER_SCOPE_DENIED')


class CachedExperience(ExperienceNotes):
    """The same assessment implementation backed by immutable view records only."""
    def __init__(self, view, objects):
        selected = validate_view(view, objects)
        self.selected = selected
        rows = {}
        for note in selected['notes'] + selected['current_notes']:
            rows[('experience_note_versions', self.version_key(note['experience_id'], note['revision']))] = note
        for note in selected['current_notes']:
            rows[('experience_notes', note['experience_id'])] = note
        for feedback in selected['feedback']:
            key = feedback['feedback_id']
            rows[('experience_feedback_versions', self.version_key(key, feedback['revision']))] = feedback
            if rows.get(('experience_feedback', key), {}).get('revision', 0) < feedback['revision']:
                rows[('experience_feedback', key)] = feedback
        for decision in selected['decisions']:
            key = fingerprint(decision['source_id']) + ':' + decision['fact_id']
            rows[('governance_fact_history', self.version_key(key, decision['revision']))] = decision
            if rows.get(('governance_facts', key), {}).get('revision', 0) < decision['revision']:
                rows[('governance_facts', key)] = decision
        for source in view['sources']:
            key = source['reference_id']
            rows[('worker_versions', 'source:' + key + ':' + str(source['revision']))] = source
        for source in selected['source_heads']:
            rows[('worker_sources', source['reference_id'])] = source

        store = SimpleNamespace(get=lambda collection, key, default=None: rows.get((collection, key), default))
        channel = SimpleNamespace(store=store, project_id=view['project_id'], actor=view['binding_id'], binding=view['binding'])
        channel._source = lambda ref: WorkerChannel._source(channel, ref)
        channel._bytes = lambda source: objects[source['content_sha256']]
        super().__init__(channel)

    def feedback_count(self, key, revision):
        latest = {f['feedback_id']: self.store.get('experience_feedback', f['feedback_id']) for f in self.selected['feedback']}
        return sum(1 for f in latest.values() if f['experience_id'] == key and f['note_revision'] == revision
                   and f['outcome'] in {'failed', 'corrected'} and self.feedback_readable(f))

    def read(self, view, section='notes', experience_id=None, revision=None, task_id=None, state='active', feedback_id=None,
             context=None, limit=5, cursor=None, previous_fingerprint=None):
        require(section in {'notes', 'get', 'history', 'feedback', 'feedback_get', 'feedback_history'}, 'Unsupported cached experience query.')
        key = fingerprint([view['view_id'], section, experience_id, feedback_id, revision, task_id, state, context])
        start = WorkerChannel._cursor(cursor, key, view['view_id']) if cursor else 0
        require(type(start) is int and start >= 0, 'Invalid cached experience cursor.')
        base = {'last_known': True, 'live_governor_checked': False, 'read_only': True, 'effects_executed': False,
                'observed_at': view['created_at'], 'coverage': self.selected['coverage'], 'fingerprint': key}
        if section == 'get':
            return {**base, **self.get('note', experience_id, revision)}
        if section == 'feedback_get':
            return {**base, **self.get('feedback', feedback_id, revision)}
        if section == 'feedback_history':
            self.get('feedback', feedback_id)
        if section in {'history', 'feedback'}:
            self.note(experience_id)
        values, gaps = self.context_values(context or [])
        if section == 'feedback_history':
            rows = [f for f in self.selected['feedback'] if f['feedback_id'] == feedback_id and self.feedback_readable(f)]
        elif section == 'feedback':
            latest = {f['feedback_id']: self.store.get('experience_feedback', f['feedback_id']) for f in self.selected['feedback']}
            rows = [f for f in latest.values() if f['experience_id'] == experience_id and
                    (revision is None or f['note_revision'] == revision) and self.feedback_readable(f)]
        else:
            rows = [n for n in self.selected['notes'] if self.visible(n) and
                    (n['experience_id'] == experience_id if section == 'history' else n['state'] == state and
                     (task_id is None or n['scope'] == 'project' or n['task_id'] == task_id))]
        items = []
        for record in rows[start:start + limit]:
            item = (self.get('feedback', record['feedback_id'], record['revision']) if section in {'feedback', 'feedback_history'} else self.assessed(record, values))
            candidate = {**base, 'items': items + [item], 'context_gaps': gaps}
            if len(packed(candidate)) > 5700 or wire_size(candidate) > 14500:
                break
            items.append(item)
        require(not rows[start:] or items, 'A cached record exceeds the response budget.')
        end = start + len(items)
        return {**base, 'items': items, 'returned': len(items), 'context_gaps': gaps, 'has_more': end < len(rows),
                'next_cursor': WorkerChannel._encode(key, view['view_id'], end) if end < len(rows) else None}
