"""The local board reads original project records and owns only local settings."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import base64
import hashlib
import http.client
import json
import os
from importlib import resources
import sqlite3
import subprocess
import threading
import unittest
from unittest.mock import patch

from examples.local_board.drone_demo import create_demo
from taskcarry.board import BoardServer, _https_routes, launch, routes_status
from taskcarry.board_data import BoardData, PREVIEW_LIMIT
from taskcarry.feishu import windows_agent
from taskcarry.feishu.project_watch import ProjectWatch
from taskcarry.store import GovernanceError
from tests.test_worker_channel import WorkerFixture


def stored_state(store):
    with store._connect(readonly=True) as db:
        return (db.execute("SELECT * FROM records ORDER BY collection,key").fetchall(),
                db.execute("SELECT * FROM events ORDER BY sequence").fetchall())


@contextmanager
def running_board(project, settings_enabled=False):
    with BoardServer(project, settings_enabled=settings_enabled) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(3)


def request(server, route, *, body=None, key=True, origin=None):
    headers = {}
    if key:
        headers["X-TaskCarry-Board"] = server.key
    if origin:
        headers["Origin"] = origin
    method = "GET"
    if body is not None:
        method = "POST"
        headers["Content-Type"] = "application/json"
    conn = http.client.HTTPConnection(*server.server_address, timeout=3)
    try:
        conn.request(method, route, body=None if body is None else json.dumps(body), headers=headers)
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


class LocalBoardTests(WorkerFixture):
    def test_member_cards_use_registered_role_and_project_across_task_changes(self):
        name = "R12 · 合成项目评审：最终读回"
        self.bind("author", "copy", self.a, display_name=name)
        self.core.task("copy", name)
        board = BoardData(self.project)
        for title in (name, "A different assignment title"):
            self.core.task("copy", title)
            before = stored_state(self.core.store)
            brief = board.brief()
            members = {item["binding_id"]: item for item in brief["members"]["items"]}
            self.assertEqual(brief["project"], "Synthetic glider project")
            self.assertEqual(members["author"]["role_label"], name)
            self.assertEqual(members["author"]["task_titles"], [title])
            self.assertEqual(members["designer"]["role_label"], "designer")
            self.assertEqual(board.brief("members")["items"], brief["members"]["items"])
            self.assertEqual(before, stored_state(self.core.store))

    def test_legacy_role_labels_require_one_visible_workline_and_one_matching_member(self):
        self.bind("r12-reviewer", "copy", self.a)
        ref = self.share("Synthetic role definitions.", "role-definitions")

        def line(key, owner, title):
            return dict(id=key, kind="workline", owner=owner, title=title,
                        summary="Synthetic team role.", sources=[ref])

        entries = [line("review", "R12", "R12 · Copy reviewer"),
                   line("art", "designer", "A task about artwork")]
        self.execute("overview_publish", {"expected_revision": 0, "entries": entries})
        board = BoardData(self.project)

        def labels():
            return {m["binding_id"]: m["role_label"] for m in board.brief("members")["items"]}

        self.assertEqual(labels()["r12-reviewer"], "R12 · Copy reviewer")
        self.assertEqual(labels()["designer"], "designer")
        self.bind("r12-second", "art", self.b)
        self.assertEqual(labels()["r12-reviewer"], "r12-reviewer")
        self.assertEqual(labels()["r12-second"], "r12-second")
        entries.extend([line("first", "author", "author · First role"), line("other", "author", "author · Other role"),
                        line("exact", "designer", "designer · Art coordinator")])
        self.execute("overview_publish", {"expected_revision": 1, "entries": entries})
        self.assertEqual(labels()["author"], "author")
        self.assertEqual(labels()["designer"], "designer · Art coordinator")
        self.execute("source_share", {"reference_id": "role-definitions", "expected_revision": 1,
                                     "revoke": True}, self.author)
        self.assertEqual(labels()["designer"], "designer")

    def test_browsing_allows_worker_updates_and_releases_read_snapshots(self):
        with running_board(self.project) as server, ThreadPoolExecutor(max_workers=1) as pool:
            ready, stop = threading.Event(), threading.Event()
            def browse():
                while not stop.is_set():
                    code, snapshot = request(server, "/api/board")
                    self.assertEqual(code, 200, snapshot)
                    ready.set()
            reader = pool.submit(browse)
            try:
                self.assertTrue(ready.wait(5))
                for revision in range(1, 21):
                    self.core.task("copy", f"Draft {revision}")
            finally:
                stop.set()
                reader.result(timeout=8)
            # An idle browser must leave the writer free to checkpoint the WAL.
            with closing(sqlite3.connect(self.core.store.path, timeout=0)) as writer:
                self.assertEqual(writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0], 0)
            code, latest = request(server, "/api/board")
            self.assertEqual(code, 200)
            self.assertIn("Draft 20", [task["title"] for task in latest["tasks"]["items"]])

    def test_guide_languages_render_the_same_four_tasks_and_five_submissions(self):
        zh, en = [BoardData(create_demo(self.root / language, language, review_set=True)).brief()
                  for language in ("zh", "en")]
        def task_states(board):
            return {task["task_id"]: task["state"] for task in board["tasks"]["items"]}

        def submissions(board):
            return {item["handback_id"]: (item["revision"], item["verdict"],
                    [(ref["reference_id"], ref["revision"]) for ref in item["sources"]])
                    for item in board["reviews"]["items"]}

        self.assertEqual(len(task_states(en)), 4)
        self.assertEqual(task_states(zh), task_states(en))
        self.assertEqual((len(submissions(en)), en["reviews"]["pending"]), (5, 2))
        self.assertEqual(submissions(zh), submissions(en))
        for task in en["tasks"]["items"]:
            self.assertTrue(task["title"])
            self.assertNotRegex(task["title"], r"[\u3400-\u9fff]")
        for source in en["sources"]["items"]:
            self.assertNotRegex(source["display_title"] + source["task_title"], r"[\u3400-\u9fff]")

    def test_board_serves_its_packaged_brand_mark_and_tab_icon(self):
        assets = resources.files("taskcarry").joinpath("board_assets")
        with running_board(self.project) as server:
            conn = http.client.HTTPConnection(*server.server_address, timeout=3)
            try:
                conn.request("GET", "/")
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                html = response.read().decode()
                for filename, mime in (("taskcarry-mark.svg", "image/svg+xml"),
                                       ("taskcarry-icon.ico", "image/vnd.microsoft.icon")):
                    with self.subTest(filename=filename):
                        self.assertIn('"' + filename + '"', html)
                        conn.request("GET", "/" + filename)
                        response = conn.getresponse()
                        self.assertEqual((response.status, response.getheader("Content-Type")), (200, mime))
                        self.assertEqual(response.read(), assets.joinpath(filename).read_bytes())
            finally:
                conn.close()

    def test_each_file_retains_its_own_task_beyond_the_first_task_page(self):
        project = create_demo(self.root / "links")
        board = BoardData(project)
        for index in range(15):
            board.channel.core.task(f"aa-{index:02d}", f"Synthetic task {index}")
        before = stored_state(board.store)
        brief = board.brief()
        self.assertNotIn("viewer-status", [task["task_id"] for task in brief["tasks"]["items"]])
        tasks = {task["task_id"]: task["title"] for page in range(2)
                 for task in board.brief("tasks", page, brief["stamp"])["items"]}
        review = brief["reviews"]["items"][0]
        self.assertEqual(len({item["task_id"] for item in review["sources"]}), 3)
        for item in [*review["sources"], *brief["sources"]["items"],
                     *(item for group in brief["recent"] for item in group["items"])]:
            self.assertEqual(item["task_title"], tasks[item["task_id"]])
        for worker in brief["members"]["items"]:
            self.assertEqual(worker["task_titles"], [tasks[key] for key in worker["tasks"]])
        item = review["sources"][0]
        ref = {key: item[key] for key in ("reference_id", "revision", "content_sha256")}
        self.assertEqual(board.preview(ref)["task_title"], tasks[item["task_id"]])
        self.assertEqual(board.history(ref, 0, brief["stamp"])["items"][0]["task_title"], tasks[item["task_id"]])
        self.assertEqual(before, stored_state(board.store))

    def test_route_checks_separate_private_public_empty_and_unavailable(self):
        self.assertEqual(_https_routes({}), {"state": "checked", "serve": False, "funnel": False})
        site = {"Handlers": {"/": {"Text": "Synthetic endpoint"}}}
        private = {"TCP": {"443": {"HTTPS": True}}, "Web": {"node.example:443": site}}
        public = {"TCP": {"8443": {"HTTPS": True}}, "Web": {"node.example:8443": site},
                  "AllowFunnel": {"node.example:8443": True}}
        self.assertEqual(_https_routes({**private, "Foreground": {"test": public}}),
                         {"state": "checked", "serve": True, "funnel": True})
        self.assertEqual(_https_routes(public), {"state": "checked", "serve": False, "funnel": True})
        self.assertEqual(_https_routes({"Web": {"node.example:443": site}}), {"state": "unknown"})
        self.assertFalse(_https_routes({**private, "TCP": {"443": {"HTTP": True}}})["serve"])
        with patch.dict(os.environ, {"ProgramFiles": str(self.root)}), patch("taskcarry.board.shutil.which") as which:
            which.return_value = None
            self.assertEqual(routes_status()["state"], "unavailable")
            which.return_value = "synthetic-tailscale"
            with patch("taskcarry.board.subprocess.run", side_effect=subprocess.TimeoutExpired("test", 4)):
                self.assertEqual(routes_status()["state"], "timeout")
            with patch("taskcarry.board.subprocess.run", side_effect=OSError):
                self.assertEqual(routes_status()["state"], "unknown")

    def test_standby_cannot_manage_the_real_reminder_even_from_an_enabled_launcher(self):
        cfg = self.core.store.get("config", "project")
        self.core.store.put("config", "project", {**cfg, "recovery_writer_state": "standby"})
        with running_board(self.project, settings_enabled=True) as server, patch("taskcarry.board.change_reminders") as update:
            self.assertFalse(request(server, "/api/board")[1]["settings_enabled"])
            self.assertEqual(request(server, "/api/reminders", body={"action": "forget"}, origin=server.origin)[0], 403)
            update.assert_not_called()

    def test_same_revision_receipt_real_source_and_no_project_writes(self):
        board = BoardData(create_demo(self.root / "demo"))
        before = stored_state(board.store)
        data = board.brief()
        self.assertEqual([data[key]["total"] for key in ("tasks", "members", "sources")], [3, 3, 3])
        self.assertEqual(data["reviews"]["pending"], 1)
        handback = data["reviews"]["items"][0]
        self.assertEqual(handback["revision"], 2)
        self.assertIsNone(handback["verdict"])
        self.assertEqual(handback["previous"], {"handback_revision": 1, "verdict": "received"})
        source = data["sources"]["items"][0]
        self.assertEqual((source["reference_id"], source["revision"]), ("viewer-status", 2))
        ref = {k: source[k] for k in ("reference_id", "revision", "content_sha256")}
        preview = board.preview(ref)
        self.assertIn("障碍情况未知", preview["text"])
        self.assertEqual(hashlib.sha256(preview["text"].encode()).hexdigest(), ref["content_sha256"])
        note = data["experience"]["items"][0]
        self.assertTrue(note["review_needed"])
        self.assertEqual((note["basis"][0]["revision"], note["basis"][0]["current_revision"]), (1, 2))
        self.assertEqual(before, stored_state(board.store))

    def test_scope_on_both_revisions_and_pending_counts(self):
        board = BoardData(self.project)
        old = self.share(name="note", visibility="self")
        current = self.share("shared text", name="note", revision=2)
        self.execute("worker_handback", {"record": self.handback(current), "expected_revision": 0}, self.author)
        self.assertEqual(board.brief()["reviews"]["pending"], 1)
        with self.assertRaises(GovernanceError):
            board.preview(old)
        self.share("private new work", name="note", revision=3, visibility="self")
        with self.assertRaises(GovernanceError):
            board.preview(current)
        now = board.brief()
        self.assertEqual((now["reviews"]["total"], now["sources"]["total"]), (0, 0))
        self.assertNotIn("private new work", json.dumps(now))

    def test_unicode_paging_corruption_and_non_text(self):
        board = BoardData(self.project)
        content = "文" * 23000
        ref = self.share(content)
        page = board.preview(ref)
        seen = page["text"]
        while page["next"] is not None:
            page = board.preview(ref, page["next"])
            seen += page["text"]
        self.assertTrue(page["limited"])
        self.assertTrue(content.startswith(seen))
        self.assertTrue(PREVIEW_LIMIT - 4 <= len(seen.encode()) <= PREVIEW_LIMIT)
        obj = board.store.directory / "objects" / ref["content_sha256"]
        obj.write_bytes(b"x" * len(content.encode()))
        with self.assertRaises(GovernanceError):
            board.preview(ref)
        image = self.share(b"binary bytes", name="image", media="image/png")
        self.assertIsNone(board.preview(image)["text"])

    def test_changed_page_and_unavailable_index_keep_states_explicit(self):
        board = BoardData(self.project)
        old = board.brief()
        self.assertFalse(old["experience"]["available"])
        self.core.task("new", "Additional work", "author")
        with self.assertRaises(GovernanceError) as caught:
            board.brief("tasks", 1, old["stamp"])
        self.assertEqual(caught.exception.code, "BOARD_CHANGED")
        with patch("taskcarry.board_data.experience_storage.ready",
                   side_effect=GovernanceError("EXPERIENCE_INDEX_INCOMPLETE", "Rebuild needed")):
            result = board.brief()
        self.assertFalse(result["experience"]["available"])
        self.assertEqual(result["tasks"]["total"], 3)

    def test_multi_source_followup_and_per_revision_receipts(self):
        board = BoardData(self.project)
        first = self.share("Original", name="proposal")
        notes = self.share(name="review-notes")
        def deliver(refs, revision):
            record = {**self.handback(refs[0], revision), "sources": refs}
            self.execute("worker_handback", {"record": record, "expected_revision": revision - 1}, self.author)
        def receive(ref, revision):
            self.execute("worker_disposition", {"expected_revision": revision - 1, "record": {
                **self.base(revision), "disposition_id": "scoped-decision", "actor_binding_id": "local-governor",
                "handback_id": "copy-v1", "handback_revision": revision, "verdict": "received",
                "summary": "Internal receipt", "sources": [ref]}})
        deliver([first], 1)
        receive(first, 1)
        second = self.share("Second", name="proposal", revision=2)
        deliver([second, notes], 2)
        latest = self.share("Latest", name="proposal", revision=3)
        data = board.brief()
        self.assertEqual(len(data["reviews"]["items"][0]["sources"]), 2)
        self.assertEqual(board.preview(second)["current"]["content_sha256"], latest["content_sha256"])
        self.assertEqual(board.brief("reviews", 0, data["stamp"], state="open")["total"], 1)
        def states():
            history = board.history(latest, 0, board.brief()["stamp"])["items"]
            return [(x["revision"], [r["verdict"] for r in x["receipts"]]) for x in history]
        self.assertEqual(states(), [(3, []), (2, [None]), (1, ["received"])])
        receive(second, 2)
        self.assertEqual(states(), [(3, []), (2, ["received"]), (1, ["received"])])
        with self.assertRaises(GovernanceError):
            board.history(latest, 1, data["stamp"])
        self.share("Withheld", name="review-notes", revision=2, visibility="self")
        self.assertEqual(states(), [(3, []), (2, []), (1, [])])

    def test_search_across_pages_legacy_events_and_atomic_groups(self):
        board = BoardData(self.project)
        self.share("# 单机操作说明\n\nBody", name="find-me-beyond-page")
        for idx in range(13):
            self.share(name="item-" + str(idx))
        private = self.share(name="hidden-source", visibility="self")
        files = []
        for name in ("art-one", "art-two"):
            (self.a / name).write_text(name, encoding="utf-8")
            files.append({"reference_id": name, "task_id": "copy", "workspace_id": "author", "path": name,
                          "expected_revision": 0, "visibility": "project", "media_type": "text/plain"})
        plan = self.call("source_share_set", {"mode": "plan", "files": files}, self.author)
        self.call("source_share_set", {"mode": "execute", "plan_id": plan["plan_id"]}, self.author)
        with patch("taskcarry.worker_channel.WorkerChannel.record_project_shares"):
            legacy = self.share("Legacy publisher", name="just-now")
        before = stored_state(board.store)
        data = board.brief()
        self.assertEqual(data["recent"][0]["items"][0]["reference_id"], legacy["reference_id"])
        self.assertEqual([s["reference_id"] for s in data["recent"][1]["items"]], ["art-one", "art-two"])
        self.assertEqual(data["sources"]["items"][0]["reference_id"], legacy["reference_id"])
        self.assertNotIn("find-me-beyond-page", [r["reference_id"] for r in data["sources"]["items"]])
        self.assertEqual(board.brief("sources", 0, data["stamp"], query="FIND-ME", owner="author")["total"], 1)
        self.assertEqual(board.brief("sources", 0, data["stamp"], query="单机操作")["items"][0]["display_title"],
                         "单机操作说明")
        self.assertEqual(board.brief("sources", 0, data["stamp"], query="find-me", owner="designer")["total"], 0)
        self.assertNotIn(private["reference_id"], json.dumps(data))
        self.assertEqual(before, stored_state(board.store))

    def test_raster_preview_and_english_sample(self):
        board = BoardData(self.project)
        payload = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aV1kAAAAASUVORK5CYII=")
        ref = self.share(payload, name="pixel", media="image/png")
        image = board.preview(ref)
        self.assertEqual((image["width"], image["height"], base64.b64decode(image["image"])), (1, 1, payload))
        self.share(payload, name="pixel", media="image/png", revision=2, visibility="self")
        with self.assertRaises(GovernanceError):
            board.preview(ref)
        demo = BoardData(create_demo(self.root / "english", "en"))
        view = demo.brief()
        self.assertEqual(view["project"], "Vision Drone Demo")
        self.assertTrue(view["reviews"]["items"][0]["summary"].isascii())

    def test_only_authorized_local_view_changes_its_own_settings(self):
        before = stored_state(self.core.store)
        with running_board(self.project) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            code, denial = request(server, "/api/board", key=False)
            self.assertEqual((code, denial), (403, {"error": "access"}))
            code, data = request(server, "/api/board")
            self.assertEqual(code, 200)
            self.assertFalse(data["settings_enabled"])
            self.assertEqual(request(server, "/api/reminders", body={"action": "pause"}, origin=server.origin)[0], 403)
        with running_board(self.project, settings_enabled=True) as server, patch("taskcarry.board.change_reminders",
                return_value={"enabled": False}) as switch:
            code, _ = request(server, "/api/reminders", body={"action": "pause"})
            self.assertEqual(code, 403)
            switch.assert_not_called()
            code, receipt = request(server, "/api/reminders", body={"action": "pause"}, origin=server.origin)
            self.assertEqual((code, receipt), (200, {"enabled": False}))
            switch.assert_called_once()
            self.assertEqual(request(server, "/api/close", body={}, origin=server.origin)[1], {"closed": True})
            self.assertEqual(switch.call_count, 1)
        self.assertEqual(before, stored_state(self.core.store))

    @unittest.skipUnless(os.name == "nt", "Uses Windows per-user credential protection")
    def test_enabled_recipient_reuse_database_survives_pause_and_board_exit(self):
        group = "https://open.feishu.cn/open-apis/bot/v2/hook/" + "synthetic-group"
        secret = "synthetic-signing-key"
        registrations = set()
        def login(control, enabled):
            key = windows_agent.local_dir(control)
            if enabled:
                registrations.add(key)
            else:
                registrations.discard(key)
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "profile")}), \
                patch.object(windows_agent, "login_start", side_effect=login), \
                patch.object(windows_agent, "login_registered", side_effect=lambda key: key in registrations), \
                patch.object(windows_agent, "start"):
            def switch(action, url="", key=""):
                return windows_agent.change_reminders(self.project, action, url, key)
            state = switch("enable", group, secret)
            self.assertTrue(state["enabled"] and state["login_start"])
            watch = ProjectWatch(windows_agent.local_dir(self.project) / "subscription.sqlite3")
            generation = watch.settings()["generation"]
            self.share(name="shared-before-reopening")
            switch("enable", group, secret)
            self.assertEqual(watch.settings()["generation"], generation)
            with running_board(self.project) as server:
                request(server, "/api/close", body={}, origin=server.origin)
            self.assertTrue(windows_agent.reminder_status(self.project)["enabled"])
            watch.collect(self.project)
            sent = []
            def deliver(message):
                sent.append(message)
                return {"state": "accepted"}
            watch.transmit_one(self.project, generation, deliver)
            self.assertEqual(len(sent), 1)
            paused = switch("pause")
            self.assertTrue(paused["configured"] and not paused["enabled"] and not paused["login_start"])
            self.share(name="while-paused")
            with running_board(self.project) as server:
                self.assertFalse(request(server, "/api/reminders")[1]["enabled"])
            resumed = switch("resume")
            self.assertTrue(resumed["enabled"] and resumed["login_start"])
            watch.collect(self.project)
            self.assertIsNone(watch.transmit_one(self.project, watch.settings()["generation"], deliver))
            changed = switch("enable", group, secret + "-new")
            self.assertNotIn(secret, json.dumps(changed))
            self.assertTrue(changed["configured"])
            cleared = switch("forget")
            self.assertFalse(cleared["enabled"] or cleared["configured"] or cleared["login_start"])

    def test_desktop_entry_pins_same_project_and_view_only_option(self):
        with patch("taskcarry.board.serve", return_value=0) as serve:
            self.assertEqual(launch([str(self.project), "--view-only"]), 0)
            serve.assert_called_once_with(self.project, open_browser=True, settings_enabled=False)


if __name__ == "__main__":
    unittest.main()
