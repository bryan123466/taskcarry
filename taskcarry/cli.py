"""One JSON command interface shared with the MCP adapter."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ACTIONS = (
    "init", "status", "agenda", "task", "checkpoint", "restore", "artifact", "experience",
    "workspace", "submit", "reconcile", "adopt", "doctor", "setup", "mcp",
    "upgrade", "observe", "run", "issue", "fix", "identify", "context", "governance", "connect",
    "codex", "update_source", "update_check", "update_assess", "onboarding", "schedule_plan", "preserve",
    "identity", "cycle", "facts", "source_scan", "workbench", "recovery", "transfer", "discovery", "endpoint", "join_worker", "member_verify", "workbuddy_chat", "board",
)
from .worker_tools import SCHEMAS as WORKER_SCHEMAS
ACTIONS += tuple(WORKER_SCHEMAS)


class ArgumentError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ArgumentError(message)


def envelope_error(exc):
    return {"ok": False, "error": {
        "code": getattr(exc, "code", "INVALID_ARGUMENT" if isinstance(exc, (ValueError, TypeError)) else "INTERNAL_ERROR"),
        "message": getattr(exc, "message", str(exc)),
        "details": getattr(exc, "details", None),
    }}


def main(argv=None):
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = Parser(description="TaskCarry: project-local governance")
    parser.add_argument("--project", required=True, help="Explicit governance project directory")
    parser.add_argument("--binding", help="Trusted member identity for a restricted endpoint")
    parser.add_argument("--role", choices=['reader', 'worker', 'governor'], help="Maximum role for this endpoint")
    parser.add_argument("--project-id", help="Optional expected stable project identity for a restricted endpoint")
    parser.add_argument("--offline", action="store_true", help="Use a pinned local Git view/outbox instead of a live project control")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="Open the local board in your browser")
    parser.add_argument("--view-only", action="store_true", help="Show the board without changing local reminder settings")
    parser.add_argument("action", choices=ACTIONS)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--json", dest="arguments_json", help="Action arguments as a JSON object")
    source.add_argument("--input", type=Path, help="UTF-8 JSON file containing action arguments")
    try:
        args = parser.parse_args(argv)
        if args.action == "board":
            if any((args.binding, args.role, args.project_id, args.offline, args.input, args.arguments_json is not None)):
                raise ArgumentError("Open the board locally for one explicit project directory")
            from .board import serve
            return serve(Path(args.project), open_browser=args.open_browser, settings_enabled=not args.view_only)
        if args.open_browser or args.view_only:
            raise ArgumentError("--open and --view-only are board options")
        if bool(args.binding) != bool(args.role) or args.project_id and not args.binding:
            raise ArgumentError('--binding and --role must be supplied together; --project-id requires both')
        if args.offline and args.binding:
            raise ArgumentError('An offline endpoint uses its reviewed connection identity, not a caller override')
        caller = None
        if args.binding:
            from .worker_channel import Caller
            caller = Caller(args.binding, args.role, args.project_id)
        if args.action == "mcp":
            if args.input is not None or args.arguments_json is not None:
                raise ArgumentError("MCP takes its requests on stdin, not --json or --input")
            from .mcp import serve
            return serve(Path(args.project), caller=caller, offline=args.offline)
        text = args.arguments_json or "{}"
        if args.input is not None:
            if args.input.stat().st_size > 1024 * 1024:
                raise ArgumentError("Input JSON exceeds the 1 MiB limit")
            text = args.input.read_text(encoding="utf-8-sig")
        if len(text.encode("utf-8")) > 1024 * 1024:
            raise ArgumentError("Input JSON exceeds the 1 MiB limit")
        arguments = json.loads(text)
        if not isinstance(arguments, dict):
            raise ArgumentError("Action arguments must be a JSON object")
        if args.action == "join_worker":
            if caller is not None or args.offline:
                raise ArgumentError("Use the local working chat's directory to accept a project invitation")
            from .member_join import join_workspace
            if set(arguments) - {"invitation", "mode", "plan_id", "edition", "settings_scope"}:
                raise ArgumentError("Choose an invitation, settings scope, edition, mode and reviewed plan_id")
            result = join_workspace(Path(args.project), **arguments)
        elif args.action == "member_verify":
            if caller is not None or args.offline or set(arguments) != {"server", "observed"}:
                raise ArgumentError("Provide the workspace connection name and its native role readback")
            from .member_routing import verify_member
            result = verify_member(Path(args.project), **arguments)
        elif args.action == "workbuddy_chat":
            if caller is not None or args.offline:
                raise ArgumentError("Configure the selected local WorkBuddy conversation from its working folder")
            if set(arguments) - {"mode", "server", "conversation_id", "settings_scope", "edition", "plan_id"}:
                raise ArgumentError("Choose the member, native conversation, settings scope and reviewed plan")
            from .workbuddy_setup import configure
            result = configure(Path(args.project), **arguments)
        elif args.offline:
            from .exchange_contracts import offline_invoke
            result = offline_invoke(Path(args.project), args.action, arguments)
        elif args.action == "setup":
            if caller is not None:
                raise ArgumentError('Restricted endpoints cannot change client configuration')
            from .setup import configure
            result = configure(Path(args.project), **arguments)
        else:
            from .api import invoke
            result = invoke(Path(args.project), args.action, arguments, caller=caller)
        output, exit_code = {"ok": True, "result": result}, 0
    except Exception as exc:
        output, exit_code = envelope_error(exc), 1
    sys.stdout.write(json.dumps(output, ensure_ascii=False) + "\n")
    return exit_code
