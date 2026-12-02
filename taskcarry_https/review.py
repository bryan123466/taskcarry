"""One separately authorized web worker, with a single project review slot."""
from dataclasses import dataclass
import re

from taskcarry.worker_channel import Caller, fingerprint

from .reader import InvitationUnavailable, ReaderInvitation


@dataclass(frozen=True)
class ReviewInvitation(ReaderInvitation):
    draft_reference_id: str
    handback_id: str
    instructions: str
    include_project_map: bool = False

    role_ceiling = "worker"
    service_name = "TaskCarry Project Reviewer"
    consent_title = "授权项目协作与交稿"
    consent_button = "同意读取和交稿并返回"

    @property
    def oauth_scope(self):
        return "project.review.overview" if self.include_project_map else "project.review"

    @property
    def consent_access(self):
        notice = "可读取下列指定资料，将本岗位的一份稿件及修订交给项目成员评审，并读回管家意见"
        if self.include_project_map:
            notice += "。另可查阅获准工作线的岗位、职责与当前阶段"
        return notice

    def __post_init__(self):
        super().__post_init__()
        if not all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", key)
                   for key in (self.draft_reference_id, self.handback_id)):
            raise ValueError("Review invitations require exact output identities.")
        if self.draft_reference_id in {source.reference_id for source in self.sources}:
            raise ValueError("Select a separate output slot for the reviewer's draft.")
        if not self.instructions.strip() or len(self.instructions.encode('utf-8')) > 2000:
            raise ValueError("Provide a concise assignment approved for this worker.")

    def _caller(self):
        # Check the frozen revision inside each native transaction as well as at discovery.
        return Caller(self.binding_id, self.role_ceiling, self.project_id, self.binding_revision)

    def _matches_role(self, role):
        refs = sorted((source.reference() for source in self.sources), key=lambda item: (item["reference_id"], item["revision"]))
        return super()._matches_role(role) and role.get("source_scope") == {
            "mode": "selected_versions", "references_fingerprint": fingerprint(refs), "share_project": True}

    def assignment(self):
        result = super().assignment()
        task = self._call("worker_brief", {"section": "tasks", "task_id": self.task_id, "limit": 1})
        if task["binding_revision"] != self.binding_revision or not task["items"]:
            raise InvitationUnavailable("Read the current invitation from the project manager.")
        return {**result, "instructions": self.instructions, "project_overview_available": self.include_project_map,
                "draft_reference_id": self.draft_reference_id,
                "handback_id": self.handback_id, "task_version": task["items"][0]["task_fingerprint"]}

    def project_map(self, cursor=None):
        if not self.include_project_map:
            raise InvitationUnavailable("The project overview was not granted.")
        self.check_member()
        args = {"section": "project_map", "limit": 8}
        if cursor is not None:
            args["cursor"] = cursor
        result = self._call("worker_brief", args)
        return {"project": result["project_name"], "workstreams": result["items"],
                "next_cursor": result["next_cursor"]}

    def submit(self, text, expected_revision, task_version, display_title=None):
        self.check_member()
        # The trusted invitation selects every identity; the remote caller only
        # chooses its actual prose and the version it is revising.
        args = {"mode": "plan", "reference_id": self.draft_reference_id, "handback_id": self.handback_id,
                "task_id": self.task_id, "workspace_id": self.workspace_id, "text": text,
                "expected_revision": expected_revision,
                "basis": {"binding_revision": self.binding_revision, "task_fingerprint": task_version}}
        if display_title is not None:
            args["display_title"] = display_title
        plan = self._call("worker_submit_text", args)
        result = self._call("worker_submit_text", {"mode": "execute", "plan_id": plan["plan_id"]})
        return {key: result[key] for key in ("handback_id", "revision", "reference", "size", "state", "business_accepted")}

    def _entry(self, section):
        args = {"section": section, "task_id": self.task_id, "limit": 8}
        while True:
            page = self._call("worker_brief", args)
            if page["binding_revision"] != self.binding_revision:
                raise InvitationUnavailable("This invitation has changed.")
            for row in page["items"]:
                if row["handback_id"] == self.handback_id:
                    return row
            if not page["next_cursor"]:
                return None
            args["cursor"] = page["next_cursor"]

    def submission_status(self):
        self.check_member()
        row = self._entry("handbacks")
        if row is None:
            return {"state": "not_submitted", "revision": 0}
        if (row["binding_id"] != self.binding_id or row["workspace_id"] != self.workspace_id
                or row["kind"] != "document" or len(row.get("sources", [])) != 1
                or row["sources"][0]["reference_id"] != self.draft_reference_id):
            raise InvitationUnavailable("The assigned draft slot is unavailable.")
        decision = self._entry("dispositions")
        # The author needs the exact review round even if a newer version is pending.
        review = None
        if decision:
            review = {key: decision[key] for key in ("handback_revision", "verdict")}
            review["summary"] = decision.get("summary")
            review["details_omitted"] = decision.get("details_omitted", False)
        return {"handback_id": self.handback_id, "revision": row["revision"], "state": row["state"],
                "reference": row["sources"][0], "last_review": review}
