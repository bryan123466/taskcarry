"""Bounded HTTPS reader surface. The public address and TLS terminator are replaceable."""
import json
from urllib.parse import parse_qs, urlsplit

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.requests import Request
from starlette.responses import JSONResponse

from .consent import InvitationOAuth
from .reader import InvitationUnavailable
from .review import ReviewInvitation


MAX_BODY = 32 * 1024


def create_app(origin, invitation, owner_code, *, audit=None, test_redirect=None):
    """Create one temporary invitation. The default surface grants two read-only tools."""
    oauth = InvitationOAuth(origin, invitation, owner_code, test_redirect)
    invitation.check_member()
    audit = audit or (lambda event, **fields: None)
    authority = urlsplit(origin).netloc
    server = FastMCP(
        invitation.service_name, auth_server_provider=oauth,
        auth=AuthSettings(issuer_url=origin, resource_server_url=oauth.resource, validate_token_resource=True,
                          required_scopes=[oauth.scope], revocation_options=RevocationOptions(enabled=True),
                          client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=[oauth.scope],
                                                                               default_scopes=[oauth.scope])),
        stateless_http=True, json_response=True, max_request_body_size=MAX_BODY,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                                     allowed_hosts=[authority], allowed_origins=[origin, "https://gemini.google.com"]),
    )
    checks = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    def check_subject():
        token = get_access_token()
        if (token is None or token.resource != oauth.resource or token.subject != invitation.binding_id
                or oauth.scope not in token.scopes):
            raise InvitationUnavailable("This invitation is unavailable.")

    @server.tool(annotations=checks)
    def taskcarry_assignment() -> dict[str, object]:
        """Read your project, assignment and the exact source references in this invitation."""
        check_subject()
        result = invitation.assignment()
        audit("assignment_read")
        return result

    @server.tool(annotations=checks)
    def taskcarry_read_source(reference_id: str, cursor: str | None = None) -> dict[str, object]:
        """Read one page of an invited source. Use its exact reference ID and the returned cursor."""
        check_subject()
        result = invitation.read(reference_id, cursor)
        audit("source_page_read", revision=result["revision"], complete=result["complete"])
        return result

    if isinstance(invitation, ReviewInvitation):
        @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True,
                                                 openWorldHint=False))
        def taskcarry_submit_draft(text: str, expected_revision: int, task_version: str,
                                   display_title: str | None = None) -> dict[str, object]:
            """Submit your Markdown for review with a short group-facing title. Use the assigned task version and current revision (0 for new work). Identical retries return the same receipt."""
            check_subject()
            result = invitation.submit(text, expected_revision, task_version, display_title)
            audit("draft_submitted", revision=result["revision"])
            return result

        @server.tool(annotations=checks)
        def taskcarry_submission_status() -> dict[str, object]:
            """Read your latest submitted revision and any governor review for the identified revision."""
            check_subject()
            return invitation.submission_status()

        if invitation.include_project_map:
            @server.tool(annotations=checks)
            def taskcarry_project_overview(cursor: str | None = None) -> dict[str, object]:
                """Read the governor-selected project workstreams, responsibilities and recorded current states. A separate project has no local status. Follow next_cursor if present."""
                check_subject()
                result = invitation.project_map(cursor)
                audit("project_overview_read", count=len(result["workstreams"]), complete=result["next_cursor"] is None)
                return result

    app = server.streamable_http_app()
    app.add_route("/consent/{ticket}", oauth.consent, methods=["GET", "POST"])

    async def bounded_app(scope, receive, send):
        if scope["type"] != "http":
            return await app(scope, receive, send)
        request = Request(scope, receive)
        route = request.url.path
        category = "consent" if route.startswith("/consent/") else route.lstrip("/")
        downstream_send = send

        async def send_status(message):
            if category in {"register", "authorize", "consent", "token", "revoke"} and message["type"] == "http.response.start":
                audit("oauth_step", step=category, status=message["status"])
            await downstream_send(message)

        send = send_status
        if request.headers.getlist("host") != [authority]:
            return await JSONResponse({"error": "invalid_host"}, status_code=400)(scope, receive, send)
        if request.method != "POST":
            return await app(scope, receive, send)
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > MAX_BODY:
                return await JSONResponse({"error": "request_too_large"}, status_code=413)(scope, receive, send)
            data.extend(part)
        if request.url.path == "/token":
            try:
                resource = parse_qs(data.decode("utf-8"), keep_blank_values=True, max_num_fields=24).get("resource")
            except (UnicodeError, ValueError):
                resource = []
            if resource is not None and resource != [oauth.resource]:
                return await JSONResponse({"error": "invalid_target"}, status_code=400)(scope, receive, send)
        if (request.url.path == "/revoke" and
                request.headers.get("content-type", "").split(";")[0] == "application/x-www-form-urlencoded"):
            # SDK 1.30's RFC 7009 form requires a nullable key even for public clients.
            # SDK client authentication still validates confidential-client credentials.
            try:
                form = parse_qs(data.decode("utf-8"), keep_blank_values=True, max_num_fields=24)
            except (UnicodeError, ValueError):
                return await JSONResponse({"error": "invalid_request"}, status_code=400)(scope, receive, send)
            if "client_secret" not in form:
                data.extend(b"&client_secret=")
        initialization = False
        if request.url.path == "/mcp":
            try:
                message = json.loads(data)
                initialization = isinstance(message, dict) and message.get("method") == "initialize"
            except (ValueError, RecursionError):
                pass

        consumed = False

        async def replay():
            nonlocal consumed
            if consumed:
                return await receive()
            consumed = True
            return {"type": "http.request", "body": bytes(data), "more_body": False}

        async def note_response(message):
            if initialization and message["type"] == "http.response.body" and message.get("body"):
                try:
                    reply = json.loads(message["body"])
                    version = reply.get("result", {}).get("protocolVersion")
                    if isinstance(version, str) and len(version) == 10:
                        audit("mcp_initialized", protocol=version, encoding="json")
                except (ValueError, AttributeError):
                    pass
            await send(message)

        if request.url.path == "/register":
            response = await oauth.register(Request(scope, replay))
            return await response(scope, replay, send)
        return await app(scope, replay, note_response)

    return bounded_app
