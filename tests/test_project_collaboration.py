"""Observable team collaboration using two independent synthetic roles."""
import json
import os
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from unittest.mock import patch
from uuid import uuid4

from taskcarry.agy_turns import transcript_path
from taskcarry.conversation_capture import Capture, install
from taskcarry.store import GovernanceError
from taskcarry.worker_channel import packed, wire_size
from taskcarry.feishu.project_watch import ProjectWatch
from tests.test_worker_channel import WorkerFixture


class ProjectCollaborationTests(WorkerFixture):
    def test_turn_read_explains_gaps_without_disclosing_a_private_chat(self):
        from taskcarry.mcp import Server
        from tests.test_interfaces import initialize, request

        server = Server(self.project, caller=self.designer)
        server.handle(initialize())
        catalog = server.handle(request('tools/list'))['result']['tools']
        description = next(t['description'] for t in catalog if t['name'] == 'taskcarry_turn_read')

        def read(**args):
            return server.handle(request('tools/call', {
                'name': 'taskcarry_turn_read', 'arguments': args,
            }))['result']

        listing = read(owner='author')['structuredContent']['result']
        self.assertEqual((listing['enabled_chats'], listing['returned']), (0, 0))
        guidance = listing['if_turn_missing']
        for phrase in ('report the gap', 'desktop automation', 'screenshots', 'private client files'):
            self.assertIn(phrase, guidance.lower())
        self.assertIn(guidance, description)

        cid = str(uuid4())
        capture = Capture(self.project, self.root)
        session = capture.new_session(cid, 'codex', 'author', 'copy', 'author')
        session.update(state='active', generation=1)
        original = {'turn_id': 'sample', 'user': 'Which cloth?', 'assistant': 'Blue.', 'omissions': False}
        with capture.store.transaction():
            capture.save_turn(session, None, original)
            capture.store.put('capture_sessions', cid, session)
        capture.change(cid, 'close', 1)
        index = read(conversation_id=cid)['structuredContent']['result']
        self.assertEqual((index['sharing'], index['if_turn_missing']), ('off', guidance))
        detail = read(conversation_id=cid, turn_id='sample', revision=1)['structuredContent']['result']
        self.assertEqual(json.loads(detail['text']), original)
        self.assertEqual(detail['if_turn_missing'], guidance)

        absent = read(conversation_id=cid, turn_id='later')
        self.assertTrue(absent['isError'])
        error = absent['structuredContent']['error']
        self.assertEqual(error['code'], 'COLLABORATION_UNAVAILABLE')
        self.assertEqual(error['details']['if_turn_missing'], guidance)
        self.assertEqual(json.loads(absent['content'][0]['text'])['error'], error)
        self.assertEqual(read(conversation_id=cid, turn_id='sample', revision=2)['structuredContent']['error'], error)
        self.bind('designer', 'art', self.b, read_project_shared=False)
        self.assertEqual(read(conversation_id=cid)['structuredContent']['error'], error)
        self.assertNotIn(cid, json.dumps(error))

    def test_host_archives_drop_registered_chats_while_current_closed_chat_is_selectable(self):
        from tests.test_local_board import request, running_board
        cap = Capture(self.project, self.root)
        live, old, archived_codex = [str(uuid4()) for _ in range(3)]
        dbfile = self.root / '.gemini/antigravity/conversation_summaries.db'
        dbfile.parent.mkdir(parents=True)
        with closing(sqlite3.connect(dbfile)) as db, db:
            db.execute('CREATE TABLE conversation_summaries (conversation_id, workspace_uris, parent_conversation_id, nesting_depth, archived)')
            for cid in (old, live):
                db.execute('INSERT INTO conversation_summaries VALUES (?,?,NULL,0,?)',
                           (cid, json.dumps([self.a.as_uri()]), int(cid == old)))
        home = self.root / '.codex'
        home.mkdir()
        with closing(sqlite3.connect(home/'state_5.sqlite')) as db, db:
            db.execute('CREATE TABLE threads (id,rollout_path,cwd,archived,thread_source,source,agent_path,attached_thread_parent_id)')
            db.execute("INSERT INTO threads VALUES (?,NULL,?,1,'user','vscode',NULL,NULL)", (archived_codex,str(self.a)))
        with cap.store.transaction():
            for cid in (live, old, archived_codex):
                provider = 'codex' if cid == archived_codex else 'antigravity'
                session = {**cap.new_session(cid, provider, 'author','copy','author'),
                           'generation':2, 'state':'closed' if cid == live else 'active'}
                if cid == old:
                    cap.save_turn(session, None, {'turn_id':'sample', 'user':'Shade?', 'assistant':'Blue.', 'omissions':False})
                cap.store.put('capture_sessions', cid, session)
        with patch.dict(os.environ, {'CODEX_HOME':str(home), 'CODEX_SQLITE_HOME':str(home)}), patch.object(Path, 'home', return_value=self.root):
            with running_board(self.project, settings_enabled=True) as server:
                self.assertEqual([live], [s['conversation_id'] for s in request(server,'/api/capture')[1]['sessions']])
                for actor in (self.author, self.designer):
                    listing = self.call('turn_read', {'owner':'author'}, actor)
                    self.assertEqual(listing['enabled_chats'], 0)
                    self.assertNotIn(archived_codex, [item['conversation_id'] for item in listing['items']])
                    history = next(item for item in listing['items'] if item['conversation_id'] == old)
                    self.assertEqual((history['sharing'], history['retained_turns']), ('off', 1))
                self.assertEqual(cap.store.get('capture_sessions', archived_codex)['state'], 'active')
                cap.resume_readers()
                cap.resume_readers()
                for cid in (old, archived_codex):
                    archived = cap.store.get('capture_sessions', cid)
                    self.assertEqual((archived['state'], archived['generation']), ('retired', 3))
                original = self.call('turn_read', {'conversation_id':old, 'turn_id':'sample','revision':1}, self.designer)
                self.assertEqual(json.loads(original['text'])['assistant'], 'Blue.')
                self.assertEqual(cap.store.get('capture_sessions', live)['state'], 'closed')
                for cid in (old, archived_codex):
                    code, _ = request(server,'/api/capture',body={'owner':'author','conversation_id':cid,
                                                                  'action':'enable','generation':2},origin=server.origin)
                    self.assertEqual(409, code)
        # A temporarily missing host index is not retirement evidence.
        dbfile.unlink()
        self.assertIn(live, [s['conversation_id'] for s in cap.options()['sessions']])

    def test_visible_member_labels_exact_ids_and_ambiguous_role_codes(self):
        self.bind('author', 'copy', self.a, display_name='Design · Publication')
        self.bind('designer', 'art', self.b, display_name='Design · Illustration')
        find = lambda name, **page: self.call('member_lookup', {'query': name, **page}, self.author)
        matches = find('design', limit=1)
        self.assertEqual((matches['state'], matches['total'], matches['raw_turns_loaded']), ('ambiguous', 2, 0))
        self.assertEqual(matches['items'][0]['binding_id'], 'author')
        self.assertEqual(find('DESIGN', cursor=matches['next_cursor'])['items'][0]['binding_id'], 'designer')
        self.assertEqual(find('Design · Illustration')['state'], 'matched')
        self.bind('author', 'copy', self.a, display_name='designer')
        self.assertEqual(find('designer')['items'][0]['binding_id'], 'designer')
        self.bind('designer', 'art', self.b, state='revoked')
        self.assertEqual(find('Design · Illustration')['state'], 'not_found')
        self.assertEqual(find('Missing')['items'], [])

    def test_member_lookup_uses_board_workline_and_respects_project_scope(self):
        from taskcarry.core import Core
        from taskcarry.worker_channel import Caller
        extra = self.root / 'layout'
        extra.mkdir()
        self.bind('gl08-layout', 'copy', extra)
        self.execute('overview_publish', {'expected_revision': 0, 'entries': [
            {'id':'layout', 'kind':'workline', 'owner':'GL08', 'title':'GL08 · Layout', 'summary':'Prepare layout.'}]})
        found = self.call('member_lookup', {'query':'ＧＬ０８'}, self.author)
        self.assertEqual(found['items'], [{'binding_id':'gl08-layout','display_name':'GL08 · Layout','role':'worker'}])
        other = self.root / 'other-project'
        Core.initialize(other, 'Another synthetic team')
        from taskcarry.api import invoke
        self.assertEqual(invoke(other, 'member_lookup', {'query':'GL08'})['state'], 'not_found')
        wrong_project = Caller('author', 'worker', Core(other).source()['source_id'])
        self.denial('WORKER_PROJECT_CHANGED','member_lookup',{'query':'GL08'},wrong_project)
        self.bind('designer', 'art', self.b, read_project_shared=False)
        self.denial('COLLABORATION_UNAVAILABLE','member_lookup',{'query':'GL08'},self.designer)

    def test_codex_worker_opt_in_exact_completed_turn_and_opt_out(self):
        self.check_codex_chat_switch()

    def test_governor_chat_is_off_until_selected_and_readable_by_a_team_worker(self):
        self.bind('author', 'copy', self.a, role='governor')
        self.check_codex_chat_switch()

    def check_codex_chat_switch(self):
        from tests.test_local_board import request, running_board
        home = self.root / '.codex'
        home.mkdir()
        cid, child, other = [str(uuid4()) for _ in range(3)]
        day = home / 'sessions/2026/01/05'
        day.mkdir(parents=True)
        with closing(sqlite3.connect(home / 'state_5.sqlite')) as db, db:
            db.execute('CREATE TABLE threads (id,rollout_path,cwd,archived,thread_source,source,agent_path,attached_thread_parent_id)')
            for ident, cwd, kind in [(cid,self.a,'user'), (child,self.a,'subagent'), (other,self.b,'user')]:
                src = day / ('rollout-2026-01-05-' + ident + '.jsonl')
                src.write_bytes(b'PRIVATE_PRIOR_MESSAGE\n')
                db.execute('INSERT INTO threads VALUES (?,?,?,?,?,?,?,?)',
                           (ident,str(src),str(cwd),0,kind,'vscode',None,None))
        from taskcarry import codex_capture
        from taskcarry.codex_host import CodexHost
        from unittest.mock import Mock
        host = Mock(spec=CodexHost)
        host.reported_version = '9.1.2'
        host._validate_page = CodexHost._validate_page
        prior, selected, later = [str(uuid4()) for _ in range(3)]
        history = [(prior, 'completed')]
        fetched = []
        def read(requests):
            results = []
            for method, params in requests:
                self.assertEqual(params['threadId'], cid)
                if method == 'thread/turns/list':
                    self.assertEqual(params['itemsView'], 'notLoaded')
                    data = [dict(id=t, status=status, items=[]) for t, status in history[:params['limit']]]
                else:
                    self.assertEqual(method, 'thread/items/list')
                    self.assertEqual(params['turnId'], selected)
                    self.assertTrue(all(params['deferOutput'].values()))
                    fetched.append(selected)
                    question = {'type':'userMessage','content':[{'type':'text','text':'Which weave?'}]}
                    answer = {'type':'agentMessage','phase':'final_answer','text':'Twill.'}
                    data = [{'turnId':selected,'item':question if params['sortDirection']=='asc' else answer}]
                results.append({'data':data,'nextCursor':None})
            return {'results':results}
        host._run.side_effect = read
        cap = Capture(self.project)
        with (patch.dict(os.environ, {'CODEX_HOME': str(home), 'CODEX_SQLITE_HOME': str(home)}),
              patch.object(codex_capture, 'reader', return_value=host),
              patch.object(Capture, 'start_reader') as start, running_board(self.project, settings_enabled=True) as server):
            def set_state(action, generation):
                return request(server, '/api/capture', body=dict(owner='author', conversation_id=cid,
                               action=action, generation=generation), origin=server.origin)
            items = request(server, '/api/capture')[1]['sessions']
            self.assertEqual([(i['provider'], i['conversation_id']) for i in items if i['owner']=='author'], [('codex',cid)])
            self.assertEqual(request(server, '/api/saved-turns')[0], 404)
            self.assertEqual(self.call('turn_read', {}, self.author)['enabled_chats'], 0)
            self.assertFalse(cap.sessions())
            self.assertFalse(host._run.called)
            self.assertEqual(set_state('enable',0)[1]['state'],'active')
            start.assert_called_once_with(cid,1)
            with cap.store.transaction():
                session = cap.store.get('capture_sessions', cid)
                cap.store.put('capture_sessions', cid, {**session, 'reader_mode':'codex_app_server'})
            self.assertIsNone(cap.codex_grant(cid,1))
            cap.resume_readers()
            migrated = cap.codex_grant(cid,1)
            self.assertEqual((migrated['state'], migrated['generation'], migrated['frontier']), ('active',1,prior))
            self.assertEqual(start.call_count,2)
            self.assertFalse((self.a / '.codex/hooks.json').exists())
            self.assertTrue(cap.sync_codex(cid,1))
            self.assertFalse(fetched)
            history.insert(0,(selected,'new-unknown-completion'))
            with self.assertRaises(GovernanceError) as refused:
                cap.sync_codex(cid,1)
            self.assertEqual(refused.exception.code, 'HOST_PROTOCOL_ERROR')
            self.assertEqual(cap.codex_grant(cid,1)['frontier'], prior)
            self.assertFalse(fetched)
            card = next(s for s in request(server, '/api/capture')[1]['sessions'] if s['conversation_id'] == cid)
            self.assertEqual((card['reader_issue'],card['reader_version']), ('host_contract','9.1.2'))
            history.pop(0)
            history.insert(0,(selected,'interrupted'))
            self.assertFalse(cap.sync_codex(cid,1))
            self.assertFalse(fetched)
            self.topic('weave',0,{'action':'open','title':'Weave','summary':'A visible reference.','include_current_turn':True})
            history[0] = (selected,'completed')
            self.assertTrue(cap.sync_codex(cid,1))
            self.assertIsNone(cap.codex_grant(cid,1)['reader_issue'])
            self.assertTrue(cap.sync_codex(cid,1))
            self.assertEqual(fetched,[selected,selected])
            result = self.call('turn_read',{'conversation_id':cid,'turn_id':selected},self.designer)
            self.assertEqual(json.loads(result['text']),dict(turn_id=selected,user='Which weave?',assistant='Twill.',omissions=False))
            self.assertEqual(cap.store.get('discussion_turn_links','weave:1')['turn_id'],selected)
            self.assertEqual(set_state('close',1)[1]['state'],'closed')
            history.insert(0,(later,'completed'))
            host._run.reset_mock()
            index = self.call('turn_read', {'owner':'author'}, self.designer)
            self.assertEqual((index['raw_turns_loaded'], index['returned'], index['enabled_chats']), (0, 1, 0))
            item, = index['items']
            self.assertEqual((item['sharing'], item['conversation_id'], item['latest']['turn_id']), ('off', cid, selected))
            self.assertNotIn('Twill.', json.dumps(index))
            detail = self.call('turn_read', {'conversation_id':cid, 'turn_id':selected, 'revision':1}, self.designer)
            self.assertEqual(json.loads(detail['text'])['assistant'], 'Twill.')
            self.assertEqual(request(server, f'/api/turn_read?conversation_id={cid}&turn_id={selected}')[0], 404)
            cap.sync_codex(cid,1)
            cap.sync_codex(cid,2)
            self.assertFalse(host._run.called)
            self.assertEqual(set_state('enable',2)[1]['state'],'active')
            self.assertTrue(cap.sync_codex(cid,3))
            self.assertEqual(fetched,[selected,selected])
            self.assertEqual(cap.sessions()[0]['saved_turns'],1)
            self.assertFalse((self.a / '.codex').exists())

    def test_rolling_original_replaces_legacy_history_atomically_and_keeps_other_chats(self):
        cap = Capture(self.project, self.root)
        cids = [str(uuid4()) for _ in range(2)]
        def turn(tid, value):
            return {'turn_id':tid, 'user':value, 'assistant':'Confirmed.', 'omissions':False}
        with cap.store.transaction():
            for cid in cids:
                session = cap.new_session(cid, 'antigravity','author','copy','author')
                session.update(state='active', generation=1, last_turn='b', saved_turns=2)
                cap.store.put('capture_sessions', cid, session)
                for tid in ('a', 'b'):
                    value = turn(tid, tid)
                    cap.store.put('capture_turn_versions',cid+':'+tid+':1',value)
                    cap.store.put('capture_turn_index',cid+':'+tid,{'turn_id':tid,'revision':1,'sha256':'legacy'})
        cid, other = cids
        self.denial('COLLABORATION_UNAVAILABLE','turn_read',{'conversation_id':cid,'turn_id':'a'},self.designer)
        def save(value):
            session = cap.store.get('capture_sessions',cid)
            cap.save_turn(session,None,turn('c',value))
            cap.store.put('capture_sessions',cid,session)
        with self.assertRaises(RuntimeError), cap.store.transaction():
            save('A new sample')
            raise RuntimeError('Synthetic interruption')
        self.assertIsNotNone(cap.store.get('capture_turn_versions',cid+':b:1'))
        self.assertIsNone(cap.store.get('capture_turn_versions',cid+':c:1'))
        with cap.store.transaction():
            save('A new sample')
            save('Corrected sample')
            save('Corrected sample')
        self.assertEqual(len(cap.store.list('capture_turn_versions')),4)
        self.assertIsNone(cap.store.get('capture_turn_versions',cid+':c:1'))
        self.assertIsNone(cap.store.get('capture_turn_versions',cid+':a:1'))
        self.assertIsNotNone(cap.store.get('capture_turn_versions',cid+':b:1'))
        self.assertIsNotNone(cap.store.get('capture_turn_versions',other+':a:1'))
        self.denial('COLLABORATION_UNAVAILABLE','turn_read',{'conversation_id':cid,'turn_id':'c','revision':1},self.designer)
        lookup = self.call('turn_read',{'owner':'author'},self.designer)
        self.assertEqual(lookup['enabled_chats'],2)
        self.assertNotIn('Corrected sample',str(lookup))
        answer = self.call('turn_read',{'conversation_id':cid,'turn_id':'c','revision':2},self.designer)
        self.assertEqual(json.loads(answer['text'])['user'],'Corrected sample')
        with cap.store.transaction():
            cap.store.put('capture_sessions',cid,{**cap.store.get('capture_sessions',cid),'epoch':'another-replica'})
        self.denial('COLLABORATION_UNAVAILABLE','turn_read',{'conversation_id':cid,'turn_id':'c'},self.designer)
        self.bind('designer','art',self.b,read_project_shared=False)
        self.denial('COLLABORATION_UNAVAILABLE','turn_read',{'owner':'author'},self.designer)

    def test_codex_registration_lookup_finds_native_binary_with_no_cli_on_desktop_path(self):
        from taskcarry import codex_capture
        from subprocess import CompletedProcess
        windows = self.root / 'system'
        shell = windows / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        shell.parent.mkdir(parents=True)
        shell.touch()
        package = self.root / 'installed'
        binary = package / 'app/resources/codex.exe'
        binary.parent.mkdir(parents=True)
        binary.touch()
        with patch.dict(os.environ,{'SystemRoot':str(windows)}), patch.object(codex_capture.subprocess,'run') as run:
            run.return_value = CompletedProcess([],0,str(package).encode(),b'')
            self.assertEqual(codex_capture.windows_app_reader(),str(binary))
            self.assertEqual(run.call_args.args[0][0],str(shell))
            self.assertIn('PackageFamilyName',run.call_args.args[0][-1])
            binary.unlink()
            self.assertIsNone(codex_capture.windows_app_reader())

    def test_codex_original_requires_a_visible_user_question_and_terminal_answer(self):
        from taskcarry.codex_capture import visible_pair
        from taskcarry.codex_host import CodexHost
        from unittest.mock import Mock
        cid, tid = str(uuid4()), str(uuid4())
        host = Mock(spec=CodexHost)
        host._validate_page = CodexHost._validate_page
        question = {'type': 'userMessage', 'content': [{'type': 'text', 'text': 'Which thread?'}]}
        final = {'type': 'agentMessage', 'phase': 'final_answer', 'text': 'Cotton.'}
        pairs = [
            ({'type': 'functionCallOutput', 'output': 'Forwarded request'}, final),
            (question, {**final, 'phase': 'commentary'}),
            (question, {**final, 'phase': None}),
            (question, {**final, 'delivery': 'async'}),
            (question, {**final, 'moderation': {'moderated': True}}),
            (question, {**final, 'moderation': {'display': {'type': 'replacement'}}}),
        ]
        for first, last in pairs:
            with self.subTest(first=first['type'], last=last):
                host._run.return_value = {'results': [{'data': [{'turnId': tid, 'item': value}]}
                                                       for value in (first, last)]}
                self.assertIsNone(visible_pair(host, cid, tid))
        for first, last in (({'type':'newInputFormat'}, final), (question, {'type':'agentMessage','text':'Hidden'}),
                            ({'type':'userMessage','content':{}}, final), (question, {**final,'text':[]})):
            with self.subTest(first=first, last=last):
                host._run.return_value = {'results': [{'data':[{'turnId':tid,'item':item}]} for item in (first,last)]}
                with self.assertRaises(GovernanceError) as refused:
                    visible_pair(host,cid,tid)
                self.assertEqual(refused.exception.code,'HOST_PROTOCOL_ERROR')

    def test_select_existing_chat_on_its_member_card_before_a_hook_fires(self):
        from tests.test_local_board import request, running_board
        cap = Capture(self.project, self.root)
        provider = 'antigravity'
        index = self.root / '.gemini' / provider / 'conversation_summaries.db'
        index.parent.mkdir(parents=True)
        ids = [str(uuid4()) for _ in range(5)]
        uri = self.a.as_uri()
        if self.a.drive:
            uri = uri.replace(self.a.drive, self.a.drive[0].lower() + '%3A')
        old = b'old content never shared\n'
        with closing(sqlite3.connect(index)) as db, db:
            db.execute('CREATE TABLE conversation_summaries (conversation_id, workspace_uris, parent_conversation_id, nesting_depth, preview)')
            for i, (roots, parent) in enumerate([([uri], ''), ([uri], ''), ([self.b.as_uri()], ''),
                                                 ([uri], ids[0]), ([uri, self.b.as_uri()], '')]):
                db.execute('INSERT INTO conversation_summaries VALUES (?,?,?,?,?)',
                           (ids[i], json.dumps(roots), parent, int(bool(parent)), 'PRIVATE_PREVIEW'))
                path = transcript_path(self.root, provider, ids[i])
                path.parent.mkdir(parents=True)
                path.write_bytes(old)
        before = cap.options()['sessions']
        self.assertCountEqual([s['conversation_id'] for s in before], ids[:3])
        self.assertTrue(all(s['setup_required'] for s in before))
        self.assertFalse((self.a / '.agents/hooks.json').exists())
        plan = install(self.project, 'author', 'copy', 'author')
        install(self.project, 'author', 'copy', 'author', plan['expected'])
        hook_file = self.a / '.agents/hooks.json'
        original_hooks = json.loads(hook_file.read_text(encoding='utf-8'))
        old_hooks = json.loads(hook_file.read_text(encoding='utf-8'))
        for commands in next(iter(old_hooks.values())).values():
            commands[0]['command'] = 'previous-python' + commands[0]['command'][commands[0]['command'].index(' -I '):]
        old_hooks['team-preflight'] = {'enabled': False}
        hook_file.write_text(json.dumps(old_hooks), encoding='utf-8')
        selected, other = ids[:2]
        change = dict(owner='author', conversation_id=selected, action='enable', generation=0)
        with patch.object(Path, 'home', return_value=self.root), running_board(self.project, settings_enabled=True) as server:
            def post(body):
                return request(server, '/api/capture', body=body, origin=server.origin)
            inventory = request(server, '/api/capture')[1]
            self.assertEqual(inventory['connected'], ['author'])
            self.assertCountEqual([s['conversation_id'] for s in inventory['sessions'] if s['owner']=='author'],
                                  [selected, other])
            self.assertNotIn('PRIVATE_PREVIEW', str(inventory))
            self.assertEqual(cap.sessions(), [])
            self.assertEqual(post({**change, 'owner':'designer'})[0], 409)
            self.assertEqual(post({**change, 'conversation_id':ids[2]})[0], 409)
            self.assertEqual(request(server, '/api/capture', body=change)[0], 403)
            self.assertEqual(post(change)[1]['state'], 'active')
            self.assertEqual(json.loads(hook_file.read_text(encoding='utf-8')),
                             {**original_hooks, 'team-preflight': {'enabled': False}})
            self.assertEqual(post(change)[0], 409)
            self.assertEqual(cap.store.get('capture_sessions', selected)['cursor'], len(old))
            self.assertIsNone(cap.store.get('capture_sessions', other))
            self.assertEqual(cap.store.list('capture_turn_versions'), [])
            # The next genuine completion uses the same identity discovered by the board.
            source = transcript_path(self.root, provider, selected)
            event = dict(conversationId=selected, workspacePaths=[uri], transcriptPath=source.as_uri(),
                         invocationNum=0, fullyIdle=True, terminationReason='NO_TOOL_CALL')
            cap.hook('PreInvocation', event, 'author', 'copy', 'author')
            rows = [dict(type='USER_INPUT', source='USER_EXPLICIT', status='DONE', step_index=12,
                         content='<USER_REQUEST>Which pattern?</USER_REQUEST>'),
                    dict(type='PLANNER_RESPONSE', source='MODEL', status='DONE', content='The stripe.')]
            with source.open('ab') as stream:
                for row in rows:
                    stream.write(packed(row) + b'\n')
            cap.hook('Stop', event, 'author', 'copy', 'author')
            self.assertEqual(cap.sessions()[0]['saved_turns'], 1)
            self.assertNotIn('old content', str(cap.store.list('capture_turn_versions')))
            self.assertEqual(post({**change, 'action':'pause', 'generation':1})[1]['state'], 'paused')
            self.assertEqual(post({**change, 'action':'close', 'generation':2})[1]['state'], 'closed')
            other_config = self.b / '.agents/hooks.json'
            other_config.parent.mkdir()
            other_config.write_text('{"existing-check": {}}', encoding='utf-8')
            self.assertEqual(post({**change, 'owner':'designer', 'conversation_id':ids[2]})[1]['state'], 'active')
            config = json.loads(other_config.read_text(encoding='utf-8'))
            self.assertEqual(config.pop('existing-check'), {})
            hooks, = config.values()
            self.assertIn('--event Stop', hooks['Stop'][0]['command'])

    def test_ordinary_agy_reply_without_hooks_is_shared_only_after_confirmed_completion(self):
        cap = Capture(self.project, self.root)
        cid = str(uuid4())
        path = transcript_path(self.root, 'antigravity', cid)
        path.parent.mkdir(parents=True)
        path.write_bytes(b'old, unshared history\n')
        index = self.root / '.gemini' / 'antigravity' / 'conversation_summaries.db'
        with closing(sqlite3.connect(index)) as db, db:
            db.execute('''CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY,
                workspace_uris, parent_conversation_id, nesting_depth, status, not_fully_idle,
                killed, last_user_input_time, last_user_input_step_index, step_count)''')
            db.execute('INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (cid, json.dumps([self.a.as_uri()]), '', 0, 'CASCADE_RUN_STATUS_RUNNING', 0, 0, None, 4, 8))
        with patch.object(cap, 'start_reader') as start:
            cap.change(cid, 'enable', 0, 'author')
            start.assert_called_once_with(cid, 1)
            start.reset_mock()
            cap.resume_readers()
            start.assert_called_once_with(cid, 1)

        def change_index(**fields):
            with closing(sqlite3.connect(index)) as db, db:
                cols = ', '.join(key + '=?' for key in fields)
                db.execute('UPDATE conversation_summaries SET ' + cols + ' WHERE conversation_id=?', (*fields.values(), cid))

        def append_turn(step, label):
            rows = [
                dict(type='USER_INPUT', source='USER_EXPLICIT', step_index=step,
                     content='<USER_REQUEST>' + label + '?</USER_REQUEST><ADDITIONAL_METADATA>PRIVATE</ADDITIONAL_METADATA>'),
                dict(type='PLANNER_RESPONSE', source='MODEL', step_index=step+1, tool_calls=['PRIVATE']),
                dict(type='GENERIC', source='MODEL', step_index=step+2, status='ERROR', error='PRIVATE tool error'),
                dict(type='PLANNER_RESPONSE', source='MODEL', step_index=step+3, content=label + '.', thinking='PRIVATE'),
            ]
            with path.open('ab') as handle:
                for row in rows:
                    handle.write(packed({'status':'DONE', **row}) + b'\n')

        append_turn(4, 'Linen')
        consent = datetime.fromisoformat(cap.store.get('capture_sessions', cid)['consent_since'])
        began = (consent + timedelta(microseconds=1)).isoformat()
        change_index(last_user_input_time=began)
        for bad, reset in [
            ({'status':'CASCADE_RUN_STATUS_RUNNING'}, {'status':'CASCADE_RUN_STATUS_IDLE'}),
            ({'not_fully_idle':1}, {'not_fully_idle':0}), ({'killed':1}, {'killed':0}),
            ({'parent_conversation_id':str(uuid4())}, {'parent_conversation_id':''}),
            ({'workspace_uris':json.dumps([self.b.as_uri()])}, {'workspace_uris':json.dumps([self.a.as_uri()])}),
            ({'last_user_input_time':consent.isoformat()}, {'last_user_input_time':began}),
            ({'step_count':9}, {'step_count':8}),
        ]:
            with self.subTest(bad=bad):
                change_index(**bad)
                self.assertTrue(cap.sync_agy(cid, 1))
                self.assertEqual(cap.sessions()[0]['saved_turns'], 0)
                change_index(**reset)
        self.assertTrue(cap.sync_agy(cid, 1))
        self.assertTrue(cap.sync_agy(cid, 1))
        self.assertEqual(cap.sessions()[0]['saved_turns'], 1)
        visible = json.loads(self.call('turn_read', {'conversation_id':cid, 'turn_id':'turn-000000000004'},
                                       self.designer)['text'])
        self.assertEqual((visible['user'], visible['assistant']), ('Linen?', 'Linen.'))
        self.assertNotIn('PRIVATE', str(visible))
        cap.change(cid, 'pause', 1)
        append_turn(8, 'Paused')
        self.assertFalse(cap.sync_agy(cid, 1))
        with patch.object(cap, 'start_reader'):
            cap.change(cid, 'resume', 2)
        self.assertTrue(cap.sync_agy(cid, 3))
        self.assertEqual(cap.sessions()[0]['saved_turns'], 1)
        append_turn(12, 'Cotton')
        change_index(last_user_input_time=datetime.now(timezone.utc).isoformat(), last_user_input_step_index=12, step_count=16)
        with patch('taskcarry.conversation_capture.time.sleep', side_effect=lambda _: cap.change(cid, 'close', 3)):
            cap.watch(cid, 3)
        self.assertEqual(cap.sessions()[0]['saved_turns'], 2)
        self.assertNotIn('Paused', str(cap.store.list('capture_turn_versions')))

    def test_agy_index_requires_the_actual_terminal_step_and_never_links_across_two_questions(self):
        from taskcarry.agy_turns import indexed_pair
        user = dict(type='USER_INPUT', source='USER_EXPLICIT', status='DONE', step_index=3,
                    content='<USER_REQUEST>Pattern?</USER_REQUEST>')
        answer = dict(type='PLANNER_RESPONSE', source='MODEL', status='DONE', step_index=4, content='Stripes.')
        def data(*rows):
            return b''.join(packed(row) + b'\n' for row in rows)
        for rows in [(answer,), (user, dict(answer, step_index=5)), (user, dict(answer, status='RUNNING')),
                     (user, dict(answer, tool_calls=['lookup'])), (user, dict(answer, truncated_fields=['content'])),
                     (user, dict(answer, type='GENERIC')), (user, answer, dict(answer, step_index=5))]:
            with self.subTest(rows=rows):
                self.assertIsNone(indexed_pair(data(*rows), 3, 5))
        self.assertIsNone(indexed_pair(data(user, answer).rstrip(), 3, 5))
        failed = dict(type='GENERIC', source='MODEL', status='ERROR', step_index=4, error='private tool output')
        final = dict(answer, step_index=5)
        turn, single = indexed_pair(data(user, failed, final), 3, 6)
        self.assertEqual((turn['user'], turn['assistant'], single), ('Pattern?', 'Stripes.', True))
        for rows in [(user, failed), (user, failed, dict(final, status='ERROR')),
                     (user, dict(failed, status='RUNNING'), final), (user, dict(failed, type='USER_INPUT'), final)]:
            self.assertIsNone(indexed_pair(data(*rows), 3, 3 + len(rows)))
        turn, same = indexed_pair(data(dict(user, step_index=1), dict(answer, step_index=2), user, answer), 3, 5)
        self.assertEqual(turn['assistant'], 'Stripes.')
        self.assertFalse(same)

    def test_agy_elided_visible_text_requires_matching_full_step_of_the_same_conversation(self):
        from taskcarry.agy_turns import indexed_pair
        full_path = self.root / 'transcript_full.jsonl'
        user = dict(type='USER_INPUT', source='USER_EXPLICIT', status='DONE', step_index=2, created_at='t1',
                    content='<USER_REQUEST>样品色号？</USER_REQUEST>')
        answer = dict(type='PLANNER_RESPONSE', source='MODEL', status='DONE', step_index=3, created_at='t2',
                      content='First 海蓝 last.', thinking='PRIVATE')
        def compact(row, visible):
            return dict(row, content=visible, truncated_fields=['content'])
        def encoded(*steps):
            return b''.join(packed(row) + b'\n' for row in steps)
        short = encoded(compact(user,'<USER_REQUEST>样\n<truncated 6 bytes>\n号？</USER_REQUEST>'),
                        compact(answer,'First \n<truncated 6 bytes>\n last.'))
        # The remainder of the complete transcript can span multiple disk blocks.
        intermediate = dict(type='GENERIC', step_index=1, content='PRIVATE' * 12000)
        for invalid in [
            encoded(user, dict(answer, created_at='old')),
            encoded(user, dict(answer, content='First other last.')),
            encoded(user, dict(answer, tool_calls=['PRIVATE'])),
            encoded(user, dict(answer, truncated_fields=['content'])),
            encoded(user, answer).rstrip(),
        ]:
            full_path.write_bytes(invalid)
            self.assertIsNone(indexed_pair(short, 2, 4, full_path))
        full_path.write_bytes(encoded(intermediate, user, answer))
        turn, single = indexed_pair(short, 2, 4, full_path)
        self.assertTrue(single)
        self.assertEqual((turn['user'],turn['assistant']), ('样品色号？','First 海蓝 last.'))
        self.assertNotIn('PRIVATE', str(turn))

    def test_read_tools_are_advertised_as_read_only_in_native_clients(self):
        from taskcarry.mcp import tools_list
        advertised = {t['name']: t['annotations']['readOnlyHint'] for t in tools_list(self.author)}
        for action in ('project_overview','project_history','discussion','turn_read'):
            self.assertTrue(advertised['taskcarry_'+action])
        self.assertFalse(advertised['taskcarry_discussion_update'])

    def topic(self, name, revision, data, author=True):
        who, task = ('author','copy') if author else ('designer','art')
        return self.execute('discussion_update', {'topic_id': name, 'task_id': task, 'workspace_id': who,
                            'expected_revision': revision, 'record': data}, self.author if author else self.designer)

    def test_history_snapshot_and_selected_views(self):
        a = self.share('Internal commercial source.', 'inside')
        b = self.share('Selected external source.', 'outside')
        def entry(i, title, ref, audience):
            return dict(id=i,kind='workline', title=title, summary='Existing baseline.',sources=[ref], audience=audience)
        entries = [entry('private','Secret cherry',a,'internal'), entry('public','Selected sample',b,'selected')]
        first = self.execute('overview_publish', {'expected_revision':0,'entries':entries})
        same = self.execute('overview_publish', {'expected_revision':1,'entries':entries})
        self.assertEqual((first['revision'],same['revision']), (1,1))
        snap = self.call('project_overview',{},self.author)
        self.assertEqual((snap['entry_count'],snap['revision']), (2,1))
        self.assertLess(len(packed(snap)),8192)
        self.share('Only the owner should see this.', 'private-draft', visibility='self')
        self.share('Published later.', 'private-draft', 2)
        private_list = self.call('project_history',{'kind':'source','query':'private-draft'},self.designer)
        self.assertEqual([r['revision'] for r in private_list['items']], [2])
        self.bind('designer','art',self.b,read_project_shared=False,read_references=[b])
        restricted = self.call('project_overview',{},self.designer)
        self.assertEqual([r['id'] for r in restricted['items']], ['public'])
        self.assertNotIn('Secret',str(restricted))
        history = self.call('project_history',{},self.designer)
        self.assertEqual([r['key'] for r in history['items']],['source:outside:1'])
        self.denial('COLLABORATION_UNAVAILABLE','project_overview',{'entry_id':'private'},self.designer)

    def test_board_matches_worker_and_internal_notifications_require_subscription(self):
        from tests.test_local_board import running_board, request
        watch = ProjectWatch(self.root / 'subscription.sqlite3')
        watch.enable(self.project,self.pid,b'synthetic-local-group')
        self.topic('trial',0,{'action':'open','title':'Assembly review','summary':'PRIVATE_MEMO_BODY','notify':True})
        watch.collect(self.project)
        self.assertEqual(watch.counts(),{})
        watch.discussion_mode(b'synthetic-local-group','mentions')
        self.topic('trial',1,{'action':'update','summary':'Still discussing.'})
        self.topic('trial',2,{'action':'update','summary':'PRIVATE_MEMO_BODY','notify':True})
        watch.collect(self.project)
        watch.collect(self.project)
        collected = []
        def deliver(text):
            collected.append(text)
            return {'state':'accepted','provider_code':0}
        self.assertEqual(watch.transmit_one(self.project,1,deliver),'accepted')
        self.assertIsNone(watch.transmit_one(self.project,1,deliver))
        self.assertIn('Assembly review',collected[0])
        self.assertNotIn('PRIVATE_MEMO_BODY',collected[0])
        self.assertNotIn('PRIVATE_MEMO_BODY',str(watch.counts()))
        with running_board(self.project) as server:
            status, visible = request(server,'/api/discussion?topic_id=trial')
            self.assertEqual(status,404)
            self.assertEqual(self.call('discussion',{'topic_id':'trial'},self.designer)['topic']['title'],'Assembly review')
            self.assertEqual(request(server,'/api/discussion?topic_id=trial',key=False)[0],403)
            self.assertEqual(request(server,'/api/capture')[0],404)
            self.assertEqual(request(server,'/api/project_history?kind=other')[0],400)

    def test_topics_decisions_and_concurrent_replies(self):
        fact = {'action':'record','kind':'decision','statement':'Synthetic baseline uses linen.',
                'fact_id':'fabric','source_revision':'baseline-one','task_id':'copy',
                'evidence':{'reference':'sample-one','summary':'The team recorded its selection.'}}
        self.call('facts',fact)
        self.call('facts',{**fact,'statement':'Use canvas for resilience.','source_revision':'two','expected_revision':1})
        choices = self.call('project_history', {'kind':'decision','query':'fabric'},self.designer)['items']
        old, current = [{k:x[k] for k in ('kind','key','sha256')} for x in choices]
        self.assertIn('canvas',self.call('project_history',current,self.designer)['text'])
        self.topic('fabric',0,{'action':'open','title':'Fabric selection','summary':'Check durability.'})
        self.topic('timing',0,{'action':'open','title':'Meeting agenda','summary':'Trial next week.'})
        receipt = self.topic('fabric',1,{'action':'reply','summary':'Tested the sample.'},False)
        self.assertEqual(receipt['revision'],2)
        with self.assertRaises(GovernanceError):
            self.topic('fabric',1,{'action':'reply','summary':'Outdated.'},False)
        with self.assertRaises(GovernanceError):
            self.topic('fabric',2,{'action':'resolve','summary':'Old baseline.', 'decision':old})
        self.topic('fabric',2,{'action':'resolve','summary':'Current decision applied.','decision':current})
        found = self.call('discussion',{'participant':'designer','query':'Fabric'},self.author)
        self.assertEqual([x['revision'] for x in found['items']],[3])
        self.assertEqual(found['raw_turns_loaded'],0)
        self.topic('timing',1,{'action':'archive','summary':'Meeting no longer required.'})
        self.assertEqual(self.call('discussion',{'state':'archived'},self.designer)['items'][0]['topic_id'],'timing')
        self.assertEqual(self.call('discussion',{'topic_id':'fabric','revision':2},self.author)['topic']['author'],'designer')

    def test_fifty_turns_consent_and_targeted_read(self):
        home = self.root / 'test-home'
        cid = str(uuid4())
        path = transcript_path(home,'antigravity',cid)
        path.parent.mkdir(parents=True)
        def append(rows):
            with path.open('a',encoding='utf-8',newline='\n') as stream:
                for row in rows:
                    stream.write(json.dumps(row,ensure_ascii=False)+'\n')
        def pair(i, user, reply):
            return [{'type':'USER_INPUT','source':'USER_EXPLICIT','status':'DONE','step_index':i,
                'content':'<USER_REQUEST>'+user+'</USER_REQUEST><ADDITIONAL_METADATA>HOST_HIDDEN</ADDITIONAL_METADATA>'},
                {'type':'GENERIC','source':'MODEL','content':'TERMINAL_HIDDEN','status':'DONE'},
                {'type':'PLANNER_RESPONSE','source':'MODEL','status':'DONE','tool_calls':['ARGUMENT_HIDDEN']},
                {'type':'PLANNER_RESPONSE','source':'MODEL','status':'DONE','content':reply,'thinking':'THOUGHT_HIDDEN'}]
        cap = Capture(self.project,home)
        data = {'workspacePaths':[str(self.a)],'conversationId':cid,'transcriptPath':str(path),
                'fullyIdle':True,'terminationReason':'NO_TOOL_CALL','invocationNum':0}
        def hook(event='Stop'):
            cap.hook(event,data,'author','copy','author')
        append(pair(0,'PREVIOUS_HIDDEN','OLD_HIDDEN'))
        hook('PreInvocation')
        cap.change(cid,'enable',0)
        hook('PreInvocation')
        for i in range(1,51):
            append(pair(i,f'合成问题 {i}',f'Synthetic final {i}.'))
            if i == 23:
                self.topic('source',0,{'action':'open','title':'Design notes','summary':'Consider the first trial.',
                                        'include_current_turn':True})
            if i == 49:
                self.topic('next',0,{'action':'open','title':'Next trial','summary':'Try another sample.',
                                      'include_current_turn':True})
            hook()
        hook()
        memo = self.call('discussion',{'topic_id':'source'},self.designer)
        self.assertNotIn('Synthetic final',str(memo))
        self.assertEqual(memo['raw_turns_loaded'],0)
        self.assertIsNone(memo['turn'])
        self.assertEqual(memo['topic']['title'],'Design notes')
        self.denial('COLLABORATION_UNAVAILABLE','turn_read',{'conversation_id':cid,'turn_id':'turn-000000000023'},self.designer)
        index = self.call('turn_read',{'conversation_id':cid},self.designer)
        self.assertEqual(index['raw_turns_loaded'],0)
        self.assertLessEqual(wire_size(index),16384)
        self.assertEqual(index['retention_limit'],8)
        self.assertEqual([item['turn_id'] for item in index['items']],
                         [f'turn-{i:012}' for i in range(50,42,-1)])
        self.denial('COLLABORATION_UNAVAILABLE','turn_read',{'conversation_id':cid,'turn_id':'turn-000000000042'},self.designer)
        self.assertEqual(self.call('discussion',{'topic_id':'next'},self.designer)['turn']['turn_id'],'turn-000000000049')
        page = self.call('turn_read',{'conversation_id':cid,'limit':3},self.designer)
        more = self.call('turn_read',{'conversation_id':cid,'limit':3,'cursor':page['next_cursor']},self.designer)
        self.assertEqual(page['items'] + more['items'], index['items'][:6])
        self.assertEqual(self.call('worker_brief',{'section':'role'},self.author)['conversation_sharing']['enabled_chats'],1)
        turn = self.call('turn_read',{'conversation_id':cid,'turn_id':'turn-000000000050'},self.designer)
        self.assertEqual(json.loads(turn['text'])['assistant'],'Synthetic final 50.')
        append(pair(51,'PAUSE_HIDDEN','PAUSE_REPLY_HIDDEN')[:1])
        cap.change(cid,'pause',1)
        append(pair(51,'ignored','PAUSE_REPLY_HIDDEN')[1:])
        hook()
        cap.change(cid,'resume',2)
        hook('PreInvocation')
        append(pair(52,'Back?','Back.'))
        hook()
        cap.change(cid,'close',3)
        append(pair(53,'CLOSED_HIDDEN','CLOSED_REPLY_HIDDEN'))
        hook()
        self.assertEqual(cap.sessions()[0]['saved_turns'],8)
        self.assertEqual(len(cap.store.list('capture_turn_versions')),8)
        self.assertEqual(len(cap.store.list('capture_turn_index')),8)
        shared = self.call('turn_read',{'conversation_id':cid},self.designer)
        self.assertEqual([x['turn_id'] for x in shared['items']],
                         [f'turn-{i:012}' for i in (52,50,49,48,47,46,45,44)])
        self.assertIsNone(cap.store.get('capture_turn_versions',cid+':turn-000000000043:1'))
        self.assertEqual(self.call('turn_read',{},self.author)['enabled_chats'],0)
        latest = self.call('turn_read',{'conversation_id':cid,'turn_id':'turn-000000000052'},self.designer)
        self.assertEqual(json.loads(latest['text'])['assistant'],'Back.')
        stored = json.dumps(self.core.store.list('capture_turn_versions'))
        self.assertNotIn('_HIDDEN',stored)
        self.bind('designer','art',self.b,read_project_shared=False)
        self.denial('COLLABORATION_UNAVAILABLE','turn_read',{'conversation_id':cid},self.designer)

    def test_hook_recovery_is_metadata_only_and_respects_new_consent(self):
        from taskcarry.agy_turns import completed_turn
        cid = str(uuid4())
        cap = Capture(self.project,self.root)
        path = transcript_path(self.root,'antigravity',cid)
        path.parent.mkdir(parents=True)
        path.touch()
        data = {'conversationId':cid,'transcriptPath':str(path),'workspacePaths':[str(self.a)],
                'fullyIdle':True,'terminationReason':'NO_TOOL_CALL','invocationNum':0}
        cap.hook('PreInvocation',data,'author','copy','author')
        cap.change(cid,'enable',0)
        cap.hook('PreInvocation',data,'author','copy','author')
        rows = [{'source':'USER_EXPLICIT','status':'DONE','type':'USER_INPUT','step_index':6,
                 'content':'<USER_REQUEST>Question</USER_REQUEST><ADDITIONAL_METADATA>omit</ADDITIONAL_METADATA>'},
                {'source':'MODEL','status':'DONE','type':'PLANNER_RESPONSE','content':'Visible.',
                 'thinking':'NEVER_PERSIST_THIS'}]
        def encode():
            return b''.join(packed(r)+b'\n' for r in rows)
        path.write_bytes(encode())
        with patch.object(cap,'consume',side_effect=OSError('synthetic interruption')), self.assertRaises(OSError):
            cap.hook('Stop',data,'author','copy','author')
        job = next((cap.store.directory/'capture-pending'/cid).glob('*.json'))
        self.assertEqual(set(json.loads(job.read_bytes())),{'generation','identity','end','terminal'})
        cap.change(cid,'pause',1)
        cap.change(cid,'resume',2)
        cap.hook('PreInvocation',data,'author','copy','author')
        self.assertEqual(cap.store.list('capture_turn_versions'),[])
        rows[1]['content'] = 'Here is the excerpt.\n~~~console\n' + 'OUTPUT_SECRET\n'*100 + '~~~'
        self.assertNotIn('OUTPUT_SECRET',completed_turn(encode())['assistant'])
        rows[1]['truncated_fields'] = ['content']
        self.assertIsNone(completed_turn(encode()))
