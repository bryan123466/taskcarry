"""Conditional experience through real local Git transport, never a second ledger."""
import copy
import io
import json
import zipfile
from unittest.mock import patch

from taskcarry.api import invoke
from taskcarry.exchange_packets import build, inspect, sha
from taskcarry.remote_transfer import _git
from taskcarry.store import GovernanceError, Store
from taskcarry.worker_channel import fingerprint
from tests.test_collaboration_exchange import ExchangeFixture
from tests.test_experience_notes import ExperienceFixture


class ExperienceExchangeTests(ExchangeFixture, ExperienceFixture):
    def test_historical_experience_proof_does_not_export_unselected_current_body(self):
        latest = self.share('New unselected body must stay local', revision=2)
        plan = self.export_to_new_path()
        self.call('worker_exchange',{'mode':'execute','plan_id':plan['plan_id']})
        body,objects = inspect((self.repo/'review.tcpack').read_bytes())
        self.assertNotIn(latest['content_sha256'],objects)
        self.assertEqual({1},{s['revision'] for s in body['sources'] if s['reference_id']=='draft'})
        self.assertEqual(2,next(s['revision'] for s in body['experience']['source_heads'] if s['reference_id']=='draft'))
        from taskcarry.experience_exchange import CachedExperience
        cached = CachedExperience(body,objects).read(body,context=self.conditions())
        self.assertEqual('unknown',cached['items'][0]['applicability'])

    def test_unreadable_feedback_cannot_exhaust_export_quota(self):
        proof = self.share('Evidence later withdrawn',name='withdrawn-proof')
        for number in range(65):
            self.respond(self.feedback('hidden-%02d'%number,evidence_refs=[proof]))
        self.execute('source_share',{'reference_id':'withdrawn-proof','expected_revision':1,'revoke':True},self.author)
        self.respond(self.feedback('visible-result'))
        plan = self.export_to_new_path()
        self.call('worker_exchange',{'mode':'execute','plan_id':plan['plan_id']})
        body,_=inspect((self.repo/'review.tcpack').read_bytes())
        self.assertEqual(['visible-result'],[f['feedback_id'] for f in body['experience']['feedback']])

    def test_registered_export_is_not_ready_after_invitation_revocation(self):
        plan=self.export_to_new_path()
        self.call('worker_exchange',{'mode':'execute','plan_id':plan['plan_id']})
        self.assertTrue(self.call('worker_exchange',{'mode':'get','plan_id':plan['plan_id']})['ready_for_git_publication'])
        self.execute('worker_exchange',{'operation':'invite','invitation_id':'remote-author','expected_revision':1,'revoke':True})
        status=self.call('worker_exchange',{'mode':'get','plan_id':plan['plan_id']})
        self.assertTrue(status['view_registered'])
        self.assertFalse(status['ready_for_git_publication'])
        self.assertFalse(status['recipient_authorized_now'])

    def export_to_new_path(self, references=None):
        note = self.core.store.get('experience_notes', 'stable-id')
        return self.call('worker_exchange', {'mode':'plan','operation':'export', 'invitation_id':'remote-author',
            'references':references or [self.ref], 'output_path':'review.tcpack', 'experience_references':[
                {'experience_id':'stable-id','revision':note['revision'],'content_sha256':fingerprint(note)}]})

    def test_independent_old_condition_source_is_stale_before_export(self):
        old = self.share('route=revision', name='condition')
        current = self.share('route=alternative', name='condition', revision=2)
        plan = self.export_to_new_path([self.ref, old])
        self.call('worker_exchange', {'mode':'execute','plan_id':plan['plan_id']})
        body, objects = inspect((self.repo/'review.tcpack').read_bytes())
        self.assertNotIn(current['content_sha256'],objects)
        context = [{**c,'source':old} for c in self.conditions()]
        from taskcarry.experience_exchange import CachedExperience
        cached = CachedExperience(body,objects).read(body,context=context)
        self.assertEqual('unknown', cached['items'][0]['applicability'])
        self.assertEqual(self.query(context=context)['context_gaps'],cached['context_gaps'])

    def test_invitation_only_revision_cannot_relabel_an_old_view(self):
        body, objects = inspect((self.repo/'view.tcpack').read_bytes())
        binding = copy.deepcopy(self.core.store.get('worker_bindings','author'))
        self.execute('worker_exchange', {'operation':'invite','invitation_id':'remote-author','binding_id':'author',
            'expected_revision':1,'repository':str(self.repo),'remote':'origin',
            'input_ref':'refs/remotes/origin/work/editor','packet_path':'reply.tcpack'})
        self.assertEqual(binding,self.core.store.get('worker_bindings','author'))
        plan = self.endpoint.invoke(action='reply_plan',output_path='reply.tcpack',experience_feedback=[self.feedback()])
        self.endpoint.invoke(action='execute',plan_id=plan['plan_id'])
        reply, objects = inspect((self.peer/'reply.tcpack').read_bytes())
        reply['invitation_revision'] = 2
        self.publish_reply(data=build(reply,objects))
        with self.assertRaises(GovernanceError) as caught: self.receive()
        self.assertEqual('EXCHANGE_VIEW_UNKNOWN',caught.exception.code)
        self.assertIsNone(self.core.store.get('experience_feedback','result'))

    def test_unregistered_output_is_inspectable_and_stale_retry_requires_new_plan(self):
        plan = self.export_to_new_path()
        original = Store.put
        def fail_register(store,collection,key,value):
            if collection=='worker_exchange_views': raise OSError('Synthetic disk failure after output')
            return original(store,collection,key,value)
        with patch.object(Store,'put',fail_register), self.assertRaises(OSError):
            self.call('worker_exchange',{'mode':'execute','plan_id':plan['plan_id']})
        status = self.call('worker_exchange',{'mode':'get','plan_id':plan['plan_id']})
        self.assertEqual('file_only_unregistered',status['state'])
        self.assertFalse(status['ready_for_git_publication']); self.assertTrue(status['can_resume_same_plan'])
        self.respond()
        status = self.call('worker_exchange',{'mode':'get','plan_id':plan['plan_id']})
        self.assertFalse(status['can_resume_same_plan'])
        with self.assertRaises(GovernanceError): self.call('worker_exchange',{'mode':'execute','plan_id':plan['plan_id']})
        fresh = self.export_to_new_path()
        (self.repo/'review.tcpack').write_bytes(b'Later user edit')
        with self.assertRaises(GovernanceError) as caught:
            self.call('worker_exchange',{'mode':'execute','plan_id':fresh['plan_id']})
        self.assertEqual('EXCHANGE_OUTPUT_CHANGED',caught.exception.code)
        self.assertEqual(b'Later user edit',(self.repo/'review.tcpack').read_bytes())
        reviewed = self.export_to_new_path()
        self.call('worker_exchange',{'mode':'execute','plan_id':reviewed['plan_id']})
        self.assertTrue(self.call('worker_exchange',{'mode':'get','plan_id':reviewed['plan_id']})['ready_for_git_publication'])

    def test_decision_dependency_transports_only_minimal_status(self):
        self.call('facts', {'action':'record','fact_id':'decision','source_revision':'synthetic-v1',
            'task_id':'copy','kind':'decision','statement':'Private full decision text',
            'evidence':{'reference':'private-evidence','summary':'Private evidence body'}})
        self.save(self.record(revision=2,decision_refs=[{'source_id':self.pid,'fact_id':'decision','revision':1}]),1)
        plan = self.export_to_new_path()
        self.call('worker_exchange',{'mode':'execute','plan_id':plan['plan_id']})
        body,objects=inspect((self.repo/'review.tcpack').read_bytes())
        self.assertNotIn('Private',json.dumps(body['experience']['decisions']))
        self.assertEqual({'source_id','fact_id','revision','kind','standing','task_id'},set(body['experience']['decisions'][0]))

    def export(self):
        if not self.core.store.get('experience_notes', 'stable-id'):
            self.save()
        note = self.core.store.get('experience_notes', 'stable-id')
        self.view_result = self.execute('worker_exchange', {'operation': 'export', 'invitation_id': 'remote-author',
            'references': [self.ref], 'output_path': 'view.tcpack',
            'experience_references': [{'experience_id': 'stable-id', 'revision': note['revision'], 'content_sha256': fingerprint(note)}]})
        self.view_commit = self.commit(self.repo, 'view.tcpack')
        _git(self.repo, 'push', 'origin', 'HEAD:refs/heads/main')

    def publish_reply(self, data=None, records=None):
        if data is None:
            plan = self.endpoint.invoke(action='reply_plan', output_path='reply.tcpack', experience_feedback=records or [self.feedback()])
            result = self.endpoint.invoke(action='execute', plan_id=plan['plan_id'])
            self.assertFalse(result['governor_received'])
        else:
            (self.peer / 'reply.tcpack').write_bytes(data)
        self.reply_commit = self.commit(self.peer, 'reply.tcpack')
        _git(self.peer, 'push', 'origin', 'HEAD:refs/heads/work/editor')
        _git(self.repo, 'fetch', 'origin')

    def offline(self, **args):
        from taskcarry.exchange_contracts import offline_invoke
        return offline_invoke(self.endpoint_root, 'experience_query', args)

    def test_read_only_cached_query_and_real_result_roundtrip(self):
        before = self.core.store.events()
        page = self.offline(context=self.conditions())
        self.assertEqual('candidate', page['items'][0]['applicability'])
        self.assertTrue(page['last_known'])
        self.assertFalse(page['live_governor_checked'])
        self.assertEqual(before, self.core.store.events())
        self.assertFalse(list(self.endpoint_root.rglob('*.sqlite*')))
        self.publish_reply()
        self.assertIsNone(self.core.store.get('experience_feedback', 'result'))
        result = self.receive()
        self.assertEqual(1, result['experience_feedback'])
        self.assertEqual('review_required', self.query()['items'][0]['applicability'])
        events = self.core.store.events()
        self.assertTrue(self.receive()['reused'])
        self.assertEqual(events, self.core.store.events())

    def test_late_result_stays_on_v1_when_v2_is_current(self):
        self.publish_reply()
        self.save(self.record(revision=2, suggestion='Check the new conditions first.'), 1)
        self.receive()
        self.assertEqual('candidate', self.query()['items'][0]['applicability'])
        self.assertEqual(1, self.core.store.get('experience_feedback', 'result')['note_revision'])
        self.assertEqual('active', self.core.store.get('experience_notes', 'stable-id')['state'])
        self.assertEqual(1, self.offline(context=self.conditions())['items'][0]['revision'])

    def test_bad_second_result_rolls_back_first_result_and_import_receipt(self):
        bad = self.feedback('bad', evidence_refs=[{**self.ref, 'content_sha256': 'f' * 64}])
        self.publish_reply(records=[self.feedback(), bad])
        before = self.core.store.events()
        with self.assertRaises(GovernanceError):
            self.receive()
        self.assertIsNone(self.core.store.get('experience_feedback', 'result'))
        self.assertEqual(before, self.core.store.events())

    def test_changed_role_denies_a_prepared_remote_reply(self):
        self.publish_reply()
        self.bind('author', 'copy', self.a)
        with self.assertRaises(GovernanceError) as error:
            self.receive()
        self.assertEqual('EXCHANGE_SCOPE_CHANGED', error.exception.code)
        self.assertIsNone(self.core.store.get('experience_feedback', 'result'))

    def test_reply_cannot_invent_actor_or_experience_revision(self):
        for record, code in [(self.feedback(owner_binding_id='designer'), 'WORKER_ACTOR_MISMATCH'),
                             (self.feedback(note_revision=2), 'EXPERIENCE_VERSION_MISSING')]:
            with self.assertRaises(GovernanceError) as error:
                self.endpoint.invoke(action='reply_plan', output_path='reply.tcpack', experience_feedback=[record])
            self.assertEqual(code, error.exception.code)
        self.assertFalse((self.peer / 'reply.tcpack').exists())

    def test_experience_view_uses_v2_and_old_view_is_explicitly_unavailable(self):
        with zipfile.ZipFile(io.BytesIO((self.repo / 'view.tcpack').read_bytes())) as z:
            manifest = json.loads(z.read('manifest.json'))
        self.assertEqual('taskcarry.collaboration-packet.v2', manifest['schema'])
        body, objects = inspect((self.repo / 'view.tcpack').read_bytes())
        del body['experience']
        from taskcarry.experience_exchange import CachedExperience
        with self.assertRaises(GovernanceError) as error:
            CachedExperience(body, objects)
        self.assertEqual('EXPERIENCE_CAPABILITY_MISSING', error.exception.code)
        self.assertEqual(body, inspect(build(body, objects))[0])

    def test_changed_experience_invalidates_prepared_export(self):
        note = self.core.store.get('experience_notes', 'stable-id')
        plan = self.call('worker_exchange', {'mode': 'plan', 'operation': 'export', 'invitation_id': 'remote-author',
            'references': [self.ref], 'output_path': 'next.tcpack', 'experience_references': [
                {'experience_id': 'stable-id', 'revision': 1, 'content_sha256': fingerprint(note)}]})
        self.respond()
        with self.assertRaises(GovernanceError) as error:
            self.call('worker_exchange', {'mode': 'execute', 'plan_id': plan['plan_id']})
        self.assertEqual('EXCHANGE_VIEW_CHANGED', error.exception.code)
        self.assertFalse((self.repo / 'next.tcpack').exists())

    def test_missing_dependency_or_conflicting_revision_is_rejected(self):
        from taskcarry.experience_exchange import validate_view
        body, objects = inspect((self.repo / 'view.tcpack').read_bytes())
        broken = copy.deepcopy(body); broken['sources'] = []
        with self.assertRaises(GovernanceError):
            validate_view(broken, objects)
        broken = copy.deepcopy(body); broken['experience']['current_notes'][0]['suggestion'] = 'Forged current body'
        with self.assertRaises(GovernanceError):
            validate_view(broken, objects)

    def test_recovery_keeps_history_and_restores_an_inert_replica(self):
        from taskcarry.project_recovery import ProjectRecovery
        from taskcarry.core import Core
        self.respond(); self.save(self.record(revision=2), 1)
        recovery = ProjectRecovery(self.project)
        plan = recovery.recovery('backup_plan', destination=str(self.root / 'media'))
        backup = recovery.recovery('backup_execute', plan_id=plan['plan_id'])
        controller = ProjectRecovery(self.root / 'restore-controller')
        plan = controller.recovery('restore_plan', manifest=backup['manifest'], expected_sha256=backup['manifest_sha256'],
                                   destination=str(self.root / 'restored'))
        controller.recovery('restore_execute', plan_id=plan['plan_id'])
        root = self.root / 'restored' / 'control'
        restored = Core(root)
        self.assertEqual(1, restored.store.get('experience_feedback', 'result')['note_revision'])
        history = invoke(root, 'experience_query', {'section': 'history', 'experience_id': 'stable-id'})
        self.assertEqual([1, 2], [item['revision'] for item in history['items']])
        with self.assertRaises(GovernanceError) as error:
            invoke(root, 'experience_note', {'mode': 'plan', 'record': self.record('new'), 'expected_revision': 0})
        self.assertEqual('RECOVERY_STANDBY', error.exception.code)
