"""A separate working folder shares only complete, consented WorkBuddy exchanges."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.extend([str(ROOT), str(ROOT / 'examples' / 'https_reader')])
from taskcarry.api import invoke
from taskcarry.conversation_capture import Capture
from taskcarry.core import Core
from taskcarry.member_join import join_workspace
from taskcarry.worker_channel import Caller
from taskcarry.workbuddy_capture import CONFIG, PENDING, STATUS, finish_after_stop, handle
from taskcarry.workbuddy_setup import configure

try:
    from starlette.testclient import TestClient
    from taskcarry_https.team import TeamInvitation, create_team_app
except ImportError:
    TestClient = None


@unittest.skipUnless(TestClient, 'Install the optional HTTPS dependencies')
class WorkBuddyProjectTests(unittest.TestCase):
    def setUp(self):
        from fixture import execute, make_fixture
        parent = ROOT / 'validation' / 'local'
        parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.area, self.home = base / 'design desk', base / 'home'
        self.area.mkdir()
        self.offer, _, _ = make_fixture(base / 'governor', int(time.time()) + 1800)
        o = self.offer
        binding = Core(o.control).store.get('worker_bindings', 'studio')
        binding['revision'] = 2
        binding['assignments'][0]['write_actions'].append('progress')
        execute(o.control, 'worker_binding', {'record':binding, 'expected_revision':1})
        self.inv = TeamInvitation(o.control, o.project_id, o.project_name, 'studio', 2, 'guide editor',
                                  'prepare-guide','studio',None,o.sources,'notes','notes-handoff','Edit the guide.',
                                  True, o.sources[0].reference_id, join_expires_at=int(time.time()) + 3600)
        self.origin = 'https://studio.example.test'
        self.token = secrets.token_urlsafe(32)
        app = create_team_app(self.origin,self.inv,hashlib.sha256(self.token.encode()).digest(),
                              lambda scope, headers:headers.get('x-test-peer') == 'studio',enrollment_token=self.token)
        self.http = TestClient(app,base_url=self.origin,headers={'x-test-peer':'studio'}).__enter__()
        self.addCleanup(self.http.__exit__, None, None, None)
        def fetch(url, confirmation=None):
            return (self.http.post(url, headers={'TaskCarry-Confirm':confirmation}) if confirmation
                    else self.http.get(url)).json()
        args = dict(invitation=self.origin+'/join', fetch=fetch, home=self.home)
        plan = join_workspace(self.area, **args)
        self.assertEqual(plan['conversation_setup']['sharing_default'],'off')
        self.server = join_workspace(self.area, mode='execute',plan_id=plan['plan_id'],**args)['server']
        self.headers = {'authorization':'Bearer '+self.token}
        self.sid = 'session-poster'
        self.file = self.home / '.workbuddy' / 'projects' / 'poster-design' / (self.sid + '.jsonl')
        self.file.parent.mkdir(parents=True)
        self.file.touch()
        self.args = dict(server=self.server, conversation_id=self.sid, home=self.home, call=self.call)
        self.capture = Capture(o.control,self.home)
        self.end_checks = []

    def call(self, root, cfg, action, **fields):
        body = dict(action=action, session=hashlib.sha256(cfg['session_id'].encode()).hexdigest(), **fields)
        result = self.http.post('/member-capture',json=body,headers=self.headers)
        self.assertEqual(result.status_code,200,result.text)
        return result.json()

    def register(self, **extra):
        args = {**self.args, **extra}
        plan = configure(self.area,**args)
        self.assertFalse(plan['effects_executed'])
        return configure(self.area,mode='execute',plan_id=plan['plan_id'],**args)

    def callback(self, event, **values):
        data = dict(hook_event_name=event, session_id=self.sid, cwd=str(self.area),
                    transcript_path=str(self.file))
        handle(self.area, {**data, **values}, self.call, defer=lambda _root, job: self.end_checks.append(job))

    def row(self, **fields):
        with self.file.open('ab') as stream:
            stream.write(json.dumps(fields, ensure_ascii=False).encode()+b'\n')

    def conversation(self, question, answer):
        self.callback('UserPromptSubmit',prompt=question)
        self.row(type='message', role='user', sessionId=self.sid, cwd=str(self.area),
                 content=[{'type':'input_text','text':question}])
        self.row(type='message', role='assistant', status='completed',
                 content=[{'type':'output_text','text':'Intermediate note'}])
        self.row(type='function_call_result', output='private tool bytes')
        self.row(type='reasoning', rawContent='private reasoning')
        self.row(type='message', role='assistant', status='completed',
                 content=[{'type':'output_text','text':answer}])
        self.callback('Stop',last_assistant_message=answer)

    def peer_read(self, **args):
        return invoke(self.offer.control,'turn_read',args,caller=Caller('guest','reader',self.offer.project_id))

    def start_before_end(self, turn, question, answer):
        self.callback('UserPromptSubmit', prompt=question, generation_id=turn)
        self.row(type='message', role='user', content=[{'type':'input_text','text':'model-side context'}])
        self.row(type='reasoning', content='private reasoning')
        self.row(type='message', role='assistant', status='completed', requestId=turn,
                 content=[{'type':'output_text','text':answer}])
        self.callback('Stop', generation_id=turn)
        self.assertEqual(json.loads((self.area/STATUS).read_text())['status'], 'awaiting_end_marker')
        self.assertNotIn('sealed_input', json.loads((self.area/PENDING).read_text()))
        return self.end_checks[-1]

    @unittest.skipUnless(os.name == 'nt', 'Uses the protected question between callbacks.')
    def test_end_marker_written_after_stop_returns_publishes_once(self):
        cid = self.register()['conversation_id']
        self.capture.change(cid, 'enable', 0, 'studio')
        job = self.start_before_end('late', 'Which sample?', 'The green sample.')
        self.callback('Stop', generation_id='late')
        self.assertEqual(len(self.end_checks), 1)
        self.assertFalse(self.peer_read(owner='studio')['items'])
        self.row(type='completion', stopReason='end_turn', requestId='late')
        self.row(type='bookkeeping', timestamp=10)
        finish_after_stop(self.area, job, self.call)
        latest = self.peer_read(owner='studio')['items'][0]['latest']
        pair = self.peer_read(conversation_id=cid, turn_id=latest['turn_id'], revision=latest['revision'])
        self.assertEqual((json.loads(pair['text'])['user'], json.loads(pair['text'])['assistant']),
                         ('Which sample?', 'The green sample.'))
        self.assertNotIn('private', pair['text'])
        finish_after_stop(self.area, job, self.call)
        self.assertEqual(self.peer_read(owner='studio')['items'][0]['latest'], latest)
        self.assertFalse((self.area/PENDING).exists())

    @unittest.skipUnless(os.name == 'nt', 'Uses the protected question between callbacks.')
    def test_after_stop_respects_consent_and_leaves_a_replacement_turn_alone(self):
        cid = self.register()['conversation_id']
        self.capture.change(cid, 'enable', 0, 'studio')
        job = self.start_before_end('one', 'Question one?', 'Answer one.')
        self.capture.change(cid, 'close', 1, 'studio')
        self.capture.change(cid, 'enable', 2, 'studio')
        self.row(type='completion', stopReason='end_turn', requestId='one')
        finish_after_stop(self.area, job, self.call)
        self.assertFalse(self.peer_read(owner='studio')['items'])
        self.assertEqual(json.loads((self.area/STATUS).read_text())['status'], 'consent_changed')
        job = self.start_before_end('two', 'Question two?', 'Answer two.')
        self.callback('UserPromptSubmit', prompt='Next question?', generation_id='three')
        pending = (self.area/PENDING).read_bytes()
        finish_after_stop(self.area, job, self.call)
        self.assertEqual((self.area/PENDING).read_bytes(), pending)
        self.assertEqual(json.loads((self.area/STATUS).read_text())['status'], 'awaiting_final')
        self.assertFalse(self.peer_read(owner='studio')['items'])

    @unittest.skipUnless(os.name == 'nt', 'Uses the protected question between callbacks.')
    def test_after_stop_rejects_changed_answer_and_retires_an_expired_check(self):
        cid = self.register()['conversation_id']
        self.capture.change(cid, 'enable', 0, 'studio')
        job = self.start_before_end('one', 'First sample?', 'Original answer.')
        self.row(type='message', role='assistant', status='completed', requestId='one',
                 content=[{'type':'output_text','text':'Changed after Stop.'}])
        self.row(type='completion', stopReason='end_turn', requestId='one')
        finish_after_stop(self.area, job, self.call)
        self.assertFalse(self.peer_read(owner='studio')['items'])
        self.assertFalse((self.area/PENDING).exists())
        job = self.start_before_end('two', 'Second sample?', 'Another answer.')
        path = self.area/PENDING
        start = json.loads(path.read_text())
        start['end_check']['expires_at'] = time.time() - 1
        path.write_text(json.dumps(start))
        finish_after_stop(self.area, job, self.call)
        self.assertFalse(path.exists())
        self.assertEqual(json.loads((self.area/STATUS).read_text())['status'], 'complete_visible_pair_unavailable')
        self.assertFalse(self.peer_read(owner='studio')['items'])

    def test_board_switch_and_scoped_cross_device_readback(self):
        cid = self.register()['conversation_id']
        self.assertEqual([(x['provider'],x['state']) for x in self.capture.options()['sessions']],
                         [('workbuddy-remote','available')])
        self.conversation('Before opening','Do not share.')
        self.assertFalse(self.peer_read(owner='studio')['items'])
        self.capture.change(cid,'enable',0,'studio')
        self.conversation('Which sample fits?','The blue swatch.')
        summary = self.peer_read(owner='studio')['items'][0]
        m = summary['latest']
        detail = self.peer_read(conversation_id=cid,turn_id=m['turn_id'],revision=m['revision'])
        self.assertEqual(hashlib.sha256(detail['text'].encode()).hexdigest(),m['sha256'])
        pair = json.loads(detail['text'])
        self.assertEqual((pair['user'],pair['assistant']),('Which sample fits?','The blue swatch.'))
        self.assertNotIn('private',detail['text'])
        self.capture.change(cid,'close',1,'studio')
        self.conversation('After closing','Not shared.')
        self.assertEqual(self.peer_read(owner='studio')['items'][0]['latest'],m)
        self.assertFalse((self.area/PENDING).exists())
        self.assertFalse(list(self.area.rglob('*.sqlite3')))

    def test_stale_grant_retries_scope_and_retention(self):
        cid = self.register()['conversation_id']
        cfg = json.loads((self.area/CONFIG).read_text())
        self.capture.change(cid,'enable',0,'studio')
        key = secrets.token_hex(16)
        grant = self.call(self.area,cfg,'begin',request_id=key)
        payload = dict(request_id=key,ticket=grant['ticket'],generation=grant['generation'],user='A',assistant='B')
        first = self.call(self.area,cfg,'complete',**payload)
        self.assertTrue(first['accepted'])
        self.assertEqual(first,self.call(self.area,cfg,'complete',**payload))
        self.assertFalse(self.call(self.area,cfg,'complete',**{**payload,'assistant':'altered'})['accepted'])
        self.callback('UserPromptSubmit',prompt='Interrupted question')
        self.capture.change(cid,'close',1,'studio')
        self.capture.change(cid,'enable',2,'studio')
        self.callback('Stop')
        self.assertEqual(json.loads((self.area/STATUS).read_text())['status'],'consent_changed')
        self.assertFalse(self.call(self.area,cfg,'complete',**payload)['accepted'])
        for i in range(9):
            self.conversation(f'Material {i}?', f'Material {i}.')
        rows = self.peer_read(conversation_id=cid)['items']
        self.assertEqual(len(rows),8)
        self.assertNotIn('turn-'+key,[r['turn_id'] for r in rows])
        fake = {'action':'register','session':'0'*64,'owner':'guest'}
        self.assertEqual(self.http.post('/member-capture',json=fake,headers=self.headers).status_code,400)
        for headers in ({}, {**self.headers,'x-test-peer':'other'}):
            self.assertEqual(self.http.post('/member-capture',json=fake,headers=headers).status_code,403)

    def test_other_session_unfinished_turn_and_same_folder_settings(self):
        custom = {'hooks': {'Stop':[{'hooks':[{'type':'command','command':'existing'}]}]}, 'theme':'original'}
        settings = self.home/'.workbuddy'/'settings.json'
        settings.write_text(json.dumps(custom))
        first = self.register(settings_scope='user')
        self.assertEqual(self.register(settings_scope='user')['conversation_id'],first['conversation_id'])
        merged = json.loads(settings.read_text())
        self.assertEqual(merged['theme'],'original')
        self.assertEqual(merged['hooks']['Stop'][0],custom['hooks']['Stop'][0])
        self.assertEqual(len(merged['hooks']['Stop']),2)
        self.capture.change(first['conversation_id'],'enable',0,'studio')
        self.callback('UserPromptSubmit',prompt='Other',session_id='another-chat')
        self.assertFalse((self.area/PENDING).exists())
        self.callback('UserPromptSubmit',prompt='Correct')
        self.row(type='message',role='user',content=[{'type':'input_text','text':'Correct'}])
        self.row(type='message',role='assistant',status='completed',content=[{'type':'output_text','text':'Thinking aloud'}])
        self.row(type='function_call',name='read')
        self.callback('Stop')
        self.assertEqual(json.loads((self.area/STATUS).read_text())['status'],'complete_visible_pair_unavailable')
        self.assertFalse(self.peer_read(owner='studio')['items'])
        with self.assertRaisesRegex(ValueError,'different chat'):
            self.register(conversation_id='another-chat')

    def test_offline_registration_can_resume_and_completed_stop_can_confirm_text(self):
        def offline(*args):
            raise ConnectionError('offline')

        self.assertEqual(self.register(call=offline)['state'], 'registration_pending')
        self.assertFalse(self.capture.options()['sessions'])
        registered = self.register()
        self.assertEqual(registered['state'], 'registered')
        self.capture.change(registered['conversation_id'], 'enable', 0, 'studio')
        self.callback('UserPromptSubmit', prompt='Which edition?')
        self.row(type='message', role='user', content=[{'type':'input_text', 'text':'Which edition?'}])
        self.row(type='message', role='assistant', content=[{'type':'output_text', 'text':'Second.'}])
        self.callback('Stop', last_assistant_message='Second.')
        last = self.peer_read(owner='studio')['items'][0]['latest']
        self.assertIsNotNone(last['sha256'])

    @unittest.skipUnless(os.name == 'nt', 'Use Windows current-user protection for the live input.')
    def test_native_input_and_terminal_receipt_share_only_visible_text(self):
        cid = self.register()['conversation_id']
        self.capture.change(cid, 'enable', 0, 'studio')
        question = 'Which sample?\n青色的那份。'; answer = 'The green fabric sample.'
        self.callback('UserPromptSubmit', prompt=question, generation_id='native-turn')
        self.assertNotIn(question.splitlines()[0], (self.area/PENDING).read_text())
        self.row(type='message', role='user', content=[{'type':'input_text','text':'private transformed input'}])
        self.row(type='file-history-snapshot')
        self.row(type='reasoning', content='private reasoning')
        self.row(type='message', role='assistant', status='completed', message={'id':'synthetic'},
                 content=[{'type':'output_text','text':answer}])
        self.row(type='completion', stopReason='end_turn', requestId='synthetic-turn')
        self.row(type='bookkeeping', timestamp=100)
        self.callback('Stop', generation_id='native-turn')
        last = self.peer_read(owner='studio')['items'][0]['latest']
        detail = self.peer_read(conversation_id=cid, turn_id=last['turn_id'], revision=last['revision'])
        pair = json.loads(detail['text'])
        self.assertEqual((pair['user'],pair['assistant']), (question,answer))
        self.assertNotIn('private', detail['text'])
        self.assertFalse((self.area/PENDING).exists())

    def test_receipt_does_not_complete_a_different_input_or_unfinished_answer(self):
        from taskcarry.workbuddy_capture import digest, finished_pair
        question = 'sample'; answer = 'The tag is blue.'
        cfg = {'session_id':self.sid}
        start = {'identity':None, 'offset':0, 'prompt_hash':digest(question)}
        for body, status, receipt, second_user, expected in (
                ('prefix sample suffix', 'completed', 'end_turn', False, False),
                ('samples', 'completed', 'end_turn', False, False),
                (question, 'in_progress', 'end_turn', False, False),
                (question, 'completed', 'tool_use', False, False),
                (question, 'completed', 'end_turn', True, False),
                ('context\n'+question+'\nmore', 'completed', 'end_turn', False, True)):
            with self.subTest(body=body, status=status, receipt=receipt, second_user=second_user):
                self.file.write_bytes(b'')
                self.row(type='message', role='user', content=[{'type':'input_text', 'text':body}])
                if second_user:
                    self.row(type='message', role='user', content=[{'type':'input_text', 'text':question}])
                self.row(type='message', role='assistant', status=status, requestId='r1',
                         content=[{'type':'output_text','text':answer}])
                self.row(type='completion', stopReason=receipt, requestId='r1')
                self.assertEqual(finished_pair(self.file,self.area,cfg,start,None),
                                 (question,answer) if expected else None)
                self.row(type='completion', stopReason='end_turn', requestId='wrong')
                self.assertIsNone(finished_pair(self.file,self.area,cfg,start,None))

    @unittest.skipUnless(os.name == 'nt', 'Use Windows current-user protection for the live input.')
    def test_native_input_needs_same_run_and_is_erased_on_failure_or_consent_change(self):
        cid = self.register()['conversation_id']
        self.capture.change(cid, 'enable', 0, 'studio')
        self.callback('UserPromptSubmit', prompt='Which swatch?', generation_id='one')
        self.row(type='message', role='user', content=[{'type':'input_text','text':'different representation'}])
        self.row(type='message', role='assistant', status='completed', content=[{'type':'output_text','text':'Blue.'}])
        self.callback('Stop', generation_id='two')
        self.assertTrue((self.area/PENDING).is_file())
        self.assertFalse(self.peer_read(owner='studio')['items'])
        self.callback('Stop', generation_id='one')
        self.assertNotIn('sealed_input', json.loads((self.area/PENDING).read_text()))
        self.assertFalse(self.peer_read(owner='studio')['items'])
        self.callback('UserPromptSubmit', prompt='Another question', generation_id='three')
        self.capture.change(cid, 'close', 1, 'studio')
        self.callback('Stop', generation_id='three')
        self.assertFalse((self.area/PENDING).is_file())
        self.assertFalse(self.peer_read(owner='studio')['items'])
