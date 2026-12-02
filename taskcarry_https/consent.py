"""Ephemeral owner consent for one invitation, using the MCP SDK OAuth handlers."""
from dataclasses import dataclass
from html import escape
import re
import secrets
import time
from urllib.parse import urlsplit

from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizeError, RegistrationError, TokenError, construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
from pydantic import ValidationError
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse


GOOGLE_REDIRECT = re.compile(
    r"https://oauth-redirect(?:-sandbox|-test)?\.googleusercontent\.com/(?:a|r)/[A-Za-z0-9_~:-][A-Za-z0-9_~.:-]{0,350}\Z"
)
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


@dataclass
class Pending:
    client_id: str
    params: object
    expires_at: float
    failures: int = 0


class InvitationOAuth:
    """The SDK validates client authentication, the exact callback, PKCE and bearer audience."""

    def __init__(self, origin, invitation, owner_code, test_redirect=None):
        parsed = urlsplit(origin)
        if parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password or not parsed.hostname:
            raise ValueError("Expected a canonical HTTPS origin.")
        if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname == "127.0.0.1"):
            raise ValueError("Only loopback tests may use HTTP.")
        if test_redirect and not (parsed.hostname == "127.0.0.1" and
                                  re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}/callback", test_redirect)):
            raise ValueError("Local test callback is only available on a loopback issuer.")
        if len(owner_code) < 20:
            raise ValueError("Owner approval requires a randomly generated invitation code.")
        self.origin = origin
        self.resource = origin + "/mcp"
        self.invitation = invitation
        self.scope = invitation.oauth_scope
        self.test_redirect = test_redirect
        self.owner_code = owner_code
        self.approved_redirect = None
        self.clients = {}
        self.pending = {}
        self.codes = {}
        self.tokens = {}

    def _prune(self):
        now = time.time()
        for entries in (self.pending, self.codes, self.tokens):
            for key in [key for key, value in entries.items() if value.expires_at <= now]:
                del entries[key]

    async def get_client(self, client_id):
        return self.clients.get(client_id)

    async def register_client(self, client_info):
        redirects = [str(url) for url in client_info.redirect_uris or []]
        if not redirects or len(redirects) > 8 or not all(
                GOOGLE_REDIRECT.fullmatch(url) or url == self.test_redirect for url in redirects):
            raise RegistrationError("invalid_redirect_uri", "Use an authorized client callback.")
        if len(self.clients) >= 128 or time.time() >= self.invitation.expires_at:
            raise RegistrationError("invalid_client_metadata", "This temporary invitation is unavailable.")
        self.clients[client_info.client_id] = client_info

    async def register(self, request):
        # The general SDK registration handler requires requesting refresh tokens.
        # A short-lived invitation also accepts clients requesting only a code.
        try:
            metadata = OAuthClientMetadata.model_validate(await request.json())
            method = metadata.token_endpoint_auth_method or "client_secret_post"
            if (method not in {"none", "client_secret_basic", "client_secret_post"}
                    or set(metadata.grant_types) not in ({"authorization_code"}, {"authorization_code", "refresh_token"})
                    or metadata.response_types != ["code"] or (metadata.scope or self.scope).split() != [self.scope]):
                raise RegistrationError("invalid_client_metadata")
            secret = None if method == "none" else secrets.token_urlsafe(36)
            client = OAuthClientInformationFull(
                client_id=secrets.token_urlsafe(24), client_secret=secret, client_id_issued_at=int(time.time()),
                client_secret_expires_at=self.invitation.expires_at if secret else None, token_endpoint_auth_method=method,
                redirect_uris=metadata.redirect_uris, grant_types=["authorization_code"], response_types=["code"],
                client_name=(metadata.client_name or "")[:96], scope=self.scope,
            )
            await self.register_client(client)
        except (ValidationError, ValueError, RecursionError):
            return JSONResponse({"error": "invalid_client_metadata"}, status_code=400, headers=NO_STORE)
        except RegistrationError as exc:
            return JSONResponse({"error": exc.error}, status_code=400, headers=NO_STORE)
        return JSONResponse(client.model_dump(mode="json", exclude_none=True), status_code=201, headers=NO_STORE)

    async def authorize(self, client, params):
        self._prune()
        if params.resource not in (None, self.resource) or set(params.scopes or [self.scope]) != {self.scope}:
            raise AuthorizeError("access_denied", "Use the resource and scope granted by this invitation.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", params.code_challenge):
            raise AuthorizeError("invalid_request", "A valid S256 PKCE challenge is required.")
        if (time.time() >= self.invitation.expires_at or len(self.pending) >= 128 or
                self.approved_redirect not in (None, str(params.redirect_uri))):
            raise AuthorizeError("access_denied", "This invitation is unavailable for this client.")
        ticket = secrets.token_urlsafe(32)
        self.pending[ticket] = Pending(client.client_id, params, min(time.time() + 600, self.invitation.expires_at))
        return self.origin + "/consent/" + ticket

    async def consent(self, request):
        ticket = request.path_params["ticket"]
        entry = None
        if request.method == "POST":
            if request.headers.get("origin") not in (None, self.origin):
                return PlainTextResponse("Invalid origin.", status_code=403, headers=NO_STORE)
            form = await request.form()
            entry = str(form.get("owner_code", "")).strip()
        # Check and consume the live ticket after reading the body; a double
        # click cannot issue a second code while the first POST is in flight.
        self._prune()
        row = self.pending.get(ticket)
        if row is None or self.approved_redirect not in (None, str(row.params.redirect_uri)):
            return PlainTextResponse("这个授权页面已结束。若刚点过「允许」，请回原应用查看连接状态。"
                                     "若仍未连接，请从原应用重新发起连接。", status_code=403, headers=NO_STORE)
        notice = ""
        if entry is not None:
            if secrets.compare_digest(entry.encode(), self.owner_code.encode()):
                self.approved_redirect = str(row.params.redirect_uri)
                del self.pending[ticket]
                code = secrets.token_urlsafe(36)
                self.codes[code] = AuthorizationCode(
                    code=code, scopes=[self.scope], expires_at=min(time.time() + 120, self.invitation.expires_at),
                    client_id=row.client_id, code_challenge=row.params.code_challenge,
                    redirect_uri=row.params.redirect_uri, redirect_uri_provided_explicitly=row.params.redirect_uri_provided_explicitly,
                    subject=self.invitation.binding_id, resource=self.resource,
                )
                callback = construct_redirect_uri(self.approved_redirect, code=code, state=row.params.state)
                if request.headers.get("sec-fetch-mode") == "navigate" or "text/html" in request.headers.get("accept", "").lower():
                    # Finish the form navigation here. The registered relay can
                    # then redirect a normal top-level GET to the application.
                    target = escape(callback, quote=True)
                    return_label = "返回 Gemini" if GOOGLE_REDIRECT.fullmatch(self.approved_redirect) else "返回应用"
                    return HTMLResponse(
                        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
                        '<meta name="viewport" content="width=device-width, initial-scale=1">'
                        f'<meta http-equiv="refresh" content="0;url={target}"><title>{return_label}</title>'
                        f'</head><body><h1>授权已确认</h1><p>正在{return_label}完成连接。</p>'
                        f'<p>如果没有自动跳转，请点<a href="{target}" rel="noreferrer">{return_label}</a>。</p>'
                        '</body></html>',
                        headers={**NO_STORE, "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; base-uri 'none'; "
                                                            "frame-ancestors 'none'; form-action 'none'"},
                    )
                return RedirectResponse(callback, status_code=303, headers=NO_STORE)
            row.failures += 1
            if row.failures >= 5:
                del self.pending[ticket]
                return PlainTextResponse("请从自定义应用重新连接。", status_code=403, headers=NO_STORE)
            notice = "<p>确认码不匹配，请从本机邀请卡重新复制，并在本页重试。</p>"
        sources = "".join(f"<li>{escape(item.title)} · v{item.revision}（固定版本）</li>"
                          for item in self.invitation.sources)
        callback_host = urlsplit(str(row.params.redirect_uri)).netloc
        csp = f"default-src 'none'; form-action 'self' {urlsplit(str(row.params.redirect_uri)).scheme}://{callback_host}; frame-ancestors 'none'; base-uri 'none'"
        # Browsers send Origin: null on a form POST from a no-referrer document.
        # Keep the origin for this form's own POST and omit referrers to other sites.
        form_headers = {**NO_STORE, "Referrer-Policy": "same-origin",
                        "Content-Security-Policy": csp, "X-Content-Type-Options": "nosniff"}
        return HTMLResponse(
            "<!doctype html><html lang=zh-CN><meta charset=utf-8><title>TaskCarry 项目邀请</title>"
            f"<h1>{escape(self.invitation.consent_title)}</h1><p>项目　{escape(self.invitation.project_name)}</p>"
            f"<p>岗位　{escape(self.invitation.role_label)} · {escape(self.invitation.consent_access)}</p><ul>{sources}</ul>{notice}"
            "<form method=post><label>输入本机邀请卡上的确认码 "
            "<input type=password name=owner_code required autocomplete=off></label> "
            f'<button type="submit">{escape(self.invitation.consent_button)}</button></form></html>',
            headers=form_headers,
        )

    async def load_authorization_code(self, client, authorization_code):
        self._prune()
        code = self.codes.get(authorization_code)
        return code if code and code.client_id == client.client_id else None

    async def exchange_authorization_code(self, client, authorization_code):
        self._prune()
        code = self.codes.pop(authorization_code.code, None)
        if not code or code.client_id != client.client_id:
            raise TokenError("invalid_grant", "Request a new authorization code.")
        expiry = self.invitation.expires_at
        token = secrets.token_urlsafe(40)
        self.tokens[token] = AccessToken(token=token, client_id=client.client_id, scopes=[self.scope],
                                        expires_at=expiry, subject=code.subject, resource=self.resource)
        return OAuthToken(access_token=token, token_type="Bearer", scope=self.scope, expires_in=max(0, expiry - int(time.time())))

    async def load_refresh_token(self, client, refresh_token):
        return None

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        raise TokenError("invalid_grant", "Reconnect to this time-limited invitation.")

    async def load_access_token(self, token):
        self._prune()
        return self.tokens.get(token)

    async def revoke_token(self, token):
        self.tokens.pop(token.token, None)
