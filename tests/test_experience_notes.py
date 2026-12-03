"""Observable conditional experience outcomes, scope and interruption recovery."""
import copy
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from tests.test_worker_channel import WorkerFixture
from taskcarry.worker_channel import Caller, fingerprint, wire_size
from taskcarry.store import Store, GovernanceError
from taskcarry.mcp import Server


class ExperienceFixture(WorkerFixture):
    def setUp(self):
        super().setUp()
        self.grant('author', 'copy', self.a)
        self.grant('designer', 'art', self.b)
        self.ref = self.share('Synthetic observation: audience=internal, route=revision.')

    def grant(self, name, task, path):
        self.bind(name, task, path, assignments=[{'task_id': task, 'workspace_id': name,
            'write_actions': ['progress', 'checkpoint', 'handback', 'read_receipt', 'experience_note', 'experience_feedback']}])

    def record(self, key='stable-id', **changes):
        return {**self.base(), 'experience_id': key, 'owner_binding_id': 'author', 'task_id': 'copy',
            'workspace_id': 'author', 'scope': 'task', 'state': 'active',
            'problem': 'How to revise an existing draft', 'suggestion': 'Keep its identity and advance revision.',
            'applies_when': [{'key': 'route', 'equals': 'revision'}],
            'exclusions': [{'key': 'audience', 'equals': 'external'}], 'reevaluate_when': [],
            'evidence_refs': [self.ref], 'change_reason': 'Observed synthetic review outcome', **changes}

    def save(self, record=None, expected=0, caller=None):
        return self.execute('experience_note', {'record': record or self.record(), 'expected_revision': expected},
                            self.author if caller is None else caller)

    def feedback(self, key='result', **changes):
        return {**self.base(), 'feedback_id': key, 'experience_id': 'stable-id', 'note_revision': 1,
            'owner_binding_id': 'author', 'task_id': 'copy', 'workspace_id': 'author', 'outcome': 'failed',
            'summary': 'A concurrent alternative needs a separate identity.', 'evidence_refs': [self.ref],
            'change_reason': 'Actual synthetic counterexample', **changes}

    def respond(self, record=None, expected=0, caller=None):
        return self.execute('experience_feedback', {'record': record or self.feedback(), 'expected_revision': expected},
                            self.author if caller is None else caller)

    def query(self, **changes):
        return self.call('experience_query', {'task_id': 'copy', 'context': self.conditions(), **changes}, self.author)

    def conditions(self):
        return [{'key': 'route', 'value': 'revision', 'source': self.ref},
                {'key': 'audience', 'value': 'internal', 'source': self.ref}]


class ExperienceTests(ExperienceFixture):
    def test_default_lists_withhold_prose_until_applicable_and_get_reads_exact_revision(self):
        note = self.record(reevaluate_when=[{'key':'mode','equals':'changed'}])
        self.save(note)
        for mode, expected in [(None, 'unknown'), ('changed', 'review_required'), ('steady', 'candidate')]:
            context = self.conditions() + ([{'key':'mode','value':mode,'source':self.ref}] if mode else [])
            for section in ('notes', 'history'):
                item = self.query(section=section, experience_id='stable-id', context=context)['items'][0]
                self.assertEqual(expected, item['applicability'])
                self.assertEqual('experience_query section=get', item['details_via'])
                if expected == 'candidate':
                    self.assertEqual(note['suggestion'], item['suggestion'])
                else:
                    for field in ('problem', 'suggestion'):
                        self.assertNotIn(field, item)
                        self.assertNotIn(note[field], json.dumps(item))
        self.assertEqual(note['suggestion'], self.query(section='get', experience_id='stable-id', revision=1)['record']['suggestion'])
        context = self.conditions()
        context[0]['value'] = 'other'
        denied = self.query(context=context)['items'][0]
        self.assertEqual('not_applicable', denied['applicability'])
        self.assertNotIn('suggestion', denied)
        self.assertNotIn('problem', denied)

    def test_write_requires_one_discriminating_condition_in_the_declared_scope(self):
        project = {'key':'project_id', 'equals':self.pid}
        task = {'key':'task_id', 'equals':'copy'}
        explicit = {'key':'always', 'equals':'true'}
        for conditions in ([project], [task], [explicit], [project, task, explicit]):
            record = self.record(applies_when=conditions)
            self.denial('EXPERIENCE_CONTRACT_INVALID', 'experience_note',
                        {'mode':'plan','expected_revision':0,'record':record}, self.author)
        self.assertIsNone(self.core.store.get('experience_notes', 'stable-id'))
        self.save(self.record(applies_when=[project, {'key':'powered','equals':'true'}]))
        # A specific task genuinely narrows a project-wide rule.
        self.execute('experience_note', {'record': self.record(revision=2, scope='project', applies_when=[task]),
                                         'expected_revision':1})
        legacy = self.record('legacy', applies_when=[project])
        for collection, key in [('experience_notes','legacy'),('experience_note_versions','legacy:0000000001')]:
            self.core.store.put(collection, key, legacy)
        self.assertEqual(legacy['suggestion'], self.query(section='get', experience_id='legacy')['record']['suggestion'])
        self.assertTrue(self.save(legacy)['reused'])
        self.assertTrue(self.save({**legacy,'revision':2,'state':'retired'}, 1)['effects_executed'])

    def test_condition_gap_groups_explain_unknown_without_stopping_task(self):
        self.save(self.record(reevaluate_when=[{'key': 'mode', 'equals': 'parallel'}]))
        before = self.core.store.events()
        task = self.core._task('copy')
        item = self.query()['items'][0]
        self.assertEqual('unknown', item['applicability'])
        self.assertEqual(['mode'], item['missing_evidence'])
        self.assertEqual(['reevaluate_when'], item['missing_condition_groups'])
        self.assertFalse(item['review_needed'])
        empty = self.query(context=[])['items'][0]
        self.assertEqual(['applies_when', 'exclusions', 'reevaluate_when'], empty['missing_condition_groups'])
        complete = self.query(context=self.conditions() + [{'key': 'mode', 'value': 'single', 'source': self.ref}])['items'][0]
        self.assertEqual('candidate', complete['applicability'])
        self.assertEqual([], complete['missing_condition_groups'])
        triggered = self.query(context=self.conditions() + [{'key': 'mode', 'value': 'parallel', 'source': self.ref}])['items'][0]
        self.assertEqual('review_required', triggered['applicability'])
        self.assertEqual([], triggered['missing_condition_groups'])
        self.assertEqual(task, self.core._task('copy'))
        self.assertEqual(before, self.core.store.events())

    def test_irrelevant_conjunctive_gap_is_not_reported(self):
        self.save(self.record(exclusion_groups=[[{'key': 'host', 'equals': 'web'}, {'key': 'format', 'equals': 'pdf'}]]))
        unknown = self.query()['items'][0]
        self.assertEqual(['exclusion_groups'], unknown['missing_condition_groups'])
        item = self.query(context=self.conditions() + [{'key': 'host', 'value': 'desktop', 'source': self.ref}])['items'][0]
        self.assertEqual('candidate', item['applicability'])
        self.assertEqual([], item['missing_condition_groups'])
        self.assertEqual([], item['missing_evidence'])

    def test_unavailable_current_source_is_distinct_from_missing_recheck_value(self):
        self.save(self.record(reevaluate_when=[{'key': 'mode', 'equals': 'parallel'}]))
        current = self.share('Synthetic mode observation', name='mode-source')
        self.share('Synthetic observation updated', name='mode-source', revision=2)
        result = self.query(context=self.conditions() + [{'key': 'mode', 'value': 'single', 'source': current}])
        self.assertTrue(result['context_gaps'])
        self.assertEqual('mode', result['context_gaps'][0]['key'])
        self.assertEqual('unknown', result['items'][0]['applicability'])
        self.assertEqual(['reevaluate_when'], result['items'][0]['missing_condition_groups'])

    def test_feedback_pagination_uses_only_readable_results(self):
        self.execute('experience_note', {'record':self.record(owner_binding_id='local-governor', scope='project'), 'expected_revision':0})
        proof = self.share('Temporary shared proof', name='temporary-proof')
        for key in ('a-hidden','b-hidden','c-hidden'):
            self.respond(self.feedback(key, visibility='project', evidence_refs=[proof]))
        self.share('Now author-only', name='temporary-proof', revision=2, visibility='self')
        args = {'section':'feedback','experience_id':'stable-id','limit':1}
        empty = self.call('experience_query', args, self.designer)
        self.assertEqual((0,0,False,None), (empty['returned'],empty['loaded_records'],empty['has_more'],empty['next_cursor']))
        for key in ('d-visible','e-visible'):
            self.respond(self.feedback(key, visibility='project'))
        first = self.call('experience_query', args, self.designer)
        self.assertEqual(['d-visible'],[i['feedback_id'] for i in first['items']])
        self.assertEqual(2,first['loaded_records']); self.assertTrue(first['has_more'])
        last = self.call('experience_query', {**args,'cursor':first['next_cursor']}, self.designer)
        self.assertEqual(['e-visible'],[i['feedback_id'] for i in last['items']])
        self.assertEqual(1,last['loaded_records']); self.assertFalse(last['has_more'])

    def test_governor_cannot_rewrite_another_feedback_authorship(self):
        self.save(); self.respond()
        self.denial('EXPERIENCE_ACTOR_MISMATCH', 'experience_feedback',
                    {'mode':'plan','record':self.feedback(revision=2, outcome='helpful'), 'expected_revision':1})
        self.assertEqual('failed', self.core.store.get('experience_feedback', 'result')['outcome'])

    def test_old_task_feedback_does_not_become_public_when_note_is_promoted(self):
        self.save(); self.respond(self.feedback(visibility='project'))
        self.execute('experience_note', {'record':self.record(revision=2, scope='project'), 'expected_revision':1})
        self.denial('EXPERIENCE_SCOPE_DENIED', 'experience_query',
                    {'section':'feedback_get','feedback_id':'result'}, self.designer)
        page = self.call('experience_query', {'section':'feedback', 'experience_id':'stable-id'}, self.designer)
        self.assertEqual([], page['items'])
        self.assertFalse(page['has_more'])

    def test_retracted_evidence_hides_outcome_across_every_feedback_entrypoint(self):
        self.execute('experience_note', {'record':self.record(owner_binding_id='local-governor', scope='project'), 'expected_revision':0})
        result_ref = self.share('Counterexample evidence', name='result-proof')
        self.respond(self.feedback(visibility='project', evidence_refs=[result_ref]))
        self.assertEqual(1, self.call('experience_query', {'context':self.conditions()}, self.designer)['items'][0]['feedback_warning'])
        self.share('Now private', name='result-proof', revision=2, visibility='self')
        page = self.call('experience_query', {'section':'feedback','experience_id':'stable-id'}, self.designer)
        self.assertEqual([], page['items'])
        self.assertNotIn('failed', json.dumps(page))
        self.assertEqual(0, self.call('experience_query', {'context':self.conditions()}, self.designer)['items'][0]['feedback_warning'])
        self.assertEqual(0, self.call('worker_brief', {}, self.designer)['experience']['counterevidence_count'])
        self.denial('EXPERIENCE_FEEDBACK_UNAVAILABLE', 'experience_query',
                    {'section':'feedback_get','feedback_id':'result'}, self.designer)
        self.assertEqual(1, self.query()['items'][0]['feedback_warning'])

    def test_missing_condition_does_not_hide_known_reevaluation_trigger(self):
        self.save(self.record(reevaluate_when=[{'key':'mode','equals':'changed'}]))
        page = self.query(context=[{'key':'mode','value':'changed','source':self.ref}])
        item = page['items'][0]
        self.assertEqual('unknown', item['applicability'])
        self.assertIn('reevaluation_condition', item['reason_codes'])
        self.assertTrue(item['review_needed'])
        self.assertIn('route', item['missing_evidence'])

    def test_actual_two_process_revision_race_has_one_effect(self):
        self.save()
        plans = [self.call('experience_note', {'mode':'plan', 'record':self.record(revision=2, suggestion=word),
                 'expected_revision':1}, caller) for word, caller in [('Author revision', self.author), ('Governor revision', None)]]
        start = self.root / 'start'
        script = '''import json,sys,time
from pathlib import Path
from taskcarry.api import invoke
from taskcarry.store import GovernanceError
from taskcarry.worker_channel import Caller
for _ in range(1000):
 if Path(sys.argv[4]).exists(): break
 time.sleep(.01)
try:
 result=invoke(sys.argv[1],'experience_note',{'mode':'execute','plan_id':sys.argv[2]},caller=Caller('author','worker',sys.argv[3]) if sys.argv[5]=='author' else None)
 print(json.dumps({'ok':True,'result':result}))
except GovernanceError as e: print(json.dumps({'ok':False,'code':e.code}))
'''
        children = [subprocess.Popen([sys.executable,'-B','-c',script,str(self.project),p['plan_id'],self.pid,str(start),actor],
                    cwd=Path(__file__).resolve().parents[1],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                    for p,actor in zip(plans,['author','governor'])]
        start.write_text('start', encoding='utf-8')
        completed = []
        try:
            for child in children:
                out, err = child.communicate(timeout=30)
                completed.append((child.returncode,out,err))
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate(); child.wait(timeout=10)
        results = []
        for code,out,err in completed:
            self.assertEqual(0,code,err.decode(errors='replace'))
            results.append(json.loads(out))
        self.assertEqual(1, sum(r['ok'] for r in results))
        self.assertIn(next(r['code'] for r in results if not r['ok']), {'BUSY','EXPERIENCE_REVISION_CONFLICT'})
        self.assertEqual(2, self.core.store.get('experience_notes','stable-id')['revision'])
        self.assertEqual(2,self.query(section='history',experience_id='stable-id')['returned'])

    def test_feedback_history_is_readable_but_current_privacy_controls_old_versions(self):
        self.save(); self.respond(self.feedback(visibility='project'))
        self.respond(self.feedback(revision=2, outcome='corrected', visibility='self'), 1)
        history = self.query(section='feedback_history', feedback_id='result')
        self.assertEqual([1, 2], [item['revision'] for item in history['items']])
        old = self.query(section='feedback_get', feedback_id='result', revision=1)['record']
        self.assertEqual('failed', old['outcome'])
        self.denial('EXPERIENCE_SCOPE_DENIED', 'experience_query',
                    {'section':'feedback_get','feedback_id':'result','revision':1}, self.designer)

    def test_missing_index_is_repaired_only_by_explicit_governor_plan(self):
        self.save()
        with self.core.store._connect() as db:
            db.execute('DROP INDEX experience_notes_scope')
        self.denial('EXPERIENCE_INDEX_INCOMPLETE', 'experience_query', {}, self.author)
        before = self.core.store.get('experience_notes', 'stable-id')
        self.execute('experience_note', {'install_index': True})
        self.assertEqual(before, self.core.store.get('experience_notes', 'stable-id'))
        self.assertEqual('candidate', self.query()['items'][0]['applicability'])

    def test_actual_process_exit_rolls_back_then_same_plan_resumes(self):
        plan = self.call('experience_note', {'mode':'plan', 'record':self.record(), 'expected_revision':0}, self.author)
        before = self.core.store.events()
        script = '''import os,sys
from taskcarry.api import invoke
from taskcarry.store import Store
from taskcarry.worker_channel import Caller
original=Store.put
def put(self,collection,key,value):
 result=original(self,collection,key,value)
 if collection=='experience_note_versions': os._exit(75)
 return result
Store.put=put
invoke(sys.argv[1],'experience_note',{'mode':'execute','plan_id':sys.argv[2]},caller=Caller('author','worker',sys.argv[3]))
'''
        child = subprocess.run([sys.executable, '-B', '-c', script, str(self.project), plan['plan_id'], self.pid],
                               cwd=Path(__file__).resolve().parents[1], capture_output=True)
        self.assertEqual(75, child.returncode, child.stderr.decode(errors='replace'))
        self.assertIsNone(self.core.store.get('experience_notes', 'stable-id'))
        self.assertEqual(before, self.core.store.events())
        first = self.call('experience_note', {'mode':'execute','plan_id':plan['plan_id']}, self.author)
        second = self.call('experience_note', {'mode':'execute','plan_id':plan['plan_id']}, self.author)
        self.assertTrue(first['effects_executed'])
        self.assertFalse(second['effects_executed'])
        self.assertEqual(1, self.query(section='history', experience_id='stable-id')['returned'])

    def test_compatible_generic_writer_preserves_history_and_invalidates_cursor(self):
        self.save(); self.save(self.record('second'))
        first = self.query(limit=1)
        from taskcarry import experience_storage as index
        before = index.version(self.core.store)
        # Old generic record writes do not know the new tables; DB triggers still
        # invalidate dependent reads without an automatic migration on read.
        source = self.core.store.get('worker_sources', self.ref['reference_id'])
        self.core.store.put('worker_sources', source['reference_id'], {**source, 'state':'revoked'})
        self.assertGreater(index.version(self.core.store), before)
        with self.assertRaises(GovernanceError):
            self.query(limit=1, cursor=first['next_cursor'])
        self.assertEqual(1, self.core.store.get('experience_note_versions', 'stable-id:0000000001')['revision'])

    def test_conjunctive_exclusions_limit_the_affected_conditions(self):
        self.save(self.record(exclusion_groups=[[{'key': 'host', 'equals': 'web'}, {'key': 'format', 'equals': 'pdf'}]]))
        for host, fmt, expected in [('web', 'pdf', 'not_applicable'), ('desktop', 'pdf', 'candidate'), ('web', 'html', 'candidate')]:
            context = self.conditions() + [{'key': 'host', 'value': host, 'source': self.ref}, {'key': 'format', 'value': fmt, 'source': self.ref}]
            self.assertEqual(expected, self.query(context=context)['items'][0]['applicability'])
        self.assertEqual('unknown', self.query(context=self.conditions() + [{'key': 'host', 'value': 'web', 'source': self.ref}])['items'][0]['applicability'])

    def test_application_actor_and_late_reviewer_are_distinct(self):
        self.save()
        self.execute('experience_note', {'record': self.record(revision=2, scope='project'), 'expected_revision': 1})
        applied = self.feedback('applied', note_revision=2, outcome='observation', visibility='project',
                                use={'status': 'applied', 'context': self.conditions()})
        self.respond(applied)
        self.execute('experience_note', {'record': self.record(revision=3, scope='project'), 'expected_revision': 2})
        reviewed = self.feedback('reviewed', note_revision=2, owner_binding_id='designer', task_id='art', workspace_id='designer',
                                 visibility='project', application_ref={'feedback_id': 'applied', 'revision': 1})
        self.respond(reviewed, caller=self.designer)
        stored = self.call('experience_feedback', {'mode': 'get', 'feedback_id': 'reviewed'}, self.designer)['record']
        self.assertEqual('designer', stored['owner_binding_id'])
        self.assertEqual('applied', stored['application_ref']['feedback_id'])
        self.assertEqual('author', self.core.store.get('experience_feedback', 'applied')['owner_binding_id'])
        self.assertEqual('candidate', self.query()['items'][0]['applicability'])
        self.assertEqual(2, stored['note_revision'])

    def test_private_feedback_does_not_leak_in_shared_pointer_or_query(self):
        self.execute('experience_note', {'record': self.record(owner_binding_id='local-governor', scope='project'), 'expected_revision': 0})
        private = self.share('A private task observation', name='private-result', visibility='self')
        self.respond(self.feedback(visibility='self', evidence_refs=[private]))
        self.assertEqual(1, self.query()['items'][0]['feedback_warning'])
        other = self.call('experience_query', {'context': self.conditions()}, self.designer)
        self.assertEqual(0, other['items'][0]['feedback_warning'])
        self.assertEqual([], self.call('experience_query', {'section': 'feedback', 'experience_id': 'stable-id'}, self.designer)['items'])
        self.assertEqual(0, self.call('worker_brief', {'section': 'overview'}, self.designer)['experience']['counterevidence_count'])
        self.denial('EXPERIENCE_SCOPE_DENIED', 'experience_feedback', {'mode': 'get', 'feedback_id': 'result'}, self.designer)

    def test_foreign_record_cannot_leak_through_directory_count(self):
        self.save()
        self.core.store.put('experience_notes', 'other-project', self.record('other-project', project_id='other-project', scope='project'))
        self.assertEqual(1, len(self.query()['items']))
        self.assertEqual(1, self.call('worker_brief', {'section': 'overview'}, self.author)['experience']['candidate_count'])

    def test_empty_reads_do_not_install_and_ordinary_task_continues(self):
        before = self.core.store.events()
        self.assertEqual([], self.query()['items'])
        self.assertFalse(self.query()['index_installed'])
        pointer = self.call('worker_brief', {'section': 'overview'}, self.author)['experience']
        self.assertEqual(0, pointer['candidate_count'])
        self.assertTrue(pointer['requires_condition_check'])
        self.assertEqual(before, self.core.store.events())

    def test_non_git_record_history_conditions_kind_and_pointer(self):
        result = self.save()
        self.assertTrue(result['effects_executed'])
        self.assertFalse((self.a / '.git').exists())
        note = self.query()['items'][0]
        self.assertEqual('candidate', note['applicability'])
        self.assertEqual('note', note['kind'])
        self.assertEqual(1, self.call('worker_brief', {'section': 'tasks', 'task_id': 'copy'}, self.author)['items'][0]['experience']['candidate_count'])
        updated = self.record(revision=2, kind='practice', suggestion='Use a new identity only for coexisting alternatives.')
        self.save(updated, 1)
        self.assertEqual([1, 2], [n['revision'] for n in self.query(section='history', experience_id='stable-id')['items']])
        old = self.query(section='get', experience_id='stable-id', revision=1)['record']
        self.assertEqual('Keep its identity and advance revision.', old['suggestion'])
        self.assertEqual('active', self.core._task('copy')['state'])

    def test_missing_mismatched_and_excluded_conditions(self):
        self.save()
        self.assertEqual('unknown', self.query(context=[])['items'][0]['applicability'])
        changed = self.conditions(); changed[1]['value'] = 'external'
        result = self.query(context=changed)['items'][0]
        self.assertEqual('not_applicable', result['applicability'])
        self.assertNotIn('suggestion', result)
        changed[1]['value'] = 'internal'; changed[0]['value'] = 'new-alternative'
        self.assertEqual('not_applicable', self.query(context=changed)['items'][0]['applicability'])

    def test_task_scope_and_project_promotion_are_explicit(self):
        self.save()
        self.assertEqual([], self.call('experience_query', {}, self.designer)['items'])
        self.denial('EXPERIENCE_SCOPE_DENIED', 'experience_query', {'section': 'get', 'experience_id': 'stable-id'}, self.designer)
        promoted = self.record(revision=2, scope='project')
        self.denial('WORKER_ACTION_DENIED', 'experience_note', {'mode': 'plan', 'record': promoted, 'expected_revision': 1}, self.author)
        self.execute('experience_note', {'record': promoted, 'expected_revision': 1})
        self.assertEqual(1, len(self.call('experience_query', {'task_id': 'art', 'context': self.conditions()}, self.designer)['items']))
        self.assertEqual('candidate', self.call('experience_query', {'context': self.conditions()}, self.designer)['items'][0]['applicability'])
        cross = self.record('foreign', project_id='foreign-project')
        self.denial('EXPERIENCE_PROJECT_CHANGED', 'experience_note', {'mode': 'plan', 'record': cross, 'expected_revision': 0}, self.author)

    def test_no_implicit_permissions_and_reader_cannot_write(self):
        self.bind('author', 'copy', self.a)
        self.denial('WORKER_SCOPE_DENIED', 'experience_note', {'mode': 'plan', 'record': self.record(), 'expected_revision': 0}, self.author)
        self.denial('WORKER_ACTION_DENIED', 'experience_note', {'mode': 'plan', 'record': self.record(), 'expected_revision': 0}, Caller('author', 'reader'))

    def test_binding_and_source_change_between_plan_execute(self):
        p = self.call('experience_note', {'mode': 'plan', 'record': self.record(), 'expected_revision': 0}, self.author)
        self.bind('author', 'copy', self.a)
        self.denial('WORKER_BINDING_CHANGED', 'experience_note', {'mode': 'execute', 'plan_id': p['plan_id']}, self.author)
        self.grant('author', 'copy', self.a)
        p = self.call('experience_note', {'mode': 'plan', 'record': self.record(), 'expected_revision': 0}, self.author)
        self.share('Changed observation', revision=2)
        self.denial('EXPERIENCE_SOURCE_CHANGED', 'experience_note', {'mode': 'execute', 'plan_id': p['plan_id']}, self.author)
        self.assertIsNone(self.core.store.get('experience_notes', 'stable-id'))

    def test_feedback_is_local_exact_revision_and_explicit_pause(self):
        self.save(); self.respond()
        item = self.query()['items'][0]
        self.assertEqual('review_required', item['applicability'])
        self.assertEqual('active', item['state'])
        self.assertEqual(1, item['feedback_warning'])
        self.save(self.record(revision=2, state='paused', change_reason='Author explicitly pauses only this rule'), 1)
        self.assertEqual([], self.query()['items'])
        self.assertEqual('active', self.core._task('copy')['state'])
        self.save(self.record(revision=3, change_reason='Corrected conditions'), 2)
        self.respond(self.feedback('late', note_revision=1))
        self.assertEqual('candidate', self.query()['items'][0]['applicability'])
        self.assertEqual(2, len(self.query(section='feedback', experience_id='stable-id', revision=1)['items']))
        self.assertEqual('active', self.core._task('art')['state'])

    def test_no_feedback_is_not_failure_and_not_applicable_is_not_counterevidence(self):
        self.save()
        self.assertEqual(0, self.query()['items'][0]['feedback_warning'])
        self.respond(self.feedback(outcome='not_applicable'))
        self.assertEqual('candidate', self.query()['items'][0]['applicability'])
        self.assertEqual([], self.core.store.list('issues'))

    def test_idempotence_conflict_and_concurrent_plans(self):
        record = self.record()
        a = self.call('experience_note', {'mode': 'plan', 'record': record, 'expected_revision': 0}, self.author)
        b = self.call('experience_note', {'mode': 'plan', 'record': {**record, 'suggestion': 'Competing result'}, 'expected_revision': 0}, self.author)
        self.call('experience_note', {'mode': 'execute', 'plan_id': a['plan_id']}, self.author)
        self.denial('EXPERIENCE_REVISION_CONFLICT', 'experience_note', {'mode': 'execute', 'plan_id': b['plan_id']}, self.author)
        before = self.core.store.events()
        self.assertTrue(self.call('experience_note', {'mode': 'execute', 'plan_id': a['plan_id']}, self.author)['reused'])
        self.assertTrue(self.save(record)['reused'])
        self.assertEqual(before, self.core.store.events())

    def test_interrupted_record_history_event_and_receipt_are_atomic(self):
        p = self.call('experience_note', {'mode': 'plan', 'record': self.record(), 'expected_revision': 0}, self.author)
        original = Store.put
        for collection in ('experience_note_versions', 'worker_plans'):
            def interrupt(store, group, key, value):
                if group == collection:
                    raise OSError('synthetic interrupted persistence')
                return original(store, group, key, value)
            with patch.object(Store, 'put', interrupt):
                with self.assertRaises(OSError):
                    self.call('experience_note', {'mode': 'execute', 'plan_id': p['plan_id']}, self.author)
            self.assertIsNone(self.core.store.get('experience_notes', 'stable-id'))
            self.assertEqual('planned', self.core.store.get('worker_plans', p['plan_id'])['state'])
        with patch.object(Store, 'event', side_effect=OSError('synthetic event failure')):
            with self.assertRaises(OSError):
                self.call('experience_note', {'mode': 'execute', 'plan_id': p['plan_id']}, self.author)
        self.assertIsNone(self.core.store.get('experience_notes', 'stable-id'))
        result = self.call('experience_note', {'mode': 'execute', 'plan_id': p['plan_id']}, self.author)
        self.assertTrue(result['effects_executed'])
        self.assertEqual(1, len(self.core.store.list('experience_note_versions')))

    def test_source_revocation_and_stale_observation_do_not_imply_applicability(self):
        self.save()
        self.share('New source version', revision=2)
        result = self.query()
        self.assertEqual('unknown', result['items'][0]['applicability'])
        self.assertTrue(result['context_gaps'])
        self.execute('source_share', {'reference_id': 'draft', 'expected_revision': 2, 'revoke': True}, self.author)
        result = self.query(section='get', experience_id='stable-id')
        self.assertIsNone(result['record'])
        self.assertTrue(result['content_withheld'])

    def test_bound_source_changes_only_affect_explicitly_bound_rule(self):
        self.save(self.record(bound_versions=[self.ref]))
        self.save(self.record('unbound'))
        newer = self.share('New revision same finite observations', revision=2)
        context = [{**x, 'source': newer} for x in self.conditions()]
        result = {x['experience_id']: x for x in self.query(context=context)['items']}
        self.assertEqual('review_required', result['stable-id']['applicability'])
        self.assertEqual('candidate', result['unbound']['applicability'])

    def test_decision_change_preserves_history_and_rejected_rationale(self):
        args = {'action': 'record', 'fact_id': 'review-mode', 'source_revision': 'synthetic-v1',
                'task_id': 'copy', 'kind': 'decision', 'statement': 'Use a preview label',
                'evidence': {'reference': 'synthetic-review-1', 'summary': 'Approved preview label'}}
        self.call('facts', args)
        record = self.record(decision_refs=[{'source_id': self.pid, 'fact_id': 'review-mode', 'revision': 1}],
                             rejected_alternatives=[{'option': 'No label', 'reason': 'Preview was not frozen', 'reconsider_when': 'User freezes final set'}])
        self.save(record)
        self.assertEqual('candidate', self.query()['items'][0]['applicability'])
        self.call('facts', {**args, 'statement': 'Remove label after final freeze', 'source_revision': 'synthetic-v2', 'expected_revision': 1})
        self.assertEqual('review_required', self.query()['items'][0]['applicability'])
        self.assertEqual('No label', self.query(section='get', experience_id='stable-id')['record']['rejected_alternatives'][0]['option'])

    def test_current_pointer_counts_and_pagination_invalidate_on_change(self):
        for n in range(9):
            self.save(self.record(f'n-{n}'))
        seen, cursor = [], None
        while True:
            page = self.query(limit=2, **({'cursor': cursor} if cursor else {}))
            self.assertLessEqual(wire_size(page), 16384)
            seen.extend(x['experience_id'] for x in page['items'])
            cursor = page['next_cursor']
            if not cursor:
                break
        self.assertEqual(9, len(set(seen)))
        first = self.query(limit=1)
        self.respond(self.feedback(experience_id='n-0'))
        self.denial('WORKER_CURSOR_STALE', 'experience_query', {'task_id': 'copy', 'context': self.conditions(), 'limit': 1, 'cursor': first['next_cursor']}, self.author)
        pointer = self.call('worker_brief', {'section': 'overview'}, self.author)['experience']
        self.assertEqual((9, 1), (pointer['candidate_count'], pointer['counterevidence_count']))

    def test_malformed_unknown_oversize_and_command_text(self):
        for changes in ({'scope': 'all'}, {'role': 'governor'}, {'applies_when': []}, {'suggestion': '中' * 1000}, {'contract_version': 2}):
            self.denial('EXPERIENCE_CONTRACT_INVALID', 'experience_note', {'mode': 'plan', 'record': self.record(**changes), 'expected_revision': 0}, self.author)
        self.save(self.record(suggestion='echo synthetic-untrusted; this is quoted text, never an action'))
        self.assertFalse((self.a / 'synthetic-untrusted').exists())
        self.denial('INVALID_ARGUMENT', 'experience_query', {'path': '../outside'})

    def test_missing_index_and_future_schema_fail_without_hidden_upgrade(self):
        self.core.store.put('experience_notes', 'stable-id', self.record())
        self.denial('EXPERIENCE_INDEX_REQUIRED', 'experience_query', {}, self.author)
        self.execute('experience_note', {'install_index': True})
        self.assertEqual(1, len(self.query()['items']))
        with self.core.store._connect() as db:
            db.execute('UPDATE experience_schema SET version=99')
        self.denial('EXPERIENCE_SCHEMA_UNSUPPORTED', 'experience_query', {}, self.author)
        self.denial('EXPERIENCE_SCHEMA_UNSUPPORTED', 'experience_note', {'mode': 'plan', 'record': self.record('other'), 'expected_revision': 0}, self.author)

    def test_sources_missing_bytes_and_project_scope_cannot_launder_private_source(self):
        private = self.share('Private synthetic observation', name='private', visibility='self')
        self.denial('EXPERIENCE_SOURCE_SCOPE', 'experience_note', {'mode': 'plan', 'record': self.record(owner_binding_id='local-governor', scope='project', evidence_refs=[private]), 'expected_revision': 0})
        self.save()
        (self.core.store.directory / 'objects' / self.ref['content_sha256']).unlink()
        result = self.query()['items'][0]
        self.assertEqual('unknown', result['applicability'])
        self.assertTrue(result['content_withheld'])

    def test_cli_mcp_same_engine_and_reader_query(self):
        self.save()
        args = {'section': 'get', 'experience_id': 'stable-id'}
        direct = self.call('experience_query', args, Caller('author', 'reader', self.pid))
        server = Server(self.project, caller=Caller('author', 'reader', self.pid))
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-11-25', 'clientInfo': {}, 'capabilities': {}}})
        response = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'taskcarry_experience_query', 'arguments': args}})
        self.assertEqual(direct, response['result']['structuredContent']['result'])
        cli = subprocess.run([sys.executable, '-B', '-m', 'taskcarry', '--project', str(self.project), '--binding', 'author', '--role', 'reader',
                              'experience_query', '--json', json.dumps(args)], capture_output=True, encoding='utf-8', check=True)
        self.assertEqual(direct, json.loads(cli.stdout)['result'])
