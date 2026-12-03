"""Conditional experience data on the existing role-bound transactional engine."""
from __future__ import annotations

import hashlib
import json

from .core import _id
from .store import GovernanceError
from .worker_channel import fingerprint, packed, wire_size
from .experience_contracts import validate_record, text_bounds, compare_conditions
from . import experience_storage as index


def fail(code, message):
    raise GovernanceError(code, message)


class ExperienceNotes:
    def __init__(self, channel):
        self.channel = channel
        self.store = channel.store
        self.source_cache = {}

    def invoke(self, action, **args):
        if action == 'experience_query':
            return self.query(**args)
        kind = 'note' if action == 'experience_note' else 'feedback'
        mode = args['mode']
        if mode == 'execute':
            return self.channel._execute(action, args.get('plan_id'))
        if mode == 'get':
            key = args.get('experience_id' if kind == 'note' else 'feedback_id')
            return self.get(kind, key)
        if args.get('install_index'):
            self.channel._governor()
            if set(args) != {'mode', 'install_index'}:
                fail('INVALID_ARGUMENT', 'Index installation has no record or replacement arguments.')
            return self.channel._plan(action, {'install_index': True}, {})
        value, prior, reused = self.prepare(kind, args.get('record'), args.get('expected_revision'))
        # Explicit authorized write planning installs the index; reads never do.
        index.install(self.store)
        guards = self.guards(value, prior)
        return self.channel._plan(action, {'record': value, 'reused': reused}, guards)

    def guards(self, value, prior):
        refs = self.references(value)
        return {'expected': prior['revision'] if prior else 0,
                'task': self.channel._task_hash(value['task_id']),
                'sources': {r['reference_id']: fingerprint(self.store.get('worker_sources', r['reference_id'])) for r in refs},
                'decisions': {d['fact_id']: fingerprint(self.decision(d)) for d in value.get('decision_refs', [])},
                'application': fingerprint(self.application(value)) if value.get('application_ref') else None}

    @staticmethod
    def references(value):
        return value['evidence_refs'] + value.get('bound_versions', []) + [c['source'] for c in value.get('use', {}).get('context', [])]

    def feedback_visible(self, record):
        if record['project_id'] != self.channel.project_id:
            return False
        binding = self.channel.binding
        return (binding['role'] == 'governor' or record['owner_binding_id'] == self.channel.actor or
                record.get('visibility', 'task') == 'project' and binding['read_project_shared'] or
                record.get('visibility', 'task') == 'task' and any(a['task_id'] == record['task_id'] for a in binding['assignments']))

    def application(self, value):
        ref = value['application_ref']
        previous = self.feedback_record(ref['feedback_id'], ref['revision'])
        if previous.get('use', {}).get('status') != 'applied' or any(previous[k] != value[k] for k in ('experience_id', 'note_revision')):
            fail('EXPERIENCE_APPLICATION_MISMATCH', 'Feedback must reference actual use of the same exact experience revision.')
        return previous

    def feedback_record(self, key, revision=None):
        """One policy for details, lists, counters, export and application links."""
        current = self.store.get('experience_feedback', _id(key, 'Feedback'))
        if not current:
            fail('EXPERIENCE_NOT_FOUND', 'No such feedback is available.')
        if not self.feedback_visible(current):
            fail('EXPERIENCE_SCOPE_DENIED', 'Current feedback scope does not allow this read.')
        record = current if revision is None or revision == current['revision'] else self.store.get(
            'experience_feedback_versions', self.version_key(key, revision))
        if not record:
            fail('EXPERIENCE_VERSION_MISSING', 'The exact feedback revision is unavailable.')
        record = validate_record('feedback', record)
        if not self.feedback_visible(record):
            fail('EXPERIENCE_SCOPE_DENIED', 'The historical feedback is outside current scope.')
        note = self.note(record['experience_id'], record['note_revision'])
        stack = getattr(self, '_feedback_stack', set())
        token = (key, record['revision'])
        if token in stack or len(stack) >= 32:
            fail('EXPERIENCE_APPLICATION_UNAVAILABLE', 'Application references must be bounded and acyclic.')
        self._feedback_stack = stack
        stack.add(token)
        try:
            if self.source_gaps(note) or self.source_gaps(record):
                # Do not expose the private outcome, its hash or source names.
                fail('EXPERIENCE_FEEDBACK_UNAVAILABLE', 'Feedback dependencies are outside the current readable scope.')
        finally:
            stack.remove(token)
        return record

    def feedback_readable(self, record):
        try:
            return self.feedback_record(record['feedback_id'], record['revision']) == record
        except GovernanceError:
            return False

    @staticmethod
    def collection(kind):
        return 'experience_notes' if kind == 'note' else 'experience_feedback'

    @staticmethod
    def identity(kind, value):
        return value['experience_id' if kind == 'note' else 'feedback_id']

    def visible(self, note):
        binding = self.channel.binding
        if note['project_id'] != self.channel.project_id:
            return False
        return (binding['role'] == 'governor' or note['owner_binding_id'] == self.channel.actor or
                (note['scope'] == 'project' and binding['read_project_shared']) or
                (note['scope'] == 'task' and any(a['task_id'] == note['task_id'] for a in binding['assignments'])))

    def note(self, key, revision=None):
        current = self.store.get('experience_notes', _id(key, 'Experience'))
        if not current:
            fail('EXPERIENCE_NOT_FOUND', 'No such experience is available.')
        current = validate_record('note', current)
        if not self.visible(current):
            fail('EXPERIENCE_SCOPE_DENIED', 'This experience is not visible to the current member.')
        if revision is None or revision == current['revision']:
            return current
        version = self.store.get('experience_note_versions', self.version_key(key, revision))
        if not version:
            fail('EXPERIENCE_VERSION_MISSING', 'No such exact experience revision is retained.')
        version = validate_record('note', version)
        if not self.visible(version):
            fail('EXPERIENCE_SCOPE_DENIED', 'The historical revision is outside current scope.')
        return version

    @staticmethod
    def version_key(key, revision):
        return key + ':' + str(revision).zfill(10)

    def decision(self, ref, historical=False):
        if ref['source_id'] != self.channel.project_id:
            fail('EXPERIENCE_DECISION_SCOPE', 'Decisions must belong to this project; do not infer external authority.')
        key = fingerprint(ref['source_id']) + ':' + ref['fact_id']
        if historical:
            value = self.store.get('governance_fact_history', key + ':' + str(ref['revision']).zfill(10))
        else:
            value = self.store.get('governance_facts', key)
        return value

    def source(self, ref, current=False):
        cache_key = (ref['reference_id'], ref['revision'], ref['content_sha256'], current)
        if cache_key not in self.source_cache:
            source = self.channel._source(ref)
            if current:
                latest = self.store.get('worker_sources', ref['reference_id'])
                if any(latest[k] != ref[k] for k in ref):
                    fail('EXPERIENCE_CONTEXT_STALE', 'A current observation source has a newer revision.')
            # Source bytes are checked once per request; never echo them here.
            self.channel._bytes(source)
            self.source_cache[cache_key] = source
        return self.source_cache[cache_key]

    def check_sources(self, value):
        for ref in self.references(value):
            self.source(ref)
            policy = self.store.get('worker_sources', ref['reference_id'])
            if (value.get('scope') == 'project' or value.get('visibility') == 'project') and policy['visibility'] != 'project':
                fail('EXPERIENCE_SOURCE_SCOPE', 'Project experience may reference only explicitly project-shared sources.')
        for ref in value.get('decision_refs', []):
            decision = self.decision(ref, historical=True)
            if not decision or decision['kind'] != 'decision':
                fail('EXPERIENCE_DECISION_MISSING', 'Reference a retained exact project decision revision.')
            if value.get('scope') == 'task' and decision['task_id'] != value['task_id']:
                fail('EXPERIENCE_DECISION_SCOPE', 'A task-only note cannot copy another task decision.')

    def prepare(self, kind, supplied, expected_revision):
        value = validate_record(kind, supplied)
        key = self.identity(kind, value)
        if value['project_id'] != self.channel.project_id:
            fail('EXPERIENCE_PROJECT_CHANGED', 'The experience belongs to another project.')
        if type(expected_revision) is not int or expected_revision < 0:
            fail('EXPERIENCE_REVISION_CONFLICT', 'Supply the observed current revision, or zero for a new identity.')
        prior = self.store.get(self.collection(kind), key)
        if prior:
            prior = validate_record(kind, prior)
            for name in ('project_id', 'owner_binding_id', 'task_id', 'workspace_id'):
                if prior[name] != value[name]:
                    fail('EXPERIENCE_IDENTITY_CONFLICT', 'A stable experience identity cannot change its owner or originating task.')
            if kind == 'feedback' and any(prior[k] != value[k] for k in ('experience_id', 'note_revision')):
                fail('EXPERIENCE_IDENTITY_CONFLICT', 'A feedback identity stays attached to its original note revision.')
        if kind == 'feedback' or self.channel.binding['role'] != 'governor' or prior is None:
            if value['owner_binding_id'] != self.channel.actor:
                fail('EXPERIENCE_ACTOR_MISMATCH', 'Members record their own experience and outcomes.')
        self.channel._assignment(value['task_id'], value['workspace_id'], 'experience_' + kind)
        if kind == 'note':
            if value['scope'] == 'project' or prior and prior['scope'] == 'project':
                self.channel._governor()
        else:
            self.note(value['experience_id'], value['note_revision'])
            if value.get('visibility') == 'project' and not self.channel.binding['share_project']:
                self.channel._governor()
            if value.get('application_ref'):
                application = self.application(value)
                if value.get('visibility') == 'project' and application.get('visibility') != 'project':
                    fail('EXPERIENCE_SOURCE_SCOPE', 'Private application records cannot be promoted by a feedback reference.')
        self.check_sources(value)
        if prior == value:
            return value, prior, True
        actual = prior['revision'] if prior else 0
        if expected_revision != actual or value['revision'] != actual + 1:
            fail('EXPERIENCE_REVISION_CONFLICT', 'Reread the latest experience before proposing its next revision.')
        if kind == 'note':
            # An unchanged legacy condition must still be pausable or retireable.
            disabling_legacy = (prior and value['state'] in ('paused', 'retired') and
                                value['applies_when'] == prior['applies_when'] and value['scope'] == prior['scope'])
            scope_values = {'project_id': value['project_id']}
            if value['scope'] == 'task':
                scope_values['task_id'] = value['task_id']
            def distinguishes(c):
                if scope_values.get(c['key']) == c['equals']:
                    return False
                return not (c['key'].casefold() in ('always', 'always_true', 'unconditional') and
                            c['equals'].strip().casefold() in ('true', 'yes', '1', 'always', '*'))
            if not disabling_legacy and not any(distinguishes(c) for c in value['applies_when']):
                fail('EXPERIENCE_CONTRACT_INVALID',
                     'Add an applicability condition beyond the identity already fixed by the note scope.')
        return value, prior, False

    def apply(self, kind, payload, guards):
        if payload.get('install_index'):
            self.channel._governor()
            index.install(self.store, repair=True)
            return {'index_installed': True, 'effects_executed': True}
        index.version(self.store)  # Refuse unsupported future state before writing.
        supplied = payload['record']
        if self.channel._task_hash(supplied['task_id']) != guards['task']:
            fail('EXPERIENCE_TASK_CHANGED', 'The task changed after this experience plan.')
        for key, digest in guards['sources'].items():
            if fingerprint(self.store.get('worker_sources', key)) != digest:
                fail('EXPERIENCE_SOURCE_CHANGED', 'Relevant source policy/version changed; prepare a new plan.')
        for ref in supplied.get('decision_refs', []):
            if fingerprint(self.decision(ref)) != guards['decisions'][ref['fact_id']]:
                fail('EXPERIENCE_DECISION_CHANGED', 'A referenced decision changed after planning.')
        if supplied.get('application_ref') and fingerprint(self.application(supplied)) != guards['application']:
            fail('EXPERIENCE_APPLICATION_MISMATCH', 'Application reference changed after planning.')
        value, prior, reused = self.prepare(kind, supplied, guards['expected'])
        key = self.identity(kind, value)
        if not reused:
            self.store.put(self.collection(kind), key, value)
            history = 'experience_note_versions' if kind == 'note' else 'experience_feedback_versions'
            self.store.put(history, self.version_key(key, value['revision']), value)
            self.store.event('experience_' + kind + '_recorded', {
                'id': key, 'revision': value['revision'], 'actor': self.channel.actor,
                'content_sha256': fingerprint(value)})
        return {'reference': {'experience_id' if kind == 'note' else 'feedback_id': key,
                'revision': value['revision'], 'content_sha256': fingerprint(value)},
                'reused': reused, 'effects_executed': not reused, 'task_state_changed': False,
                'experience_state_changed_by_feedback': False}

    def source_gaps(self, note):
        gaps = []
        for ref in self.references(note):
            try:
                self.source(ref)
            except GovernanceError as exc:
                gaps.append({'reference_id': ref['reference_id'], 'reason': exc.code})
        if note.get('application_ref'):
            try:
                self.application(note)
            except GovernanceError as exc:
                gaps.append({'reason': exc.code})
        return gaps

    def get(self, kind, key, revision=None):
        if kind == 'note':
            record = self.note(key, revision)
        else:
            record = self.feedback_record(key, revision)
        gaps = self.source_gaps(record)
        result = {'read_only': True, 'effects_executed': False, 'content_sha256': fingerprint(record)}
        if gaps:
            return {**result, 'record': None, 'missing_evidence': gaps, 'content_withheld': True}
        return {**result, 'record': record, 'missing_evidence': []}

    def context_values(self, context):
        values, gaps = {}, []
        try:
            text_bounds(context)
            keys = [c['key'] for c in context]
            if len(keys) != len(set(keys)):
                raise ValueError('Current condition keys must be unique')
        except ValueError as exc:
            fail('EXPERIENCE_CONTEXT_INVALID', str(exc))
        for item in context:
            try:
                self.source(item['source'], current=True)
                values[item['key']] = item['value']
            except GovernanceError as exc:
                gaps.append({'key': item['key'], 'reason': exc.code})
        return values, gaps

    def assessed(self, note, values):
        note = validate_record('note', note)
        key = note['experience_id']
        gaps = self.source_gaps(note)
        summary = {'experience_id': key, 'revision': note['revision'], 'content_sha256': fingerprint(note),
                   'kind': note['kind'], 'state': note['state'], 'scope': note['scope']}
        pointer = {'experience_id': key, 'revision': note['revision'], 'details_via': 'experience_query section=get'}
        if gaps:
            return {**pointer, 'applicability': 'unknown', 'reason_codes': ['source_unavailable'],
                    'missing_evidence': gaps, 'missing_condition_groups': [], 'content_withheld': True,
                    'review_needed': True}
        check = compare_conditions(note, values)
        count = self.feedback_count(key, note['revision'])
        review = bool(count) or 'reevaluation_condition' in check['reason_codes']
        latest = self.store.get('experience_notes', key)
        if latest and latest['revision'] != note['revision']:
            check['reason_codes'].append('newer_revision_exists'); review = True
        if latest and latest['state'] != 'active':
            check['reason_codes'].append('current_note_not_active'); review = True
        if count:
            check['reason_codes'].append('counterevidence_on_exact_revision')
        for ref in note.get('bound_versions', []):
            current = self.store.get('worker_sources', ref['reference_id'])
            if any(current[k] != ref[k] for k in ref):
                check['reason_codes'].append('bound_version_changed'); review = True
        for ref in note.get('decision_refs', []):
            decision = self.decision(ref)
            if not decision or decision['revision'] != ref['revision'] or decision['standing'] != 'current':
                check['reason_codes'].append('decision_changed'); review = True
        if note['state'] != 'active':
            check['reason_codes'].append('note_not_active'); review = True
        if review and check['applicability'] == 'candidate':
            check['applicability'] = 'review_required'
        assessment = {**pointer, **check, 'state': note['state'], 'review_needed': review, 'feedback_warning': count}
        if check['applicability'] != 'candidate':
            return assessment
        return {**summary, **assessment, 'problem': note['problem'][:160], 'suggestion': note['suggestion'][:240],
                'comparison_basis': 'caller-supplied values with exact sources; no independent semantic proof'}

    def feedback_count(self, key, revision):
        feedback_where, feedback_params = index.feedback_scope(self.channel)
        with self.store._connect(readonly=True) as db:
            rows = db.execute("SELECT f.value FROM records f INDEXED BY experience_feedback_note WHERE f.collection='experience_feedback' AND json_extract(f.value,'$.experience_id')=? AND json_extract(f.value,'$.note_revision')=? AND json_extract(f.value,'$.outcome') IN ('failed','corrected') AND " + feedback_where, [key, revision, *feedback_params])
            return sum(self.feedback_readable(json.loads(row[0])) for row in rows)

    def query(self, section='notes', experience_id=None, revision=None, task_id=None, state='active', feedback_id=None,
              context=None, limit=5, cursor=None, previous_fingerprint=None):
        context = context or []
        version = index.version(self.store)
        selection = fingerprint({'actor': self.channel.actor, 'section': section, 'id': experience_id,
            'feedback_id': feedback_id, 'revision': revision, 'task': task_id, 'state': state, 'context': context})
        stamp = fingerprint([self.channel.project_id, self.channel.binding['revision'], version, selection])
        after = self.channel._cursor(cursor, selection, stamp) if cursor else ''
        if not isinstance(after, str):
            fail('WORKER_CURSOR_INVALID', 'Experience queries use stable identity cursors.')
        base = {'read_only': True, 'effects_executed': False, 'fingerprint': stamp,
                'changed': previous_fingerprint != stamp, 'index_installed': version is not None,
                'query_kind': section, 'items': [], 'returned': 0, 'loaded_records': 0,
                'next_cursor': None, 'has_more': False, 'condition_check_required': True}
        if section == 'get':
            return {**base, **self.get('note', experience_id, revision)}
        if section == 'feedback_get':
            return {**base, **self.get('feedback', feedback_id, revision)}
        if section == 'feedback_history':
            self.get('feedback', feedback_id)
        if section in {'history', 'feedback'}:
            current = self.note(experience_id)
        if version is None:
            return base
        values, context_gaps = self.context_values(context)
        base['context_gaps'] = context_gaps
        where, params = index.selection(self.channel, task_id)
        if section == 'notes':
            sql = "SELECT n.key,n.value FROM records n INDEXED BY experience_notes_scope WHERE n.collection='experience_notes' AND json_extract(n.value,'$.state')=? AND " + where + ' AND n.key>? ORDER BY n.key LIMIT ?'
            params = [state, *params, after, limit + 1]
        elif section in {'history', 'feedback_history'}:
            collection = 'experience_note_versions' if section == 'history' else 'experience_feedback_versions'
            sql = "SELECT key,value FROM records WHERE collection='" + collection + "' AND key>=? AND key<? AND key>? ORDER BY key LIMIT ?"
            prefix = (experience_id if section == 'history' else feedback_id) + ':'
            params = [prefix, prefix + '~', after, limit + 1]
        else:
            sql = "SELECT f.key,f.value FROM records f WHERE f.collection='experience_feedback' AND json_extract(f.value,'$.experience_id')=?"
            params = [experience_id]
            if revision is not None:
                sql += " AND json_extract(f.value,'$.note_revision')=?"; params.append(revision)
            feedback_where, feedback_params = index.feedback_scope(self.channel)
            sql += ' AND ' + feedback_where + ' AND f.key>? ORDER BY f.key LIMIT ?'; params += [*feedback_params, after, limit + 1]
        with self.store._connect(readonly=True) as db:
            if section in {'feedback', 'feedback_history'}:
                # Pagination is over the readable collection. A revoked proof
                # must not reveal a hidden row through count or cursor shape.
                rows = []
                for key, data in db.execute(sql.removesuffix(' LIMIT ?'), params[:-1]):
                    if self.feedback_readable(validate_record('feedback', json.loads(data))):
                        rows.append((key, data))
                        if len(rows) > limit:
                            break
            else:
                rows = db.execute(sql, params).fetchall()
        items, last, scanned = [], after, 0
        for key, data in rows[:limit]:
            record = json.loads(data)
            if section in {'feedback', 'feedback_history'}:
                record = validate_record('feedback', record)
                gaps = self.source_gaps(record)
                item = {'feedback_id': record['feedback_id'], 'revision': record['revision'],
                        'note_revision': record['note_revision'], 'outcome': record['outcome'],
                        'summary': record['summary'][:240] if not gaps else None,
                        'missing_evidence': gaps, 'content_sha256': fingerprint(record)}
                if not gaps:
                    item['recorded_by'] = record['owner_binding_id']
                    item['use_status'] = record.get('use', {}).get('status', 'unknown')
                    item['application_ref'] = record.get('application_ref')
            elif not self.visible(record):
                # Historical scope may have been narrowed; don't leak old bodies.
                item = {'experience_id': experience_id, 'revision': record['revision'], 'content_withheld': True}
            else:
                item = self.assessed(record, values)
            candidate = {**base, 'items': items + [item]}
            if len(packed(candidate)) > 5800 or wire_size(candidate) > 14800:
                break
            items.append(item); last = key; scanned += 1
        if rows and not scanned:
            fail('WORKER_RESPONSE_TOO_LARGE', 'One experience summary exceeds the payload budget.')
        more = len(rows) > scanned
        return {**base, 'items': items, 'returned': len(items), 'loaded_records': len(rows),
                'loaded_records_scope': 'readable primary selection only; internal scans and exact dependency lookups are additional',
                'has_more': more, 'next_cursor': self.channel._encode(selection, stamp, last) if more else None}
