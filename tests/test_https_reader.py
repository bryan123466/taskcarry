"""Synthetic protocol smoke. Install the optional HTTPS extra to run this test."""
import asyncio
from dataclasses import asdict
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
# When run with -I, the selected installed core keeps precedence over the checkout.
sys.path.extend([str(ROOT), str(ROOT / "examples" / "https_reader")])
try:
    import httpx
    import uvicorn
    from mcp import ClientSession
    from mcp.client.auth import OAuthClientProvider
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import OAuthClientMetadata
except ImportError:
    HAS_HTTPS = False
else:
    from fixture import execute, make_fixture
    from taskcarry_https.server import create_app
    from taskcarry_https.web_host import invitation_from_profile
    HAS_HTTPS = True


class SessionStorage:
    tokens = None
    client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client_info):
        self.client = client_info


class ConsentReturnPage(HTMLParser):
    refresh = None
    link = None
    link_rel = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "meta" and attributes.get("http-equiv") == "refresh":
            self.refresh = attributes.get("content")
        elif tag == "a":
            self.link = attributes.get("href")
            self.link_rel = attributes.get("rel")


@unittest.skipUnless(HAS_HTTPS, "Install the optional HTTPS dependencies")
class HttpFixture(unittest.IsolatedAsyncioTestCase):
    def select_invitation(self, invitation):
        return invitation

    def make_app(self):
        profile = asdict(self.invite)
        profile.update(control=str(self.invite.control), sources=list(profile["sources"]),
                       mode="reviewer" if "draft_reference_id" in profile else "reader")
        self.assertEqual(self.invite, invitation_from_profile(json.loads(json.dumps(profile))))
        return create_app(self.origin, invitation_from_profile(profile), self.code, test_redirect=self.redirect,
                          audit=lambda event, **details: self.events.append((event, details)))

    async def asyncSetUp(self):
        base = ROOT / "validation" / "local"
        base.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(self.tmp.cleanup)
        self.invite, self.other, self.marker = make_fixture(Path(self.tmp.name) / "fixture", int(time.time()) + 600)
        self.invite = self.select_invitation(self.invite)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.origin = "http://127.0.0.1:" + str(self.sock.getsockname()[1])
        self.redirect = self.origin + "/callback"
        self.code = secrets.token_urlsafe(24)
        self.events = []
        self.app = self.make_app()
        self.server = uvicorn.Server(uvicorn.Config(self.app, access_log=False, log_level="error", proxy_headers=False))
        self.lifetime = asyncio.create_task(self.server.serve(sockets=[self.sock]))
        self.addAsyncCleanup(self.close_server)
        for _ in range(200):
            if self.server.started:
                break
            await asyncio.sleep(.025)
        self.assertTrue(self.server.started)
        self.storage = SessionStorage()

    async def close_server(self):
        self.server.should_exit = True
        await asyncio.wait_for(self.lifetime, 10)
        self.sock.close()

    def client_auth(self, *, browser_form=False):
        async def approve(url):
            async with httpx.AsyncClient(trust_env=False) as web:
                redirect = await web.get(url)
                self.assertIn(redirect.status_code, (302, 303, 307))
                consent = redirect.headers["location"]
                form = await web.get(consent)
                self.assertEqual(200, form.status_code)
                self.assertEqual("same-origin", form.headers["Referrer-Policy"])
                self.assertEqual("no-store", form.headers["Cache-Control"])
                self.assertIn(self.invite.sources[0].title, form.text)
                self.assertNotIn(self.other.title, form.text)
                for rejected_origin in ("null", "https://example.invalid"):
                    denied = await web.post(consent, data={"owner_code": self.code}, headers={"Origin": rejected_origin})
                    self.assertEqual(403, denied.status_code)
                    self.assertEqual("Invalid origin.", denied.text)
                retry = await web.post(consent, data={"owner_code": "incorrect"}, headers={"Origin": self.origin})
                self.assertIn("重新复制", retry.text)
                self.assertEqual("same-origin", retry.headers["Referrer-Policy"])
                headers = {"Origin": self.origin}
                if browser_form:
                    headers.update({"Accept": "text/html", "Sec-Fetch-Mode": "navigate"})
                result = await web.post(consent, data={"owner_code": self.code}, headers=headers)
                self.assertEqual("no-referrer", result.headers["Referrer-Policy"])
                self.assertEqual("no-store", result.headers["Cache-Control"])
                if browser_form:
                    self.assertEqual(200, result.status_code)
                    landing = ConsentReturnPage()
                    landing.feed(result.text)
                    callback = landing.link
                    self.assertIsNotNone(callback)
                    self.assertEqual("0;url=" + callback, landing.refresh)
                    self.assertEqual("noreferrer", landing.link_rel)
                    self.assertNotIn(self.code, result.text)
                else:
                    self.assertEqual(303, result.status_code)
                    callback = result.headers["location"]
                self.assertEqual(self.redirect, callback.split("?")[0])
                query = parse_qs(urlsplit(callback).query)
                self.callback = query["code"][0], query["state"][0]
                self.assertEqual(403, (await web.get(consent)).status_code)
                repeat = await web.post(consent, data={"owner_code": self.code}, headers=headers)
                self.assertEqual(403, repeat.status_code)
                self.assertIn("回原应用查看连接状态", repeat.text)
                self.assertNotIn(self.callback[0], repeat.text)

        async def return_callback():
            return self.callback

        return OAuthClientProvider(self.origin + "/mcp", OAuthClientMetadata(redirect_uris=[self.redirect],
            client_name="Synthetic independent member", token_endpoint_auth_method="none", scope=self.invite.oauth_scope),
            self.storage, approve, return_callback)


class ReaderProtocolTest(HttpFixture):
    async def inspect_with_node(self):
        inspector = os.environ.get("TASKCARRY_TEST_INSPECTOR")
        if not inspector:
            return
        # The CLI accepts bearer headers as options. Supply its in-process argv
        # via stdin so the short-lived credential never appears in the OS argv.
        launcher = ("import fs from 'node:fs'; import {pathToFileURL} from 'node:url';"
                    "const opts=JSON.parse(fs.readFileSync(0,'utf8'));"
                    "process.exit=code=>{process.exitCode=code;};"
                    "process.argv=[process.execPath,...opts]; await import(pathToFileURL(opts[0]).href);")
        for method, extra in (("tools/list", []), ("tools/call", ["--tool-name", "taskcarry_read_source",
                                                                   "--tool-arg", "reference_id=visitor-guide"])):
            args = [inspector, self.origin + "/mcp", "--transport", "http", "--method", method, *extra,
                    "--header", "Authorization: Bearer " + self.storage.tokens.access_token]
            command = await asyncio.create_subprocess_exec("node", "--input-type=module", "-e", launcher,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, stderr = await asyncio.wait_for(command.communicate(json.dumps(args).encode()), 35)
            diagnostic = stderr.decode(errors="replace").replace(self.storage.tokens.access_token, "[redacted]")[:300]
            self.assertEqual(command.returncode, 0, method + " " + diagnostic)
            data = json.loads(stdout)
            if method == "tools/list":
                self.assertEqual({t["name"] for t in data["tools"]}, {"taskcarry_assignment", "taskcarry_read_source"})
            else:
                self.assertIn(self.marker, json.dumps(data))

    async def test_oauth_read_and_revoke(self):
        async with httpx.AsyncClient(trust_env=False) as anon:
            res = await anon.post(self.origin + "/mcp", json={})
            self.assertEqual(401, res.status_code)
            self.assertIn("resource_metadata", res.headers["WWW-Authenticate"])
            metadata = await anon.get(self.origin + "/.well-known/oauth-authorization-server")
            self.assertIn("S256", metadata.json()["code_challenge_methods_supported"])
            mismatch = await anon.post(self.origin + "/token", data={"resource": "https://example.invalid/mcp"})
            self.assertEqual("invalid_target", mismatch.json()["error"])

        async with httpx.AsyncClient(trust_env=False, auth=self.client_auth(), follow_redirects=True) as client:
            async with streamable_http_client(self.origin + "/mcp", http_client=client) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    negotiation = await session.initialize()
                    self.assertTrue(negotiation.protocolVersion)
                    self.assertEqual({"taskcarry_assignment", "taskcarry_read_source"}, {t.name for t in (await session.list_tools()).tools})
                    self.assertTrue((await session.call_tool("taskcarry_submit_draft", {})).isError)
                    assignment = await session.call_tool("taskcarry_assignment", {})
                    self.assertFalse(assignment.isError, assignment.content[0].text if assignment.isError else "")
                    role = assignment.structuredContent or json.loads(assignment.content[0].text)
                    self.assertEqual([self.invite.sources[0].reference_id], [s["reference_id"] for s in role["sources"]])
                    self.assertNotIn(self.other.title, json.dumps(role, ensure_ascii=False))
                    good = await session.call_tool("taskcarry_read_source", {"reference_id": self.invite.sources[0].reference_id})
                    self.assertFalse(good.isError, good.content[0].text if good.isError else "")
                    material = good.structuredContent or json.loads(good.content[0].text)
                    self.assertIn(self.marker, material["text"])
                    for ref_id in [self.other.reference_id, "no-such-source"]:
                        denied = await session.call_tool("taskcarry_read_source", {"reference_id": ref_id})
                        self.assertTrue(denied.isError)
                        self.assertNotIn(self.other.title, denied.content[0].text)
                    prior_events = len(self.events)
                    await self.inspect_with_node()
                    inspector_protocols = [data["protocol"] for name, data in self.events[prior_events:] if name == "mcp_initialized"]
                    if os.environ.get("TASKCARRY_TEST_INSPECTOR"):
                        self.assertEqual(2, len(inspector_protocols))
                    commands = StdioServerParameters(command=sys.executable, args=[
                        "-I", "-m", "taskcarry", "--project", str(self.invite.control), "--binding", self.invite.binding_id,
                        "--role", "reader", "--project-id", self.invite.project_id, "mcp"])
                    async with stdio_client(commands) as (sr, sw), ClientSession(sr, sw) as local:
                        stdio_hello = await local.initialize()
                        original = await local.call_tool("taskcarry_source_read", {"reference": self.invite.sources[0].reference()})
                        payload = json.loads(original.content[0].text)
                        self.assertTrue(payload["ok"])
                        self.assertEqual(payload["result"]["text"], material["text"])
                    record = {"contract_version": 1, "project_id": self.invite.project_id, "revision": 2,
                              "binding_id": "guest", "role": "reader", "state": "revoked", "read_project_shared": True,
                              "share_project": False, "assignments": [{"task_id": "review-guide", "workspace_id": "guest",
                                                                      "write_actions": []}]}
                    execute(self.invite.control, "worker_binding", {"record": record, "expected_revision": 1})
                    after = await session.call_tool("taskcarry_read_source", {"reference_id": self.invite.sources[0].reference_id})
                    self.assertTrue(after.isError)
        self.assertIn(("mcp_initialized", {"protocol": negotiation.protocolVersion, "encoding": "json"}), self.events)
        async with httpx.AsyncClient(trust_env=False) as web:
            rev = await web.post(self.origin + "/revoke", data={"client_id": self.storage.client.client_id,
                                                                 "token": self.storage.tokens.access_token})
            self.assertEqual(200, rev.status_code)
            self.assertEqual(401, (await web.post(self.origin + "/mcp", json={},
                                    headers={"Authorization": "Bearer " + self.storage.tokens.access_token})).status_code)
        if os.environ.get("TASKCARRY_TEST_INSPECTOR"):
            print(json.dumps({"client_sdk_http": negotiation.protocolVersion, "inspector_http": inspector_protocols,
                              "installed_core_stdio": stdio_hello.protocolVersion, "same_source_text": True}))

    async def test_frozen_version_and_revocation_of_just_one_source(self):
        from taskcarry.worker_channel import Caller
        from taskcarry_https.reader import InvitationUnavailable
        fixture = self.invite.control.parent
        allowed = self.invite.sources[0]
        actor = Caller("studio", "worker", self.invite.project_id)
        original = self.invite.read(allowed.reference_id)
        (fixture / "studio" / "visitor-guide.md").write_text("Updated synthetic instructions.", encoding="utf-8")
        newer = execute(self.invite.control, "source_share", {"reference_id": allowed.reference_id, "path": "visitor-guide.md",
            "task_id": "prepare-guide", "workspace_id": "studio", "expected_revision": 1, "visibility": "project"}, actor)
        self.assertEqual(2, newer["reference"]["revision"])
        self.assertEqual(original, self.invite.read(allowed.reference_id))
        execute(self.invite.control, "source_share", {"reference_id": allowed.reference_id, "expected_revision": 2,
                                                       "revoke": True}, actor)
        self.assertEqual([], self.invite.assignment()["sources"])
        with self.assertRaises(InvitationUnavailable):
            self.invite.read(allowed.reference_id)


class ReviewProtocolTest(HttpFixture):
    def select_invitation(self, invitation):
        from taskcarry.core import Core
        from taskcarry_https.review import ReviewInvitation
        root = invitation.control.parent / "writer"
        root.mkdir()
        Core(invitation.control).task("write-guide", "Write a synthetic FAQ", "writer")
        record = {"contract_version": 1, "project_id": invitation.project_id, "revision": 1, "binding_id": "writer",
                  "role": "worker", "state": "active", "read_project_shared": False, "share_project": True,
                  "read_references": [invitation.sources[0].reference()],
                  "overview_roles": [{"role": "Studio", "responsibility": "Prepare the guide.", "task_id": "prepare-guide"},
                                     {"role": "Editor", "responsibility": "Draft the FAQ.", "task_id": "write-guide"},
                                     {"role": "Visitor desk", "responsibility": "External scheduling.", "external": True}],
                  "assignments": [{"task_id": "write-guide", "workspace_id": "writer", "write_actions": ["handback"]}]}
        execute(invitation.control, "worker_binding", {"record": record, "expected_revision": 0,
                "workspaces": [{"workspace_id": "writer", "path": str(root)}]})
        return ReviewInvitation(invitation.control, invitation.project_id, invitation.project_name, "writer", 1,
            "FAQ editor", "write-guide", "writer", invitation.expires_at, invitation.sources,
            "guide-draft", "guide-submission", "Read the public guide and submit a draft FAQ.", include_project_map=True)

    async def test_submit_governor_reads_original_and_author_reads_review(self):
        import hashlib
        from taskcarry.api import invoke
        from taskcarry.store import GovernanceError
        from taskcarry.worker_channel import Caller
        caller = Caller("writer", "worker", self.invite.project_id)
        with self.assertRaises(GovernanceError):
            invoke(self.invite.control, "source_read", {"reference": self.other.reference()}, caller=caller)
        visible = invoke(self.invite.control, "worker_brief", {"section": "tasks"}, caller=caller)
        self.assertEqual([t["task_id"] for t in visible["items"]], ["write-guide"])
        async with httpx.AsyncClient(trust_env=False, auth=self.client_auth(browser_form=True), follow_redirects=True) as client:
            async with streamable_http_client(self.origin + "/mcp", http_client=client) as (rd, wr, _):
                async with ClientSession(rd, wr) as session:
                    await session.initialize()
                    tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                    self.assertFalse(tools["taskcarry_submit_draft"].annotations.readOnlyHint)
                    self.assertNotIn("taskcarry_worker_binding", tools)

                    async def call(name, **args):
                        result = await session.call_tool(name, args)
                        self.assertFalse(result.isError, result.content[0].text if result.isError else "")
                        return result.structuredContent or json.loads(result.content[0].text)

                    info = await call("taskcarry_assignment")
                    self.assertEqual([src["reference_id"] for src in info["sources"]], ["visitor-guide"])
                    org = await call("taskcarry_project_overview")
                    self.assertEqual([r["role"] for r in org["workstreams"]], ["Editor", "Studio", "Visitor desk"])
                    self.assertIsNone(org["workstreams"][-1]["state"])
                    self.assertTrue(all(set(r) == {"role", "responsibility", "source", "state"} for r in org["workstreams"]))
                    self.assertNotIn(self.other.title, json.dumps(org, ensure_ascii=False))
                    from taskcarry.core import Core
                    Core(self.invite.control).task("prepare-guide", "Prepare the guide", "studio", state="paused")
                    changed = await call("taskcarry_project_overview")
                    self.assertEqual(changed["workstreams"][1]["state"], "paused")
                    self.assertTrue((await session.call_tool("taskcarry_read_source",
                                        {"reference_id": self.other.reference_id})).isError)
                    self.assertEqual((await call("taskcarry_submission_status"))["revision"], 0)
                    draft = "# 导览手册\r\n\r\nFirst take: " + self.marker + "。\n"
                    args = dict(text=draft, expected_revision=0, task_version=info["task_version"], display_title="访客导览手册")
                    receipt = await call("taskcarry_submit_draft", **args)
                    self.assertEqual(receipt, await call("taskcarry_submit_draft", **args))
                    self.assertFalse(receipt["business_accepted"])
                    gate = invoke(self.invite.control, "worker_brief", {"section": "handbacks", "pending_only": True})
                    self.assertEqual(gate["total"], 1)
                    handback = gate["items"][0]
                    stored = invoke(self.invite.control, "source_share", {"mode": "get", "reference_id": receipt["reference"]["reference_id"]})
                    self.assertEqual("访客导览手册", stored["display_title"])
                    self.assertEqual(handback["binding_id"], self.invite.binding_id)
                    self.assertEqual(handback["sources"], [receipt["reference"]])
                    original = invoke(self.invite.control, "source_read", {"reference": handback["sources"][0]})
                    self.assertEqual(original["text"].encode(), draft.encode())
                    self.assertEqual(receipt["reference"]["content_sha256"], hashlib.sha256(draft.encode()).hexdigest())
                    decision = {"contract_version": 1, "project_id": self.invite.project_id, "revision": 1,
                        "disposition_id": "fix-wording", "actor_binding_id": "local-governor",
                        "handback_id": receipt["handback_id"], "handback_revision": 1, "verdict": "needs_revision",
                        "summary": "Please name both versions.", "sources": handback["sources"]}
                    execute(self.invite.control, "worker_disposition", {"record": decision, "expected_revision": 0})
                    status = await call("taskcarry_submission_status")
                    self.assertEqual(status["last_review"]["summary"], decision["summary"])
                    self.assertEqual(status["last_review"]["handback_revision"], 1)
                    stale = {**args, "text": draft + "revision 2"}
                    self.assertTrue((await session.call_tool("taskcarry_submit_draft", stale)).isError)
                    updated = await call("taskcarry_submit_draft", **{**stale, "expected_revision": 1})
                    self.assertEqual(updated["revision"], 2)
                    self.assertEqual(receipt["reference"]["reference_id"], updated["reference"]["reference_id"])
                    self.assertEqual(invoke(self.invite.control, "source_read", {"reference": receipt["reference"]})["text"], draft)


@unittest.skipUnless(os.environ.get("TASKCARRY_TEST_CHROME"), "Set TASKCARRY_TEST_CHROME for the Chromium and Node.js 22+ test")
class BrowserRelayTest(HttpFixture):
    """A normal browser form, a registered redirect relay, and a third application origin."""

    def make_app(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Thread

        self.callback = None
        self.form_blocked = False
        test = self

        class Relay(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urlsplit(self.path)
                if url.path == "/callback":
                    params = parse_qs(url.query)
                    test.callback = params["code"][0], params["state"][0]
                    self.send_response(302)
                    self.send_header("Location", f"http://localhost:{self.server.server_port}/finished")
                elif url.path == "/finished":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b'<p id="relay-completed">Synthetic application opened</p>')
                    return
                else:
                    self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        relay = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
        relay_thread = Thread(target=relay.serve_forever, daemon=True)
        relay_thread.start()
        self.addCleanup(relay.server_close)
        self.addCleanup(relay_thread.join)
        self.addCleanup(relay.shutdown)
        self.redirect = f"http://127.0.0.1:{relay.server_port}/callback"
        return super().make_app()

    async def test_browser_returns_through_relay_and_exchanges_code(self):
        profile = tempfile.TemporaryDirectory(dir=ROOT / "validation" / "local", ignore_cleanup_errors=True)
        self.addCleanup(profile.cleanup)

        async def approve(url):
            browser = subprocess.Popen(
                [os.environ["TASKCARRY_TEST_CHROME"], "--headless=new", "--no-first-run", "--no-proxy-server",
                 "--disable-extensions", "--disable-background-networking", "--remote-debugging-port=0",
                 "--host-resolver-rules=MAP localhost 127.0.0.1, EXCLUDE 127.0.0.1, MAP * ~NOTFOUND", "--user-data-dir=" + profile.name,
                 "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            try:
                probe = await asyncio.to_thread(subprocess.run,
                    ["node", str(ROOT / "tests" / "https_consent_browser.mjs")], capture_output=True, text=True,
                    input=json.dumps({"profile": profile.name, "authorization": url, "owner": self.code}), timeout=25)
                self.assertEqual(0, probe.returncode, probe.stderr)
                self.form_blocked = probe.stdout.strip() == "form-policy-blocked"
                self.assertFalse(self.form_blocked, "Form policy blocked the relay's onward navigation")
                self.assertEqual("arrived", probe.stdout.strip())
                self.assertIsNotNone(self.callback)
            finally:
                try:
                    await asyncio.to_thread(browser.wait, timeout=3)
                except subprocess.TimeoutExpired:
                    browser.terminate()
                    await asyncio.to_thread(browser.wait, timeout=6)

        async def callback():
            return self.callback

        metadata = OAuthClientMetadata(redirect_uris=[self.redirect], token_endpoint_auth_method="none",
                                       scope=self.invite.oauth_scope)
        auth = OAuthClientProvider(self.origin + "/mcp", metadata, self.storage, approve, callback)
        async with httpx.AsyncClient(trust_env=False, auth=auth) as client:
            async with streamable_http_client(self.origin + "/mcp", http_client=client) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    receipt = await session.call_tool("taskcarry_assignment", {})
                    self.assertFalse(receipt.isError)
        self.assertTrue(self.storage.tokens.access_token)


if __name__ == "__main__":
    unittest.main()
