"""Run a private team conversation against an isolated project and an in-process Serve fixture."""
import hashlib
import json
import secrets
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.extend([str(ROOT), str(ROOT / "examples" / "https_reader")])
try:
    from starlette.testclient import TestClient
    from mcp.server.fastmcp import FastMCP
except ImportError:
    TestClient = None


@unittest.skipUnless(TestClient, "Install the optional HTTPS dependencies")
class TeamAccessTest(unittest.TestCase):
    def test_team_peer_reads_current_material_and_returns_own_text(self):
        from fixture import execute, make_fixture
        from taskcarry.api import invoke
        from taskcarry.conversation_capture import Capture
        from taskcarry.core import Core
        from taskcarry.worker_channel import Caller
        from taskcarry.member_join import join_workspace
        from taskcarry_https.team import ServePeer, TeamInvitation, create_team_app

        root = ROOT / "validation" / "local"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            source, other, _ = make_fixture(Path(tmp)/"sample", int(time.time())+3600)
            source_ctl = Core(source.control)
            studio = source_ctl.store.get("worker_bindings", "studio").copy()
            studio["assignments"][0]["write_actions"].extend(["experience_note", "experience_feedback"])
            studio.update(revision=2, overview_roles=[{"role":"Studio", "responsibility":"Prepare exhibition notes.",
                                                        "task_id":"prepare-guide"}])
            execute(source.control, "worker_binding", {"record":studio, "expected_revision":1})
            invite = TeamInvitation(source.control, source.project_id, source.project_name, "studio", 2,
                                    "Copy reviewer", "prepare-guide", "studio", source.expires_at, source.sources,
                                    "my-note", "my-note-receipt", "Review one line.", True, other.reference_id)
            origin = "https://team.example.test"
            token = secrets.token_urlsafe(32)
            identity = {"Node":{"StableID":"fixture-device"}, "UserProfile":{"ID":44,"LoginName":"editor@example.test"}}
            network = ServePeer("fixture-device","44",frozenset({"192.0.2.17"}),lambda ip:identity)
            app = create_team_app(origin, invite, hashlib.sha256(token.encode()).digest(), network, enrollment_token=token)
            headers = {"Accept":"application/json, text/event-stream",
                       "X-Forwarded-Proto":"https","X-Forwarded-Host":"team.example.test","X-Forwarded-For":"192.0.2.17",
                       "Tailscale-User-Login":"editor@example.test"}
            with TestClient(app,base_url=origin,headers=headers,client=("127.0.0.1",50001)) as client:
                area = Path(tmp) / "new-working-chat"
                area.mkdir()
                invite_url = origin + "/join"
                def fetch(url, confirmation=None):
                    reply = (client.get(url) if confirmation is None else
                             client.post(url, headers={"TaskCarry-Confirm": confirmation}))
                    reply.raise_for_status()
                    return reply.json()

                for header in ({"X-Forwarded-For":"192.0.2.18"}, {"Tailscale-Funnel-Request":"?1"}):
                    self.assertEqual(client.get("/join", headers=header).json(), {"error":"access_denied"})
                self.assertEqual(client.post("/join", headers={"TaskCarry-Confirm":"old-offer"}).status_code, 403)
                self.assertNotIn(token, client.get("/join").text)
                options = dict(invitation=invite_url, fetch=fetch, home=Path(tmp) / "client-home")
                plan = join_workspace(area, **options)
                self.assertEqual(list(area.iterdir()), [])
                self.assertEqual(plan["role_ceiling"], "worker")
                config_path = area / ".workbuddy" / "mcp.json"
                config_path.parent.mkdir()
                existing = {"mcpServers": {"other": {"command":"existing-tool"}},"theme":"day"}
                config_path.write_text(json.dumps(existing), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Preview again"):
                    join_workspace(area, mode="execute", plan_id=plan["plan_id"], **options)
                self.assertEqual(json.loads(config_path.read_text(encoding="utf-8")), existing)
                plan = join_workspace(area, **options)
                params = dict(mode="execute", plan_id=plan["plan_id"], **options)
                installed = join_workspace(area, **params)
                self.assertTrue(installed["effects_executed"])
                self.assertFalse(installed["native_loading_verified"])
                self.assertIn("fully quit and reopen", installed["next_step"])
                self.assertIn(plan["server"], installed["next_step"])
                self.assertFalse(join_workspace(area, **params)["effects_executed"])
                self.assertNotIn(token, json.dumps([plan,installed]))
                settings = json.loads(config_path.read_text(encoding="utf-8"))
                member = settings["mcpServers"].pop(plan["server"])
                self.assertEqual(settings, existing)
                self.assertFalse(list(area.rglob("*.sqlite3")))
                self.assertEqual(member["url"], origin+"/mcp")
                client.headers.update(member["headers"])
                def rpc(method, params, **kwargs):
                    return client.post("/mcp",json={"jsonrpc":"2.0","id":1,"method":method,"params":params},**kwargs)
                def tool(name, **args):
                    reply = rpc("tools/call",{"name":name,"arguments":args})
                    self.assertEqual(reply.status_code, 200, reply.text)
                    result = reply.json()["result"]
                    self.assertFalse(result.get("isError"), result["content"])
                    return result["structuredContent"]
                for bad in ({"Authorization":"Bearer another-job"},{"Tailscale-Funnel-Request":"?1"},
                            {"X-Forwarded-For":"192.0.2.18"},{"Tailscale-User-Login":"someone@example.test"}):
                    rejected = rpc("tools/list",{},headers=bad)
                    self.assertEqual(rejected.status_code,403)
                    self.assertEqual(rejected.json(),{"error":"access_denied"})
                params = {"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"fixture","version":"1"}}
                initialized = rpc("initialize",params).json()["result"]
                self.assertEqual(initialized["protocolVersion"], "2025-11-25")
                self.assertIn("current_workbench", initialized["instructions"])
                tools = {t["name"]: t for t in rpc("tools/list",{}).json()["result"]["tools"]}
                self.assertNotIn("taskcarry_worker_disposition",tools)
                assignment = tool("taskcarry_assignment")
                self.assertEqual(assignment["current_workbench"],other.reference())
                self.assertEqual(assignment["conversation_sharing"]["mode"], "recent_turns")
                self.assertEqual(assignment["conversation_sharing"]["retention_limit"], 8)
                teammate = tool("taskcarry_member_lookup", query="Studio")
                self.assertEqual((teammate["state"], teammate["total"]), ("matched", 1))
                sharing = tool("taskcarry_turn_read", owner=teammate["items"][0]["binding_id"])
                self.assertEqual((sharing["enabled_chats"], sharing["items"], sharing["raw_turns_loaded"]), (0, [], 0))
                guidance = sharing["if_turn_missing"]
                self.assertIn(guidance, tools["taskcarry_turn_read"]["description"])
                missing = rpc("tools/call", {"name": "taskcarry_turn_read",
                              "arguments": {"conversation_id": "missing-example-chat"}}).json()["result"]
                self.assertTrue(missing["isError"])
                self.assertEqual(missing["structuredContent"]["error"]["details"]["if_turn_missing"], guidance)
                self.assertIn(guidance, missing["content"][0]["text"])
                self.assertNotIn("missing-example-chat", json.dumps(missing))
                capture = Capture(source.control, Path(tmp))
                cid = "studio-example-chat"
                session = capture.new_session(cid, "codex", "studio", "prepare-guide", "studio")
                session.update(state="active", generation=1)
                turn = {"turn_id": "caption", "user": "Which cloth?", "assistant": "Blue.", "omissions": False}
                with capture.store.transaction():
                    capture.save_turn(session, None, turn)
                    capture.store.put("capture_sessions", cid, session)
                capture.change(cid, "close", 1)
                index = tool("taskcarry_turn_read", conversation_id=cid)
                self.assertEqual((index["sharing"], index["if_turn_missing"]), ("off", guidance))
                exact = tool("taskcarry_turn_read", conversation_id=cid, turn_id="caption", revision=1)
                self.assertEqual(json.loads(exact["text"]), turn)
                self.assertEqual(hashlib.sha256(exact["text"].encode()).hexdigest(), exact["sha256"])
                self.assertEqual(exact["if_turn_missing"], guidance)
                stale = rpc("tools/call", {"name": "taskcarry_turn_read", "arguments": {
                    "conversation_id": cid, "turn_id": "caption", "revision": 2}}).json()["result"]
                self.assertEqual(stale["structuredContent"], missing["structuredContent"])
                self.assertEqual(tool("taskcarry_team_directory",section="project_map")["items"][0]["role"], "Studio")
                base = {"contract_version": 1, "project_id": source.project_id, "revision": 1,
                        "owner_binding_id": "studio", "task_id": "prepare-guide", "workspace_id": "studio",
                        "evidence_refs": [other.reference()], "change_reason": "Visitor trial"}
                note = {**base, "experience_id": "visitor-route", "scope": "task", "state": "active",
                        "problem": "Which sign should visitors follow?", "suggestion": "Use the blue sign.",
                        "applies_when": [{"key": "entry", "equals": "blue"}], "exclusions": [], "reevaluate_when": []}
                feedback = {**base, "feedback_id": "visitor-result", "experience_id": "visitor-route",
                            "note_revision": 1, "outcome": "helpful", "summary": "Visitors found the guide."}
                self.assertEqual(tool("taskcarry_experience_query")["items"], [])
                for action, record in (("experience_note", note), ("experience_feedback", feedback)):
                    name = "taskcarry_" + action
                    self.assertIn(name, tools)
                    plan = tool(name, mode="plan", record=record, expected_revision=0)
                    self.assertFalse(plan["effects_executed"])
                    applied = tool(name, mode="execute", plan_id=plan["plan_id"])
                    self.assertEqual(applied["reference"]["revision"], 1)
                    self.assertFalse(tool(name, mode="execute", plan_id=plan["plan_id"])["effects_executed"])
                for section, ids in (("get", {"experience_id": "visitor-route"}),
                                     ("feedback_get", {"feedback_id": "visitor-result"})):
                    query = {"section": section, "revision": 1, **ids}
                    remote = tool("taskcarry_experience_query", **query)
                    local = invoke(source.control, "experience_query", query, caller=Caller("studio", "worker", source.project_id))
                    self.assertEqual(remote["content_sha256"], local["content_sha256"])
                    self.assertEqual(remote["record"], local["record"])
                denied = rpc("tools/call", {"name": "taskcarry_experience_note", "arguments": {
                    "mode": "plan", "expected_revision": 0, "record": {**note, "scope": "project", "experience_id": "new-rule"}}})
                self.assertTrue(denied.json()["result"]["isError"])
                self.assertIsNone(source_ctl.store.get("experience_notes", "new-rule"))
                self.assertIn("内部备料单",tool("taskcarry_read_source",**other.reference())["text"])
                actor = Caller("studio","worker",source.project_id)
                (Path(tmp)/"sample"/"studio"/"internal-note.md").write_bytes(b"Updated note.")
                next_source=execute(source.control,"source_share",{"task_id":"prepare-guide","workspace_id":"studio",
                    "reference_id":other.reference_id,"expected_revision":1,"visibility":"project","path":"internal-note.md"},actor)
                self.assertEqual(tool("taskcarry_assignment")["current_workbench"],next_source["reference"])
                args = {"text":"My independent review.","task_version":assignment["task_version"],"expected_revision":0,
                        "display_title":"Visitor guide review"}
                delivered = tool("taskcarry_submit_draft",**args)
                self.assertEqual(delivered,tool("taskcarry_submit_draft",**args))
                stored = invoke(source.control, "source_share", {"mode": "get", "reference_id": delivered["reference"]["reference_id"]})
                self.assertEqual("Visitor guide review", stored["display_title"])
                self.assertEqual(delivered["reference"]["reference_id"],"my-note")
                self.assertEqual(invoke(source.control,"source_read",{"reference":delivered["reference"]})["text"],args["text"])
                self.assertEqual(tool("taskcarry_submission_status")["handback_id"],"my-note-receipt")
                studio.update(revision=3,state="revoked")
                execute(source.control,"worker_binding",{"record":studio,"expected_revision":2})
                self.assertEqual(rpc("tools/list",{}).status_code,403)
                self.assertEqual(client.get("/join").status_code,403)

    def test_claim_deadline_does_not_end_enrolled_team_work(self):
        from fixture import execute, make_fixture
        from taskcarry import member_join
        from taskcarry.api import invoke
        from taskcarry.core import Core
        from taskcarry_https import reader, team
        from taskcarry_https.team_host import make_team_app, profile_key

        start = int(time.time())
        clock = SimpleNamespace(time=lambda: start)
        root = ROOT / "validation" / "local"
        root.mkdir(parents=True, exist_ok=True)
        with (tempfile.TemporaryDirectory(dir=root) as tmp, patch.object(team, "time", clock),
              patch.object(reader, "time", clock), patch.object(member_join, "time", clock)):
            area = Path(tmp)
            source, desk, _ = make_fixture(area / "project", start + 500)
            work = area / "member"
            work.mkdir()
            profile = {
                "control": str(source.control), "project_id": source.project_id, "project_name": source.project_name,
                "task_id": "prepare-guide", "workspace_id": "studio", "binding_id": "studio", "binding_revision": 1,
                "role_label": "Studio reviewer", "instructions": "Review the note.",
                "reference_id": "studio-review", "handback_id": "studio-review-receipt", "workbench_id": desk.reference_id,
                "sources": [vars(s) for s in source.sources], "target_node": "studio-device",
                "target_owner": "12", "target_ips": ["192.0.2.7"],
                "join_expires_at": start + 60, "membership_expires_at": None,
            }
            peer = {"Node": {"StableID": "studio-device"}, "UserProfile": {"ID": 12, "LoginName": "qa@example.test"}}
            origin = "https://studio.example.test"
            headers = {"X-Forwarded-Host": "studio.example.test", "X-Forwarded-Proto": "https",
                       "X-Forwarded-For": "192.0.2.7", "Tailscale-User-Login": "qa@example.test",
                       "Accept": "application/json, text/event-stream"}

            def open_client(config):
                app = make_team_app(config, origin, lambda ip: peer, key=profile_key(area / "host.json"))
                return TestClient(app, base_url=origin, headers=headers, client=("127.0.0.1", 50001))

            def request_tool(client, name, args=None):
                return client.post("/mcp", json={"jsonrpc": "2.0", "method": "tools/call", "id": 1,
                                                 "params": {"name": name, "arguments": args or {}}})

            def call(client, name, args=None):
                reply = request_tool(client, name, args)
                self.assertEqual(reply.status_code, 200)
                result = reply.json()["result"]
                self.assertFalse(result.get("isError"), result["content"])
                return result["structuredContent"]

            def submit(client, revision, text):
                role = call(client, "taskcarry_assignment")
                self.assertEqual(role["current_workbench"], desk.reference())
                receipt = call(client, "taskcarry_submit_draft", {
                    "expected_revision": revision, "text": text, "task_version": role["task_version"]})
                self.assertEqual(invoke(source.control, "source_read", {"reference": receipt["reference"]})["text"], text)
                return receipt

            with open_client(profile) as client:
                def fetch(url, confirmation=None):
                    response = client.get(url) if confirmation is None else client.post(
                        url, headers={"TaskCarry-Confirm": confirmation})
                    response.raise_for_status()
                    return response.json()
                arguments = {"invitation": origin + "/join", "fetch": fetch, "home": area / "client-home"}
                preview = member_join.join_workspace(work, **arguments)
                self.assertEqual(preview["join_expires_at"], start + 60)
                self.assertIsNone(preview["membership_expires_at"])
                configured = member_join.join_workspace(work, mode="execute", plan_id=preview["plan_id"], **arguments)
                entry = json.loads((work / ".workbuddy" / "mcp.json").read_text("utf-8"))["mcpServers"][configured["server"]]
                saved_headers = entry["headers"]
                client.headers.update(saved_headers)
                first = submit(client, 0, "First checked version.")

            clock.time = lambda: start + 61
            with open_client(profile) as client:
                self.assertEqual(client.get("/join").status_code, 403)
                self.assertEqual(client.post("/join").status_code, 403)
                client.headers.update(saved_headers)
                self.assertEqual(call(client, "taskcarry_assignment")["membership"], {
                    "state": "active", "term": "until_revoked", "membership_expires_at": None,
                    "join_expires_at": start + 60})
                self.assertEqual(call(client, "taskcarry_submission_status")["reference"], first["reference"])
                second = submit(client, 1, "Second version with the same membership.")
                self.assertEqual((second["handback_id"], second["revision"]), (first["handback_id"], 2))

            with open_client({**profile, "join_expires_at": None}) as client:
                preview = client.get("/join").json()["offer"]
                self.assertIsNone(preview["expires_at"])
                self.assertIsNone(preview["membership_expires_at"])
                client.headers.update(saved_headers)
                self.assertEqual(call(client, "taskcarry_submission_status")["reference"], second["reference"])

            with open_client({**profile, "join_expires_at": start + 120, "membership_expires_at": start + 180}) as client:
                preview = client.get("/join").json()
                self.assertEqual(preview["offer"]["membership_expires_at"], start + 180)
                client.headers.update(saved_headers)
                self.assertEqual(call(client, "taskcarry_assignment")["membership"]["term"], "until_date")
                clock.time = lambda: start + 121
                self.assertEqual(call(client, "taskcarry_submission_status")["reference"], second["reference"])
                clock.time = lambda: start + 180
                self.assertEqual(client.post("/mcp").status_code, 403)

            temporary = {k: v for k, v in profile.items() if k not in {"join_expires_at", "membership_expires_at"}}
            with open_client({**temporary, "expires_at": start + 300}) as client:
                preview = client.get("/join").json()
                self.assertEqual(preview["offer"]["schema"], "taskcarry.worker-invite.v1")
                token = client.post("/join", headers={"TaskCarry-Confirm": preview["offer_id"]}).json()["access_token"]
                client.headers["Authorization"] = "Bearer " + token
                self.assertEqual(call(client, "taskcarry_assignment")["binding_id"], "studio")
                clock.time = lambda: start + 300
                self.assertEqual(client.post("/mcp").status_code, 403)

            with open_client({**temporary, "expires_at": start + 300, "membership_expires_at": None}) as client:
                self.assertEqual(client.get("/join").status_code, 403)
                client.headers["Authorization"] = "Bearer " + token
                self.assertEqual(call(client, "taskcarry_assignment")["membership"], {
                    "state": "active", "term": "until_revoked", "membership_expires_at": None,
                    "join_expires_at": start + 300})
                self.assertEqual(call(client, "taskcarry_submission_status")["reference"], second["reference"])

            with open_client(profile) as client:
                client.headers.update(saved_headers)
                task_version = call(client, "taskcarry_assignment")["task_version"]
                store = Core(source.control).store
                record = dict(store.get("worker_bindings", "studio"), revision=2, state="revoked")
                execute(source.control, "worker_binding", {"record": record, "expected_revision": 1})
                next_draft = {"text": "A third version.", "expected_revision": second["revision"],
                              "task_version": task_version}
                for name, args in (("taskcarry_read_source", desk.reference()), ("taskcarry_submit_draft", next_draft)):
                    with self.subTest(tool=name):
                        denied = request_tool(client, name, args)
                        self.assertEqual((denied.status_code, denied.json()), (403, {"error": "membership_inactive"}))
                source_record = store.get("worker_sources", second["reference"]["reference_id"])
                self.assertEqual({key: source_record[key] for key in second["reference"]}, second["reference"])
                self.assertEqual(store.get("worker_handbacks", second["handback_id"])["revision"], second["revision"])
                self.assertEqual(client.get("/join").json(), {"error": "access_denied"})
                self.assertEqual(client.post("/mcp", headers={"Authorization": "Bearer invalid"}).json(),
                                 {"error": "access_denied"})
