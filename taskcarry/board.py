"""A single-project loopback board. The browser and group reminders have independent lifetimes."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import threading
from urllib.parse import parse_qs, urlsplit
import webbrowser

from . import __version__
from .board_data import BoardData
from .conversation_capture import Capture
from .worker_tools import SCHEMAS as WORKER_SCHEMAS
from .feishu.windows_agent import change_reminders, reminder_status
from .store import GovernanceError
from .updates import Updates


ASSETS = {"/": ("index.html", "text/html"), "/board.css": ("board.css", "text/css"),
          "/board.js": ("board.js", "text/javascript"), "/browse.js": ("browse.js", "text/javascript"),
          "/taskcarry-mark.svg": ("taskcarry-mark.svg", "image/svg+xml"),
          "/taskcarry-icon.ico": ("taskcarry-icon.ico", "image/vnd.microsoft.icon")}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


def routes_status():
    exe = None
    if os.name == "nt" and os.environ.get("ProgramFiles"):
        installed = Path(os.environ["ProgramFiles"]) / "Tailscale" / "tailscale.exe"
        if installed.is_file():
            exe = str(installed)
    exe = exe or shutil.which("tailscale")
    if not exe:
        return {"state": "unavailable"}
    try:
        reply = subprocess.run([exe, "serve", "status", "--json"], stdin=subprocess.DEVNULL, capture_output=True,
                               timeout=4, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
        if len(reply.stdout) > 256 * 1024:
            return {"state": "unknown"}
        cfg = json.loads(reply.stdout)
        return _https_routes(cfg)
    except subprocess.TimeoutExpired:
        return {"state": "timeout"}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"state": "unknown"}


def _https_routes(cfg):
    # Report node HTTPS settings only. Never return hostnames, proxy targets or credentials.
    if not isinstance(cfg, dict) or not isinstance(cfg.get("Foreground", {}), dict):
        return {"state": "unknown"}
    hosts, public = set(), set()
    for part in (cfg, *cfg.get("Foreground", {}).values()):
        if not isinstance(part, dict):
            return {"state": "unknown"}
        tcp, web, funnel = (part.get(key, {}) for key in ("TCP", "Web", "AllowFunnel"))
        if not all(isinstance(value, dict) for value in (tcp, web, funnel)):
            return {"state": "unknown"}
        for host, site in web.items():
            port = host.rpartition(":")[2]
            handler = tcp.get(port)
            if not isinstance(handler, dict) or not isinstance(site, dict):
                return {"state": "unknown"}
            if handler.get("HTTPS") is True and site.get("Handlers"):
                hosts.add(host)
        public.update(host for host, allowed in funnel.items() if allowed is True)
    return {"state": "checked", "serve": bool(hosts - public), "funnel": bool(hosts & public)}


class BoardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, project, *, settings_enabled=True):
        self.data = BoardData(project)
        self.key = secrets.token_urlsafe(32)
        self.settings_enabled = settings_enabled
        self.settings_lock = threading.Lock()
        self._database = None
        super().__init__(("127.0.0.1", 0), BoardHandler)
        try:
            # Keep SQLite's WAL open between page requests. Closing the last
            # reader can otherwise race a worker opening the same database.
            # Autocommit leaves no snapshot or read lock between requests.
            self._database = sqlite3.connect(self.data.store.path.as_uri() + "?mode=ro", uri=True,
                                             isolation_level=None, check_same_thread=False)
            self._database.execute("SELECT 1 FROM records LIMIT 1").fetchall()
        except sqlite3.Error:
            self.server_close()
            raise
        self.authority = "127.0.0.1:" + str(self.server_port)
        self.origin = "http://" + self.authority

    def server_close(self):
        try:
            super().server_close()
        finally:
            if self._database is not None:
                self._database.close()
                self._database = None

    @property
    def url(self):
        # The fragment is read in the browser and removed from its address bar.
        return self.origin + "/#" + self.key

    def update_reminders(self, action, url, secret):
        return change_reminders(self.data.store.root, action, url, secret)


class BoardHandler(BaseHTTPRequestHandler):
    server_version = "TaskCarry"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, *args):
        pass

    def send_data(self, status, data, mime="application/json"):
        if mime == "application/json":
            data = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime if mime.startswith("image/") else mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def allowed(self, *, session=False, write=False):
        if self.headers.get_all("Host") != [self.server.authority]:
            return False
        if self.headers.get("Sec-Fetch-Site") == "cross-site" and (session or write):
            return False
        origin = self.headers.get("Origin")
        if (write or origin is not None) and origin != self.server.origin:
            return False
        token = self.headers.get("X-TaskCarry-Board", "")
        return not session or (token.isascii() and secrets.compare_digest(self.server.key, token))

    def do_GET(self):
        route = urlsplit(self.path)
        if not self.allowed(session=route.path not in ASSETS):
            return self.send_data(403, {"error": "access"})
        if route.path in ASSETS:
            file, mime = ASSETS[route.path]
            return self.send_data(200, resources.files("taskcarry").joinpath("board_assets", file).read_bytes(), mime)
        data = self.server.data
        try:
            params = {k: v[0] for k,v in parse_qs(route.query, max_num_fields=8, strict_parsing=True).items()}
            if route.path == "/api/board" and not params:
                result = data.brief()
                result.update(settings_enabled=self.server.settings_enabled and not result["standby"], runtime_version=__version__)
            elif route.path == "/api/page" and {"section", "page", "stamp"} <= set(params) <= {"section", "page", "stamp", "query", "owner", "state"}:
                result = data.brief(params["section"], int(params["page"]), int(params["stamp"]),
                                    query=params.get("query", ""), owner=params.get("owner", ""), state=params.get("state", ""))
            elif route.path == "/api/history" and set(params) == {"id", "rev", "sha", "page", "stamp"}:
                result = data.history({"reference_id": params["id"], "revision": int(params["rev"]),
                                       "content_sha256": params["sha"]}, int(params["page"]), int(params["stamp"]))
            elif route.path == "/api/source" and set(params) == {"id", "rev", "sha", "offset"}:
                result = data.preview({"reference_id": params["id"], "revision": int(params["rev"]),
                                       "content_sha256": params["sha"]}, int(params["offset"]))
            elif route.path == "/api/reminders" and not params:
                with data.snapshot():
                    pass
                result = reminder_status(data.store.root)
            elif route.path in ("/api/project_overview", "/api/project_history"):
                method = route.path.rsplit("/", 1)[-1]
                fields = WORKER_SCHEMAS[method]["properties"]
                if set(params) - set(fields) or any(k not in params for k in WORKER_SCHEMAS[method].get("required", [])):
                    raise ValueError("Unexpected query arguments")
                for k, v in list(params.items()):
                    rule = fields[k]
                    if rule.get("type") == "integer":
                        params[k] = int(v)
                        if not rule.get("minimum", 0) <= params[k] <= rule.get("maximum", 2**31-1):
                            raise ValueError("Invalid page")
                    elif "enum" in rule and v not in rule["enum"]:
                        raise ValueError("Invalid filter")
                result = data.channel.invoke(method, params)
            elif route.path == "/api/capture" and not params and self.server.settings_enabled:
                result = Capture(data.store.root).options()
            else:
                return self.send_data(404, {"error": "missing"})
            self.send_data(200, result)
        except GovernanceError as exc:
            self.send_data(409, {"error": exc.code})
        except (ValueError, TypeError):
            self.send_data(400, {"error": "invalid"})
        except (sqlite3.Error, OSError):
            self.send_data(503, {"error": "unavailable"})

    def do_POST(self):
        if not self.allowed(session=True, write=True):
            return self.send_data(403, {"error": "access"})
        if self.headers.get_content_type() != "application/json":
            return self.send_data(415, {"error": "format"})
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 2 <= length <= 8192:
                return self.send_data(413, {"error": "size"})
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected object")
            project = self.server.data
            with project.snapshot() as (_, cfg):
                active = cfg.get("recovery_writer_state", "active") == "active"
            if self.path == "/api/reminders" and self.server.settings_enabled and active:
                action = body.get("action")
                form = {"action", "url", "secret"} if action == "enable" else {"action"}
                if set(body) != form or not all(isinstance(v, str) for v in body.values()):
                    raise ValueError("Invalid settings")
                with self.server.settings_lock:
                    result = self.server.update_reminders(action, body.get("url", "").strip(), body.get("secret", ""))
            elif self.path == "/api/capture" and self.server.settings_enabled and active:
                fields = {"conversation_id", "action", "generation"}
                if (set(body) not in (fields, fields | {"owner"}) or type(body["generation"]) is not int
                        or not all(isinstance(body[k], str) and body[k] for k in body if k != "generation")):
                    raise ValueError("Invalid conversation setting")
                with self.server.settings_lock:
                    result = Capture(project.store.root).change(body["conversation_id"], body["action"],
                                                               body["generation"], body.get("owner"))
            elif self.path == "/api/discussion-notices" and self.server.settings_enabled and active and os.name == "nt":
                from .feishu.project_watch import ProjectWatch
                from .feishu.windows_agent import local_dir
                if set(body) != {"mode"} or body["mode"] not in ("off","mentions","all"):
                    raise ValueError("Invalid group preference")
                path = local_dir(project.store.root) / "subscription.sqlite3"
                if not path.is_file():
                    raise ValueError("Configure this project's robot first")
                with self.server.settings_lock:
                    watch = ProjectWatch(path)
                    cfg = watch.settings()
                    if not cfg or not cfg["sealed"] or cfg["project"] != project.project_id:
                        raise ValueError("Select the configured group")
                    watch.collect(project.store.root)
                    result = {"mode":watch.discussion_mode(cfg["sealed"],body["mode"])}
            elif self.path == "/api/routes" and not body:
                result = routes_status()
            elif self.path == "/api/release" and not body:
                report = Updates(project.store.root).check_running_release()
                candidate = report.get("candidate") or {}
                result = {"state": report["status"], "version": candidate.get("version"),
                          "confirmed": report.get("latest_verified", False), "checked_at": report["checked_at"],
                          "url": candidate.get("release_url") if candidate.get("identity_verified") else None}
            elif self.path == "/api/close" and not body:
                self.send_data(200, {"closed": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            else:
                return self.send_data(403, {"error": "unavailable"})
            self.send_data(200, result)
        except GovernanceError as exc:
            self.send_data(409, {"error": exc.code})
        except (ValueError, TypeError):
            self.send_data(400, {"error": "invalid"})
        except (sqlite3.Error, OSError, RuntimeError):
            self.send_data(503, {"error": "unavailable"})


def serve(project, *, open_browser=False, settings_enabled=True):
    with BoardServer(project, settings_enabled=settings_enabled) as server:
        config = server.data.store.get('config', 'project')
        if settings_enabled and config.get('recovery_writer_state', 'active') == 'active':
            Capture(server.data.store.root).resume_readers()
        if open_browser:
            # Some browser launchers wait for the first page to finish loading.
            threading.Thread(target=webbrowser.open, args=(server.url,), daemon=True).start()
        if os.isatty(1) or not open_browser:
            print(server.url, flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def launch(argv=None):
    """Desktop entry point. A shortcut may supply the existing project directory."""
    parser = argparse.ArgumentParser(description="Open a local TaskCarry project board")
    parser.add_argument("project", nargs="?", type=Path)
    parser.add_argument("--view-only", action="store_true")
    args = parser.parse_args(argv)
    project = args.project
    if project is None:
        from tkinter import filedialog
        selected = filedialog.askdirectory(title="选择已有 TaskCarry 项目的治理目录", mustexist=True)
        if not selected:
            return 0
        project = Path(selected)
    try:
        return serve(project, open_browser=True, settings_enabled=not args.view_only)
    except (GovernanceError, OSError, sqlite3.Error):
        from tkinter import messagebox
        messagebox.showerror("TaskCarry", "无法打开项目看板。请选择已有 TaskCarry 项目的治理目录。")
        return 1

