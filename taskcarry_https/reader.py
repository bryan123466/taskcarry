"""Serve only the frozen references described by one locally issued reader invitation."""
from dataclasses import dataclass
from pathlib import Path
import re
import time

from taskcarry.api import invoke
from taskcarry.project_collaboration import SharedTurnUnavailable
from taskcarry.store import GovernanceError
from taskcarry.worker_channel import Caller


class InvitationUnavailable(ValueError):
    """Safe to return to the remote reader; contains no internal object identifier."""


class MembershipInactive(InvitationUnavailable):
    """The project no longer authorizes this binding to work."""


@dataclass(frozen=True)
class SharedText:
    title: str
    reference_id: str
    revision: int
    content_sha256: str

    def reference(self):
        return {"reference_id": self.reference_id, "revision": self.revision,
                "content_sha256": self.content_sha256}


@dataclass(frozen=True)
class ReaderInvitation:
    role_ceiling = "reader"
    oauth_scope = "project.read"
    service_name = "TaskCarry Project Reader"
    consent_title = "授权读取项目资料"
    consent_access = "只读所列资料"
    consent_button = "同意读取并返回"
    control: Path
    project_id: str
    project_name: str
    binding_id: str
    binding_revision: int
    role_label: str
    task_id: str
    workspace_id: str
    expires_at: int
    sources: tuple[SharedText, ...]

    def __post_init__(self):
        if not self.control.is_absolute() or not self.sources or len(self.sources) > 16:
            raise ValueError("Select a project and one to sixteen frozen text references.")
        if len({item.reference_id for item in self.sources}) != len(self.sources):
            raise ValueError("Duplicate reference in invitation.")
        for item in self.sources:
            if not item.title or item.revision < 1 or not re.fullmatch(r"[0-9a-f]{64}", item.content_sha256):
                raise ValueError("Each reference needs a title, positive revision and SHA-256.")

    def access_active(self):
        return time.time() < self.expires_at

    def _call(self, action, arguments):
        if not self.access_active():
            raise InvitationUnavailable("This invitation has expired.")
        caller = self._caller()
        try:
            return invoke(self.control, action, arguments, caller=caller)
        except SharedTurnUnavailable:
            # Already public and identical for missing and unauthorized material.
            raise
        except GovernanceError as exc:
            if exc.code == "WORKER_BINDING_INACTIVE":
                raise MembershipInactive("Your project membership is inactive.") from None
            if exc.code in {"WORKER_BASIS_CHANGED", "WORKER_TASK_CHANGED", "WORKER_REVISION_CONFLICT"}:
                raise InvitationUnavailable("The assignment or draft revision changed. Read your assignment and latest submission.") from None
            if exc.code in {"FILE_TOO_LARGE", "INVALID_ARGUMENT"} and action == "worker_submit_text":
                raise InvitationUnavailable("Submit nonempty UTF-8 Markdown up to 12 KiB, with its current revision and task version.") from None
            raise InvitationUnavailable("The requested invitation or source is unavailable.") from None

    def _caller(self):
        return Caller(self.binding_id, self.role_ceiling, self.project_id)

    def _matches_role(self, role):
        return role["binding_revision"] == self.binding_revision and role["effective_role"] == self.role_ceiling

    def check_member(self):
        # This frozen invitation is invalidated by any change of assignment. A
        # fresh grant may reuse the same hostname and client configuration.
        page = {"section": "role", "limit": 20}
        while True:
            role = self._call("worker_brief", page)
            if not self._matches_role(role):
                break
            if any(item["task_id"] == self.task_id and item["workspace_id"] == self.workspace_id for item in role["items"]):
                return role
            if not role["next_cursor"]:
                break
            page["cursor"] = role["next_cursor"]
        raise InvitationUnavailable("This invitation has changed. Ask the project manager for its current version.")

    def assignment(self):
        role = self.check_member()
        directory = []
        for item in self.sources:
            # A revoked source also disappears from listings. The list is short
            # and local; no global project counts or alternate IDs escape here.
            try:
                self._read(item, None, 256)
            except InvitationUnavailable:
                continue
            directory.append({"title": item.title, "version_policy": "pinned", **item.reference()})
        result = {"project": self.project_name, "role": self.role_label, "task_id": self.task_id,
                  "access": self.role_ceiling, "sources": directory}
        if role.get("conversation_sharing"):
            result["conversation_sharing"] = role["conversation_sharing"]
        return result

    def _read(self, item, cursor, budget):
        args = {"reference": item.reference(), "max_bytes": budget}
        if cursor is not None:
            args["cursor"] = cursor
        result = self._call("source_read", args)
        if result.get("binary") or "text" not in result:
            raise InvitationUnavailable("The requested invitation or source is unavailable.")
        return result

    def read(self, reference_id, cursor=None):
        self.check_member()
        item = next((source for source in self.sources if source.reference_id == reference_id), None)
        if item is None:
            raise InvitationUnavailable("The requested invitation or source is unavailable.")
        result = self._read(item, cursor, 4096)
        return {"title": item.title, **item.reference(), "text": result["text"],
                "complete": result["complete"], "next_cursor": result["next_cursor"]}
