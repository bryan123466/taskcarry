"""Observable selection and independent delivery against synthetic project shares."""
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

from examples.feishu_notifications.subscription import DeliveryLog, matching_shares
from tests.test_worker_channel import WorkerFixture


class ShareNotificationTests(WorkerFixture):
    def setUp(self):
        super().setUp()
        self.after = self.core.store.events()[-1]["sequence"]
        self.targets = [{"actor": "author", "reference_id": "draft", "revision": 1, "label": "作者"}]
        self.log = DeliveryLog(self.root / "subscription.sqlite3")

    def candidates(self):
        return matching_shares(self.project, self.pid, self.after, self.targets)

    def test_project_event_and_legacy_share_have_one_delivery_per_revision(self):
        body = "Synthetic private content that should not travel."
        r1 = self.share(body)
        first, = self.candidates()
        self.assertEqual(("project_sources_shared", r1["content_sha256"]), (first["event_kind"], first["sha256"]))
        with patch("taskcarry.worker_channel.WorkerChannel.record_project_shares"):
            r2 = self.share(body + " Revised.", revision=2)
        self.targets.append({**self.targets[0], "revision": 2})
        items = self.candidates()
        self.assertEqual(["project_sources_shared", "worker_source"], [item["event_kind"] for item in items])
        self.assertEqual(r2["content_sha256"], items[1]["sha256"])
        messages = []
        def send(text):
            messages.append(text)
            return {"state": "accepted", "provider_code": 0}
        for _ in range(2):
            for item in items:
                self.log.deliver(item, send)
        self.assertEqual(2, len(messages))
        self.assertTrue(all(body not in text for text in messages))
        self.assertIn(r2["content_sha256"][:8], messages[1])
        self.after = self.core.store.events()[-1]["sequence"]
        self.assertEqual([], self.candidates())

    def test_private_unselected_or_withdrawn_work_does_not_notify(self):
        self.share(visibility="self")
        self.share(name="different")
        self.assertEqual([], self.candidates())
        self.share(revision=2)
        self.targets[0]["revision"] = 2
        self.assertEqual(1, len(self.candidates()))
        self.execute("source_share", {"reference_id": "draft", "revoke": True, "expected_revision": 2}, self.author)
        self.assertEqual([], self.candidates())

    def test_failed_send_keeps_source_and_restart_does_not_repeat_uncertain_result(self):
        reference = self.share()
        item, = self.candidates()
        with self.assertRaises(TimeoutError):
            self.log.deliver(item, Mock(side_effect=TimeoutError()))
        self.assertIsNone(DeliveryLog(self.log.path).deliver(item, self.fail, retry_rejected=True))
        self.assertEqual("unknown", self.log.receipts()[0]["state"])
        self.assertTrue(self.call("source_read", {"reference": reference}, self.designer)["complete"])

    def test_only_one_sender_claims_a_share_and_explicit_rejection_can_retry(self):
        self.share()
        item, = self.candidates()
        reject = Mock(return_value={"state": "rejected", "provider_code": 19021})
        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = list(pool.map(lambda _: self.log.deliver(item, reject), range(2)))
        self.assertEqual(1, reject.call_count)
        self.assertEqual(1, attempts.count(None))
        self.assertIsNone(self.log.deliver(item, self.fail))
        success = {"state": "accepted", "provider_code": 0}
        self.assertEqual(success, self.log.deliver(item, lambda _: success, retry_rejected=True))
        self.assertEqual("accepted", self.log.receipts()[0]["state"])
