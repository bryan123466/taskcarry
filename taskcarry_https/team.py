"""A team member's private HTTPS entry, backed by the usual project worker binding."""
import hashlib
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from taskcarry.cli import envelope_error
from taskcarry.member_join import fingerprint
from taskcarry.project_collaboration import SharedTurnUnavailable
from taskcarry.remote_capture import PROTOCOL as CAPTURE_PROTOCOL, device_request
from taskcarry.store import GovernanceError
from taskcarry.worker_tools import DESCRIPTIONS as MEMBER_DESCRIPTIONS, SCHEMAS as MEMBER_SCHEMAS
from taskcarry_https.reader import InvitationUnavailable, MembershipInactive, ReaderInvitation
from taskcarry_https.review import ReviewInvitation


@dataclass(frozen=True)
class ServePeer:
    """Validate a private Tailscale Serve request at a loopback-only origin."""
    node_id: str
    user_id: str
    addresses: frozenset[str]
    whois: Callable[[str], dict]

    def __call__(self, scope, headers):
        client = scope.get("client")
        if not client or client[0] not in {"127.0.0.1", "::1"}:
            return False
        if (headers.getlist("tailscale-funnel-request") or headers.getlist("x-forwarded-proto") != ["https"]
                or headers.getlist("x-forwarded-host") != headers.getlist("host")):
            return False
        forwarded = headers.getlist("x-forwarded-for")
        login = headers.getlist("tailscale-user-login")
        if len(forwarded) != 1 or forwarded[0] not in self.addresses or len(login) != 1 or not login[0]:
            return False
        try:
            identity = self.whois(forwarded[0])
            return (identity["Node"]["StableID"] == self.node_id and str(identity["UserProfile"]["ID"]) == self.user_id
                    and identity["UserProfile"]["LoginName"] == login[0] and not identity["Node"].get("Tags"))
        except (KeyError, TypeError, ValueError, OSError):
            return False


@dataclass(frozen=True)
class TeamInvitation(ReviewInvitation):
    service_name = "TaskCarry Team Worker"
    # In a team profile expires_at governs work already authorized. Older
    # profiles use that same date for enrollment.
    expires_at: int | None
    workbench_id: str = ""
    join_expires_at: int | None = None

    def access_active(self):
        return self.expires_at is None or super().access_active()

    @property
    def join_deadline(self):
        if self.join_expires_at is None:
            return self.expires_at
        if self.expires_at is None:
            return self.join_expires_at
        return min(self.join_expires_at, self.expires_at)

    def join_open(self):
        deadline = self.join_deadline
        return deadline is None or time.time() < deadline

    def _matches_role(self, role):
        return ReaderInvitation._matches_role(self, role) and "source_scope" not in role

    def directory(self, section, cursor=None):
        self.check_member()
        args = {"section": section, "limit": 8}
        if cursor:
            args["cursor"] = cursor
        return self._call("worker_brief", args)

    def current_reference(self, reference_id):
        current = self._call("source_share", {"mode": "get", "reference_id": reference_id})
        return {key: current[key] for key in ("reference_id", "revision", "content_sha256")}

    def assignment(self):
        result = super().assignment()
        result.update(project_id=self.project_id, binding_id=self.binding_id, binding_revision=self.binding_revision)
        result["membership"] = {
            "state": "active", "term": "until_revoked" if self.expires_at is None else "until_date",
            "membership_expires_at": self.expires_at, "join_expires_at": self.join_deadline,
        }
        if self.workbench_id:
            result["current_workbench"] = self.current_reference(self.workbench_id)
        return result

    def offer(self, origin):
        deadline = self.join_deadline
        offer = {"schema": "taskcarry.worker-invite.v1", "project": self.project_name, "project_id": self.project_id,
                 "role": self.role_ceiling, "role_label": self.role_label, "binding_id": self.binding_id,
                 "binding_revision": self.binding_revision, "task_id": self.task_id, "expires_at": deadline,
                 "endpoint": origin + "/mcp"}
        if self.expires_at is None or deadline != self.expires_at:
            offer.update(schema="taskcarry.worker-invite.v2", membership_expires_at=self.expires_at)
        return offer

    def shared_page(self, reference_id, revision=None, content_sha256=None, cursor=None):
        self.check_member()
        ref = self.current_reference(reference_id)
        if revision is not None or content_sha256 is not None or cursor is not None:
            if revision is None or not content_sha256:
                raise InvitationUnavailable("Include the revision and hash when continuing an exact source.")
            requested = {"reference_id": reference_id, "revision": revision, "content_sha256": content_sha256}
            ref = requested
        args = {"reference": ref, "max_bytes": 4096}
        if cursor:
            args["cursor"] = cursor
        return self._call("source_read", args)


def create_team_app(origin, invitation, token_digest, trusted_peer, *, audit=None, enrollment_token=None):
    """The TLS front end authenticates a device. The independent bearer identifies the job."""
    url = urlsplit(origin)
    if url.scheme != "https" or not url.hostname or url.path or url.query or url.fragment or url.username is not None:
        raise ValueError("Set the private HTTPS origin.")
    if len(token_digest) != 32 or not callable(trusted_peer):
        raise ValueError("Configure the job token digest and authenticated peer verifier.")
    if enrollment_token is not None and not secrets.compare_digest(hashlib.sha256(enrollment_token.encode("ascii")).digest(), token_digest):
        raise ValueError("The invitation must match the active job credential.")
    invitation.check_member()
    audit = audit or (lambda event, **fields: None)
    server = FastMCP(invitation.service_name, stateless_http=True, json_response=True, max_request_body_size=32 * 1024,
                     instructions=("When the user returns to this project's work in chat, call taskcarry_assignment "
                                   "and compare current_workbench to the revision already read. Open relevant updates "
                                   "with taskcarry_read_source before continuing. Use the current service's membership "
                                   "term. The user's ordinary project request is sufficient; keep idle chats idle."),
                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                                                  allowed_hosts=[url.netloc], allowed_origins=[origin]))
    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=read)
    def taskcarry_assignment() -> dict[str, object]:
        """On a project work turn, read your current membership term, latest workbench and assigned task."""
        result = invitation.assignment()
        audit("assignment_read", **result["membership"])
        return result

    @server.tool(annotations=read)
    def taskcarry_team_directory(section: Literal["project_map", "tasks", "sources"] = "project_map",
                                 cursor: str | None = None) -> dict[str, object]:
        """Read current project roles, task states or the project-shared source directory. Follow next_cursor."""
        result = invitation.directory(section, cursor)
        audit("directory_read", section=section, count=result["returned"], complete=result["next_cursor"] is None)
        return result

    def team_call(action, arguments):
        invitation.check_member()
        fields = MEMBER_SCHEMAS[action]["properties"]
        return invitation._call(action, {key: value for key, value in arguments.items() if key in fields and value is not None})

    @server.tool(annotations=read)
    def taskcarry_member_lookup(query: str, cursor: str | None = None, limit: int = 8) -> dict[str, object]:
        """Resolve a visible teammate's board name or role code to a binding ID for discussion or turn reads."""
        return team_call("member_lookup", locals())

    @server.tool(annotations=read)
    def taskcarry_project_history(kind: str | None = None, key: str | None = None, sha256: str | None = None,
                                  task_id: str | None = None, query: str | None = None, cursor: str | None = None,
                                  limit: int = 8, offset: int = 0) -> dict[str, object]:
        """Find team-authorized historical decisions and work. Open an exact kind/key/hash for the original."""
        return team_call("project_history", locals())

    @server.tool(annotations=read)
    def taskcarry_project_overview(revision: int | None = None, entry_id: str | None = None,
                                   cursor: str | None = None, limit: int = 8) -> dict[str, object]:
        """Read the governor's current snapshot and follow a workline to its exact sources."""
        return team_call("project_overview", locals())

    @server.tool(annotations=read, description=MEMBER_DESCRIPTIONS["experience_query"])
    def taskcarry_experience_query(
        section: Literal["notes", "feedback", "history", "get", "feedback_get", "feedback_history"] = "notes",
        experience_id: str | None = None, feedback_id: str | None = None, revision: int | None = None,
        task_id: str | None = None, state: Literal["proposed", "active", "paused", "retired"] = "active",
        context: list[dict] | None = None, previous_fingerprint: str | None = None,
        limit: int = 5, cursor: str | None = None,
    ) -> dict[str, object]:
        return team_call("experience_query", locals())

    write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=write, description=MEMBER_DESCRIPTIONS["experience_note"])
    def taskcarry_experience_note(
        mode: Literal["plan", "execute", "get"], record: dict | None = None,
        expected_revision: int | None = None, plan_id: str | None = None, experience_id: str | None = None,
    ) -> dict[str, object]:
        return team_call("experience_note", locals())

    @server.tool(annotations=write, description=MEMBER_DESCRIPTIONS["experience_feedback"])
    def taskcarry_experience_feedback(
        mode: Literal["plan", "execute", "get"], record: dict | None = None,
        expected_revision: int | None = None, plan_id: str | None = None, feedback_id: str | None = None,
    ) -> dict[str, object]:
        return team_call("experience_feedback", locals())

    @server.tool(annotations=read)
    def taskcarry_discussion(topic_id: str | None = None, revision: int | None = None,
                             participant: str | None = None, task_id: str | None = None,
                             query: str | None = None, state: str | None = None, since: str | None = None,
                             until: str | None = None, cursor: str | None = None, limit: int = 8,
                             offset: int | None = None) -> dict[str, object]:
        """Find a topic. For a teammate's name, use taskcarry_member_lookup for the participant filter."""
        return team_call("discussion", locals())

    @server.tool(annotations=read, description=MEMBER_DESCRIPTIONS["turn_read"])
    def taskcarry_turn_read(conversation_id: str | None = None, turn_id: str | None = None, revision: int | None = None,
                            cursor: str | None = None, limit: int = 8, offset: int = 0,
                            owner: str | None = None) -> Annotated[CallToolResult, dict[str, object]]:
        try:
            payload = team_call("turn_read", locals())
        except SharedTurnUnavailable as exc:
            payload = envelope_error(exc)
            failed = True
        else:
            failed = False
        return CallToolResult(isError=failed, structuredContent=payload,
                              content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))])

    @server.tool(annotations=write)
    def taskcarry_discussion_update(mode: Literal["plan","execute"], topic_id: str | None = None,
                                   expected_revision: int | None = None, record: dict | None = None,
                                   plan_id: str | None = None) -> dict[str, object]:
        """Plan a concise team discussion or reply using your assigned role, then execute the returned plan ID."""
        args = {"mode":mode, "plan_id":plan_id, "topic_id":topic_id, "expected_revision":expected_revision, "record":record}
        if mode == "plan":
            args.update(task_id=invitation.task_id, workspace_id=invitation.workspace_id)
        return team_call("discussion_update", args)

    @server.tool(annotations=read)
    def taskcarry_read_source(reference_id: str, revision: int | None = None, content_sha256: str | None = None,
                              cursor: str | None = None) -> dict[str, object]:
        """Read a current shared document or an exact pinned source. For more pages send its revision, hash and cursor."""
        result = invitation.shared_page(reference_id, revision, content_sha256, cursor)
        ref = result["reference"]
        audit("source_read", reference_id=ref["reference_id"], revision=ref["revision"],
              complete=result.get("complete", False))
        return result

    @server.tool(annotations=write)
    def taskcarry_submit_draft(text: str, expected_revision: int, task_version: str,
                              display_title: str | None = None) -> dict[str, object]:
        """Share your Markdown in your assigned slot, with an optional group-facing title. Use 0 for the first revision."""
        result = invitation.submit(text, expected_revision, task_version, display_title)
        audit("draft_submitted", revision=result["revision"])
        return result

    @server.tool(annotations=read)
    def taskcarry_submission_status() -> dict[str, object]:
        """Read your own exact submission and its latest review."""
        result = invitation.submission_status()
        decision = result.get("last_review") or {}
        audit("submission_status_read", revision=result["revision"], review_revision=decision.get("handback_revision"),
              verdict=decision.get("verdict"))
        return result

    app = server.streamable_http_app()

    async def protected(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        headers = Request(scope).headers
        def deny():
            return JSONResponse({"error": "access_denied"}, status_code=403, headers={"Cache-Control": "no-store"})
        enrollment = enrollment_token is not None and scope["path"] == "/join" and scope["method"] in {"GET", "POST"}
        capture = scope["path"] == "/member-capture" and scope["method"] == "POST"
        if ((scope["path"] != "/mcp" and not enrollment and not capture) or headers.getlist("host") != [url.netloc]
                or headers.getlist("origin") not in ([], [origin]) or not invitation.access_active()):
            return await deny()(scope, receive, send)
        if not enrollment:
            values = headers.getlist("authorization")
            if len(values) != 1:
                return await deny()(scope, receive, send)
            scheme, _, token = values[0].partition(" ")
            if (scheme.lower() != "bearer" or not token.isascii() or not 32 <= len(token) <= 128
                    or not secrets.compare_digest(hashlib.sha256(token.encode("ascii")).digest(), token_digest)):
                return await deny()(scope, receive, send)
        if not await run_in_threadpool(trusted_peer, scope, headers):
            return await deny()(scope, receive, send)
        try:
            member_role = await run_in_threadpool(invitation.check_member)
        except MembershipInactive:
            if enrollment:
                return await deny()(scope, receive, send)
            audit("membership_inactive")
            return await JSONResponse({"error": "membership_inactive"}, status_code=403,
                                      headers={"Cache-Control": "no-store"})(scope, receive, send)
        except InvitationUnavailable:
            return await deny()(scope, receive, send)
        if capture:
            # The device helper uses the member's existing HTTPS origin, peer
            # and bearer. This ingress is intentionally absent from model tools.
            maximum = 1024 * 1024
            data = bytearray()
            if headers.get('content-type', '').split(';')[0].strip().lower() != 'application/json':
                return await deny()(scope, receive, send)
            async for chunk in Request(scope, receive).stream():
                if len(data) + len(chunk) > maximum:
                    return await JSONResponse({'error': 'too_large'}, status_code=413)(scope, receive, send)
                data.extend(chunk)
            try:
                result = await run_in_threadpool(device_request, invitation, json.loads(data))
                response = JSONResponse(result, headers={'Cache-Control': 'no-store'})
            except (ValueError, UnicodeError, RecursionError):
                response = JSONResponse({'error': 'invalid_request'}, status_code=400)
            except GovernanceError as exc:
                status = 503 if exc.code == 'BUSY' else 400 if exc.code == 'INVALID_ARGUMENT' else 403
                response = JSONResponse({'error': exc.code}, status_code=status, headers={'Cache-Control':'no-store'})
            return await response(scope, receive, send)
        if enrollment:
            if not invitation.join_open():
                return await deny()(scope, receive, send)
            offer = invitation.offer(origin)
            offer_id = fingerprint(offer)
            if scope["method"] == "GET":
                body = {"offer": offer, "offer_id": offer_id}
                if any(row['task_id'] == invitation.task_id and row['workspace_id'] == invitation.workspace_id
                       and 'progress' in row['write_actions'] for row in member_role['items']):
                    body['chat_sharing'] = CAPTURE_PROTOCOL
                audit("invitation_previewed", binding_revision=invitation.binding_revision)
            else:
                if headers.getlist("taskcarry-confirm") != [offer_id]:
                    return await deny()(scope, receive, send)
                body = {"offer_id": offer_id, "access_token": enrollment_token}
                audit("invitation_claimed", binding_revision=invitation.binding_revision)
            return await JSONResponse(body, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})(scope, receive, send)
        return await app(scope, receive, send)

    return protected
