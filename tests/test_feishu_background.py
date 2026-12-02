"""Project-scoped, opt-in share notifications, using only synthetic work and recipients."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
import threading
import time
from unittest import skipUnless
from unittest.mock import Mock, patch

from examples.feishu_notifications.project_watch import ProjectWatch
from examples.feishu_notifications.display import names_path
from examples.feishu_notifications.subscription import publications
from examples.feishu_notifications import windows_agent
from examples.feishu_notifications.windows_secret import transform
from taskcarry.worker_channel import Caller
from tests.test_worker_channel import WorkerFixture, ROOT


class BackgroundNotifications(WorkerFixture):
    def setUp(self):
        super().setUp()
        self.directory = self.root / "listener"
        self.directory.mkdir()
        self.watch = ProjectWatch(self.directory / "subscription.sqlite3")

    def test_thread_task_and_exact_artifact_revision_are_readable_without_the_body(self):
        self.bind("author", "copy", self.a, display_name="导览设计对话")
        self.watch.enable(self.project, self.pid, b"sealed")
        names = {"project_id": self.pid, "use_task_titles": True}
        names_path(self.directory, b"sealed").write_text(json.dumps(names), encoding="utf-8")
        path = self.a / "sign.png"
        path.write_bytes(b"synthetic artwork")
        for revision, title in enumerate(("入口指示牌草图", "入口指示牌带尺寸校样"), start=1):
            self.execute("source_share", {"task_id": "copy", "workspace_id": "author", "path": "sign.png",
                "reference_id": "sign", "visibility": "project", "expected_revision": revision - 1,
                "media_type": "image/png", "display_title": title}, self.author)
        self.watch.collect(self.project)
        send = Mock(return_value={"state": "accepted"})
        for title in ("入口指示牌草图", "入口指示牌带尺寸校样"):
            self.watch.transmit_one(self.project, self.watch.settings()["generation"], send)
            lines = send.call_args.args[0].splitlines()
            self.assertIn("导览设计对话", lines[0])
            self.assertIn(f"《{title}》", lines[0])
            self.assertEqual("任务 · Synthetic README", lines[1])
            self.assertIn("sign · 第 ", lines[-1])
        self.assertEqual(2, send.call_count)

    def test_group_aliases_and_legacy_headings_are_scoped_to_recipient_and_revision(self):
        self.watch.enable(self.project, self.pid, b"first group")
        names = {"project_id": self.pid, "workers": {"author": "展览文案对话"}, "use_document_titles": True,
                 "sources": {"guide": {"task": "准备访客导览"}}}
        names_path(self.directory, b"first group").write_text(json.dumps(names), encoding="utf-8")
        with patch("taskcarry.worker_channel.WorkerChannel.record_project_shares"):
            self.share("# 访客导览初稿\n这段正文留在工作台。", name="guide")
            self.share("# 修订后的参观路线\n这段正文留在工作台。", name="guide", revision=2)
        self.share("这段正文留在工作台。\n# 稿内的小节", name="notes")
        self.share("# 跳转 https://example.invalid/private\n这段正文留在工作台。", name="links")
        self.share("    # 代码块里的文字", name="example")
        self.watch.collect(self.project)
        send = Mock(return_value={"state": "accepted"})
        for _ in range(5):
            self.watch.transmit_one(self.project, self.watch.settings()["generation"], send)
        texts = [call.args[0] for call in send.call_args_list]
        self.assertIn("展览文案对话 共享了《访客导览初稿》\n任务 · 准备访客导览", texts[0])
        self.assertIn("更新了《修订后的参观路线》", texts[1])
        for forbidden in ("这段正文", "稿内的小节", "example.invalid", "代码块里的文字"):
            self.assertNotIn(forbidden, "\n".join(texts))
        self.watch.enable(self.project, self.pid, b"replacement group", replace=True)
        self.share("# 另群未授权的标题", name="guide", revision=3)
        self.watch.collect(self.project)
        self.watch.transmit_one(self.project, self.watch.settings()["generation"], send)
        for forbidden in ("展览文案对话", "准备访客导览", "另群未授权"):
            self.assertNotIn(forbidden, send.call_args.args[0])

    def test_enable_and_pause_start_now_but_process_restart_keeps_cursor(self):
        self.share(name="before")
        self.watch.enable(self.project, self.pid, b"sealed")
        self.share(name="while-enabled")
        self.watch.collect(self.project)
        restarted = ProjectWatch(self.watch.database)
        send = Mock(return_value={"state": "accepted", "provider_code": 0})
        restarted.transmit_one(self.project, restarted.settings()["generation"], send)
        self.assertIn("while-enabled", send.call_args.args[0])
        restarted.disable()
        self.share(name="while-paused")
        restarted.enable(self.project, self.pid, b"sealed")
        restarted.collect(self.project)
        self.assertEqual({"accepted": 1}, restarted.counts())
        self.assertGreater(restarted.last_success(), 0)
        self.assertIsNone(restarted.transmit_one(self.project, restarted.settings()["generation"], self.fail))

    def test_slow_recipient_does_not_hold_project_or_subscription_locks(self):
        self.watch.enable(self.project, self.pid, b"sealed")
        self.share(name="first")
        self.watch.collect(self.project)
        entered = threading.Event()
        released = threading.Event()
        def delayed(_):
            entered.set()
            time.sleep(10.1)
            released.set()
            return {"state": "unknown"}
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(self.watch.transmit_one, self.project, self.watch.settings()["generation"], delayed)
            self.assertTrue(entered.wait(3))
            second = self.share(name="second")
            self.assertTrue(self.call("source_read", {"reference": second}, self.designer)["complete"])
            self.watch.collect(self.project)
            self.assertFalse(released.is_set())
            self.assertEqual("unknown", pending.result(timeout=13))
        send = Mock(return_value={"state": "accepted", "provider_code": 0})
        self.watch.transmit_one(self.project, self.watch.settings()["generation"], send)
        self.assertIn("second", send.call_args.args[0])
        self.assertEqual({"unknown": 1, "accepted": 1}, self.watch.counts())

    def test_atomic_batch_crossing_a_page_boundary_sends_one_message(self):
        self.core.task("signs", "Visitor signs", "author")
        binding = self.core.store.get("worker_bindings", "author")
        binding["assignments"].append({**binding["assignments"][0], "task_id": "signs"})
        self.execute("worker_binding", {"record": {**binding, "revision": 2}, "expected_revision": 1})
        self.watch.enable(self.project, self.pid, b"sealed")
        position = self.watch.settings()["position"]
        files = []
        for name in ("leaf", "sky", "private"):
            (self.a / (name + ".svg")).write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")
            files.append({"reference_id": name, "workspace_id": "author", "task_id": "signs" if name == "sky" else "copy",
                          "display_title": name + " artwork", "path": name + ".svg", "media_type": "image/svg+xml",
                          "visibility": "self" if name == "private" else "project", "expected_revision": 0})
        self.execute("source_share_set", {"files": files}, self.author)
        end, groups = publications(self.project, self.pid, position, window=1)
        self.assertEqual([["leaf", "sky"]], [[r["reference_id"] for r in g["refs"]] for g in groups])
        self.assertEqual([], publications(self.project, self.pid, end, window=1)[1])
        self.watch.collect(self.project)
        send = Mock(return_value={"state": "accepted", "provider_code": 0})
        self.watch.transmit_one(self.project, self.watch.settings()["generation"], send)
        self.assertIn("leaf", send.call_args.args[0])
        self.assertIn("sky", send.call_args.args[0])
        self.assertIn("共享了 2 份资料", send.call_args.args[0])
        self.assertIn("《leaf artwork》", send.call_args.args[0])
        self.assertIn("《sky artwork》", send.call_args.args[0])
        self.assertIn("任务 · signs\n• 《sky artwork》", send.call_args.args[0])
        self.assertNotIn("private", send.call_args.args[0])
        self.assertEqual({"accepted": 1}, self.watch.counts())

    def review_files(self, names):
        files = []
        for name in names:
            path = name + ".md"
            (self.a / path).write_text("Synthetic round material", encoding="utf-8")
            files.append({"reference_id": name, "task_id": "copy", "workspace_id": "author", "path": path,
                          "display_title": name.title(), "visibility": "project", "expected_revision": 0})
        return files

    def test_legacy_governance_receipt_delivers_one_digest_and_does_not_repeat_after_restart(self):
        self.bind("author", "copy", self.a, role="governor", display_name="展览管家")
        governor = Caller("author", "governor", self.pid)
        self.watch.enable(self.project, self.pid, b"sealed")
        position = self.watch.settings()["position"]
        names = ["overview", "rules", "map", "workbench", "minutes"]
        files = self.review_files(names + ["scratch"])
        files[-1]["visibility"] = "self"
        with patch("taskcarry.worker_channel.WorkerChannel.record_project_shares"):
            self.execute("source_share_set", {"files": files}, governor)
        end, groups = publications(self.project, self.pid, position, window=1)
        self.assertEqual(["completed_source_share_set"], [g["event_kind"] for g in groups])
        self.assertEqual(names, [r["reference_id"] for r in groups[0]["refs"]])
        self.assertEqual([], publications(self.project, self.pid, end, window=1)[1])
        self.watch.collect(self.project)
        send = Mock(return_value={"state": "accepted"})
        reopened = ProjectWatch(self.watch.database)
        generation = reopened.settings()["generation"]
        self.assertEqual("accepted", reopened.transmit_one(self.project, generation, send))
        self.assertIn("展览管家｜本轮治理更新（5 份资料）", send.call_args.args[0])
        for name in names:
            self.assertIn(f"《{name.title()}》", send.call_args.args[0])
        self.assertNotIn("scratch", send.call_args.args[0].lower())
        reopened.collect(self.project)
        self.assertIsNone(reopened.transmit_one(self.project, generation, send))
        self.assertEqual(1, send.call_count)

    def test_adjacent_legacy_rounds_and_independent_shares_keep_distinct_notices(self):
        self.watch.enable(self.project, self.pid, b"sealed")
        position = self.watch.settings()["position"]
        with patch("taskcarry.worker_channel.WorkerChannel.record_project_shares"):
            for names in (["agenda", "board"], ["notes", "signs"]):
                self.execute("source_share_set", {"files": self.review_files(names)}, self.author)
            # Preparing a set does not publish it. These two files were shared independently.
            separate = self.review_files(["proof", "cover"])
            self.call("source_share_set", {"mode": "plan", "files": separate}, self.author)
            for file in separate:
                self.execute("source_share", file, self.author)
            (self.b / "poster.md").write_text("Synthetic design", encoding="utf-8")
            self.execute("source_share", {**separate[-1], "reference_id": "poster", "workspace_id": "designer",
                "task_id": "art", "path": "poster.md"}, self.designer)
        def read_page(after, window):
            end, groups = publications(self.project, self.pid, after, window=window)
            return end, [[r["reference_id"] for r in g["refs"]] for g in groups]
        expected = [["agenda", "board"], ["notes", "signs"], ["proof"], ["cover"], ["poster"]]
        self.assertEqual(expected, read_page(position, 128)[1])
        for group in expected:
            position, page = read_page(position, 1)
            self.assertEqual([group], page)
        self.assertEqual([], read_page(position, 1)[1])

    def test_revoked_queued_source_is_suppressed_and_stale_worker_cannot_send(self):
        self.watch.enable(self.project, self.pid, b"sealed")
        self.share()
        self.watch.collect(self.project)
        generation = self.watch.settings()["generation"]
        self.execute("source_share", {"reference_id": "draft", "revoke": True, "expected_revision": 1}, self.author)
        self.assertEqual("skipped", self.watch.transmit_one(self.project, generation, self.fail))
        self.watch.disable(forget=True)
        self.assertIsNone(self.watch.settings()["sealed"])
        self.assertIsNone(self.watch.transmit_one(self.project, generation, self.fail))

    @skipUnless(os.name == "nt", "Windows credential store and process locks")
    def test_two_windows_processes_one_listener_and_restart_with_saved_credentials(self):
        secret = "synthetic-offline-secret"
        data = json.dumps({"url": "offline-fixture", "secret": secret}).encode()
        sealed = transform(data, encrypt=True)
        self.assertNotIn(secret.encode(), sealed)
        self.watch.enable(self.project, self.pid, sealed)
        log_file = self.directory / "mock-group.jsonl"
        code = """import json,sys
from pathlib import Path
from examples.feishu_notifications.windows_agent import run
def offline(url, secret, text):
    assert url == 'offline-fixture' and secret == 'synthetic-offline-secret'
    with Path(sys.argv[3]).open('a', encoding='utf-8') as f:
        f.write(json.dumps(text,ensure_ascii=False) + chr(10))
    return {'state':'accepted','provider_code':0}
run(Path(sys.argv[1]),Path(sys.argv[2]),offline)
"""
        def launch():
            # A Windows venv redirector has a distinct PID from the actual
            # interpreter. Launch the base interpreter to exercise crash recovery.
            return subprocess.Popen([getattr(sys, "_base_executable", sys.executable), "-X", "utf8", "-c", code, str(self.project),
                                     str(self.directory), str(log_file)], cwd=ROOT,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        def until(test):
            start = time.monotonic()
            while not test():
                if time.monotonic() - start > 12:
                    self.fail("Synthetic background listener did not reach its expected state.")
                time.sleep(0.1)
        def stop(child):
            if child.poll() is None:
                child.terminate()
            child.wait(timeout=5)
        first = launch()
        self.addCleanup(stop, first)
        until(lambda: windows_agent.running_pid(self.directory) == first.pid)
        second = launch()
        self.addCleanup(stop, second)
        self.assertEqual(0, second.wait(timeout=5))
        self.share(name="live")
        until(lambda: self.watch.counts().get("accepted") == 1)
        stop(first)
        self.share(name="offline")
        resumed = launch()
        self.addCleanup(stop, resumed)
        until(lambda: self.watch.counts().get("accepted") == 2)
        self.watch.disable()
        self.assertEqual(0, resumed.wait(timeout=6))
        self.assertIsNone(windows_agent.running_pid(self.directory))
        lines = log_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(2, len(lines))
        self.assertIn("live", lines[0])
        self.assertIn("offline", lines[1])

    @skipUnless(os.name == "nt", "Windows background launch")
    def test_actual_login_command_runs_detached_and_can_be_stopped(self):
        with patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "profile")}):
            directory = windows_agent.local_dir(self.project)
            directory.mkdir(parents=True)
            watch = ProjectWatch(directory / "subscription.sqlite3")
            payload = json.dumps({"url": "unused", "secret": "synthetic"}).encode()
            watch.enable(self.project, self.pid, transform(payload, encrypt=True))
            try:
                pid = windows_agent.start(self.project, directory)
                self.assertGreater(pid, 0)
                self.assertEqual(pid, windows_agent.start(self.project, directory))
                self.assertEqual(pid, windows_agent.running_pid(directory))
                from io import StringIO
                with patch("sys.stdout", new_callable=StringIO) as output:
                    windows_agent.show(directory)
                self.assertIn(str(pid), output.getvalue())
                self.assertNotIn("unused", output.getvalue())
                self.assertNotIn("synthetic", output.getvalue())
            finally:
                watch.disable()
                deadline = time.monotonic() + 7
                while windows_agent.running_pid(directory) is not None and time.monotonic() < deadline:
                    time.sleep(0.1)
            self.assertIsNone(windows_agent.running_pid(directory))
