"""Run the optional Gemini web connection for one existing project assignment."""
import argparse
import json
from pathlib import Path
import secrets
import sys
import time
from urllib.parse import urlsplit

from .reader import ReaderInvitation, SharedText
from .review import ReviewInvitation


def invitation_from_profile(profile):
    """Build a bounded invitation from the project owner's local configuration."""
    if not isinstance(profile, dict):
        raise ValueError("The web profile must be a JSON object.")
    data = profile.copy()
    mode = data.pop("mode", None)
    common = {"control", "project_id", "project_name", "binding_id", "binding_revision",
              "role_label", "task_id", "workspace_id", "expires_at", "sources"}
    if mode == "reader":
        cls = ReaderInvitation
        allowed = common
    elif mode == "reviewer":
        cls = ReviewInvitation
        allowed = common | {"draft_reference_id", "handback_id", "instructions"}
        data.setdefault("include_project_map", False)
        allowed.add("include_project_map")
        if type(data["include_project_map"]) is not bool:
            raise ValueError("Use true or false for include_project_map.")
    else:
        raise ValueError("Choose reader or reviewer for this web invitation.")
    if data.keys() != allowed:
        raise ValueError("The profile fields do not match the selected invitation mode.")
    if type(data["expires_at"]) is not int or time.time() >= data["expires_at"]:
        raise ValueError("Choose a future Unix timestamp for the web invitation.")
    if type(data["binding_revision"]) is not int or data["binding_revision"] < 1:
        raise ValueError("Select the current binding revision.")
    if not isinstance(data["sources"], list):
        raise ValueError("Provide an array of frozen source references.")
    try:
        data["control"] = Path(data["control"])
        data["sources"] = tuple(SharedText(**item) for item in data["sources"])
        return cls(**data)
    except (TypeError, AttributeError) as exc:
        raise ValueError("Invalid field type or source reference in the web profile.") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True, help="Private JSON prepared by the project manager")
    parser.add_argument("--origin", required=True, help="Public HTTPS origin forwarded to this connection")
    parser.add_argument("--port", type=int, required=True, help="Local loopback port")
    parser.add_argument("--approval-code-file", type=Path, help="Read an owner-generated random code from a private local file for unattended startup")
    args = parser.parse_args()
    if urlsplit(args.origin).scheme != "https" or not 1 <= args.port <= 65535:
        parser.error("Provide an HTTPS origin and a valid loopback port.")
    if not args.approval_code_file and not sys.stdout.isatty():
        parser.error("Start in a local terminal to view the approval code, or use --approval-code-file.")

    try:
        import uvicorn
        from .server import create_app
    except ImportError:
        parser.exit(2, "Install this wheel with its [https] extra in the serving environment.\n")
    try:
        invitation = invitation_from_profile(json.loads(args.profile.read_text(encoding="utf-8-sig")))
        code = (args.approval_code_file.read_text(encoding="utf-8-sig").strip()
                if args.approval_code_file else secrets.token_urlsafe(24))
        app = create_app(args.origin, invitation, code)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Cannot start this web invitation: {exc}\n")
    print(f"Gemini MCP URL: {args.origin}/mcp", flush=True)
    if not args.approval_code_file:
        print(f"Enter this code only in the project's browser approval form: {code}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False,
                access_log=False, server_header=False)


if __name__ == "__main__":
    main()
