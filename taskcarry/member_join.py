"""Set up a local WorkBuddy worker from an invitation issued by its existing project."""
import hashlib
from contextlib import ExitStack
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .setup import atomic_write, encoded, safe_target, setup_lock
from .member_routing import (configuration_bytes, connector_path, host_directory, member_load_step, member_server,
                             parse_configuration, read_configuration, read_route, route_path,
                             workbuddy_scope, workspace_rule)


def fingerprint(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def checked_url(value):
    if not isinstance(value, str) or not value.isascii() or any(c.isspace() for c in value):
        raise ValueError("Use the HTTPS invitation URL supplied by your project manager.")
    url = urlsplit(value)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment or "\\" in value or not re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*/join", url.path)):
        raise ValueError("Use the HTTPS invitation ending in /join supplied by your project manager.")
    return url


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def exchange(url, confirmation=None):
    parsed = checked_url(url)
    # A tailnet address is reached directly from the admitted device. Keep the
    # host's ordinary proxy selection for other configured HTTPS providers.
    handlers = [NoRedirect()]
    if parsed.hostname.endswith(".ts.net"):
        handlers.append(ProxyHandler({}))
    headers = {"Accept": "application/json"}
    if confirmation:
        headers["TaskCarry-Confirm"] = confirmation
    request = Request(url, headers=headers, data=b"" if confirmation else None)
    try:
        with build_opener(*handlers).open(request, timeout=12) as response:
            raw = response.read(16385)
            if response.headers.get_content_type() != "application/json" or len(raw) > 16384:
                raise ValueError("The address did not return a TaskCarry invitation.")
            return json.loads(raw)
    except HTTPError as exc:
        raise ValueError(f"The project declined this invitation request (HTTP {exc.code}). Check the current invitation and device.") from None
    except (URLError, TimeoutError, OSError):
        raise ValueError("The project invitation is unreachable from this computer.") from None


def join_workspace(workspace, *, invitation, mode="plan", plan_id=None, settings_scope="auto",
                   edition="workbuddy", fetch=exchange, home=None):
    """Preview without local writes. Apply only a current plan in the selected workspace."""
    address = checked_url(invitation)
    root = Path(workspace).resolve(strict=True)
    if not root.is_dir() or root in {Path.home().resolve(), Path(root.anchor)} or root.name.casefold() in {".workbuddy", ".codex"}:
        raise ValueError("Select the working chat's project folder.")
    if mode not in {"plan", "execute"} or (mode == "execute" and not plan_id):
        raise ValueError("Preview the invitation, then execute with its plan_id.")
    response = fetch(invitation)
    if not isinstance(response, dict):
        raise ValueError("The project invitation is incomplete.")
    offer = response.get("offer")
    required = {"schema", "project", "project_id", "binding_id", "binding_revision", "role", "role_label", "task_id", "expires_at", "endpoint"}
    if not isinstance(offer, dict):
        raise ValueError("The project invitation is incomplete.")
    schema = offer.get("schema")
    join_by = offer.get("expires_at")
    if schema == "taskcarry.worker-invite.v1":
        if type(join_by) is not int:
            raise ValueError("The temporary project invitation needs an expiration time.")
        work_until = join_by
    elif schema == "taskcarry.worker-invite.v2":
        required.add("membership_expires_at")
        work_until = offer.get("membership_expires_at")
    else:
        raise ValueError("Unrecognized project invitation format.")
    now = time.time()
    if any(t is not None and (type(t) is not int or t <= now) for t in (join_by, work_until)):
        raise ValueError("The invitation or the assigned membership is no longer current.")
    if (set(offer) != required
            or offer.get("role") != "worker" or type(offer.get("binding_revision")) is not int or offer["binding_revision"] < 1
            or not all(isinstance(offer[k], str) and 0 < len(offer[k]) <= 256
                       for k in ("project", "project_id", "binding_id", "role_label", "task_id"))
            or offer.get("endpoint") != address._replace(path=address.path[:-4]+"mcp").geturl()
            or response.get("offer_id") != fingerprint(offer)):
        raise ValueError("The invitation does not describe a current worker at this same HTTPS origin.")
    server = member_server(offer["project_id"], offer["binding_id"])
    host = host_directory(edition, home)
    if root == host:
        raise ValueError("Open a work folder separate from the WorkBuddy settings directory.")
    identity = {k: offer[k] for k in ("project_id", "binding_id", "task_id", "role")}
    route_file = safe_target(root, route_path(server))
    rules = safe_target(root, "AGENTS.md")

    def prepare():
        prior = read_route(root, server)
        if prior and any(prior.get(k) != identity[k] for k in ("project_id", "binding_id", "role")):
            raise ValueError("The workspace route already belongs to a different member.")
        scope, reason = workbuddy_scope(settings_scope, prior, host, server)
        target = connector_path(root, host, scope)
        before_config = configuration_bytes(target)
        config = parse_configuration(before_config)
        other = dict(config)
        other["mcpServers"] = {k: v for k, v in config.get("mcpServers", {}).items() if k != server}
        if rules.exists() and (not rules.is_file() or rules.stat().st_size > 1024 * 1024):
            raise ValueError("Preserve the existing workspace instructions and review their format.")
        before_rule = rules.read_bytes() if rules.exists() else None
        after_rule = workspace_rule(before_rule, server)
        route = dict(identity, server=server, transport="https", settings_scope=scope, edition=edition)
        basis = [str(root), str(target), server, response["offer_id"], other, route, hashlib.sha256(after_rule).hexdigest()]
        return dict(scope=scope, reason=reason, target=target, config=config, before_config=before_config,
                    before_rule=before_rule, after_rule=after_rule, route=route, plan_id=fingerprint(basis))

    prepared = prepare()
    scope, plan = prepared["scope"], prepared["plan_id"]
    summary = {"project": offer["project"], "role": offer["role_label"], "role_ceiling": offer["role"],
               "project_id": offer["project_id"], "binding_id": offer["binding_id"], "task_id": offer["task_id"],
               "expires_at": join_by, "join_expires_at": join_by, "membership_expires_at": work_until,
               "server": server, "settings_scope": scope, "scope_reason": prepared["reason"],
               "configuration_visibility": "all_user_workspaces" if scope == "user" else "this_workspace",
               "target": str(prepared["target"]), "route": route_path(server), "workspace_rule": "AGENTS.md"}
    if response.get("chat_sharing") == "taskcarry.workbuddy.visible-turns.v1":
        summary["conversation_setup"] = {"action":"workbuddy_chat", "server":server,
                                         "sharing_default":"off", "conversation_id":"auto", "settings_scope":scope,
                                         "edition":edition}
    if mode == "plan":
        return {**summary, "plan_id": plan, "state": "planned", "effects_executed": False}
    if plan != plan_id:
        raise ValueError("The project invitation or local settings changed. Preview again.")
    approved = fetch(invitation, response["offer_id"])
    if not isinstance(approved, dict) or approved.get("offer_id") != response["offer_id"]:
        raise ValueError("The project invitation changed. Preview again.")
    token = approved.get("access_token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise ValueError("The project did not issue a valid session credential.")
    entry = {"type": "streamableHttp", "url": offer["endpoint"], "headers": {"Authorization": "Bearer " + token}}
    with ExitStack() as locks:
        locks.enter_context(setup_lock(root))
        if scope == "user":
            locks.enter_context(setup_lock(host))
        current = prepare()
        if current["plan_id"] != plan:
            raise ValueError("Local settings changed. Preview again.")
        target, config, route = current["target"], current["config"], current["route"]
        servers = config.setdefault("mcpServers", {})
        if server in servers and servers[server] != entry:
            raise ValueError("An existing server entry differs. Preserve it and review the connection.")
        changes = []
        if server not in servers:
            servers[server] = entry
            changes.append((target, current["before_config"], encoded(config) + b"\n"))
        if current["before_rule"] != current["after_rule"]:
            changes.append((rules, current["before_rule"], current["after_rule"]))
        if read_route(root, server) != route:
            changes.append((route_file, route_file.read_bytes() if route_file.exists() else None, encoded(route)))
        applied = []
        try:
            for path, before, after in changes:
                if (path.read_bytes() if path.exists() else None) != before:
                    raise ValueError("A destination changed. Preview again.")
                atomic_write(path, after)
                applied.append((path, before, after))
            if read_configuration(target) != config or read_route(root, server) != route:
                raise ValueError("The saved member connection changed. Review it before connecting.")
        except Exception:
            for path, before, after in reversed(applied):
                if path.exists() and path.read_bytes() == after:
                    if before is None:
                        path.unlink()
                    else:
                        atomic_write(path, before)
            raise
    return {**summary, "state": "configured", "effects_executed": bool(changes), "native_loading_verified": False,
            "next_step": member_load_step(server, "taskcarry_assignment")}
