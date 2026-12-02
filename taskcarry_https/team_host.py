"""Start the optional loopback application for an approved private team worker."""
import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

from .reader import SharedText
from .team import ServePeer, TeamInvitation, create_team_app


def profile_key(profile_path):
    """Keep the key next to the manager's private profile across service restarts."""
    path = profile_path.with_suffix(profile_path.suffix + ".key")
    if not path.exists():
        fd, temporary = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(secrets.token_bytes(32))
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:  # A concurrent start already installed a complete key.
                pass
        finally:
            os.unlink(temporary)
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError("The local invitation key is invalid. Review the private profile.")
    return key


def make_team_app(profile, origin, whois, *, audit=None, key=None):
    if "expires_at" in profile:
        if "join_expires_at" in profile or type(profile["expires_at"]) is not int:
            raise ValueError("Provide one enrollment deadline for the existing grant.")
        join_by = profile["expires_at"]
        work_until = profile.get("membership_expires_at", join_by)
    else:
        join_by = profile.get("join_expires_at")
        work_until = profile.get("membership_expires_at")
    if any(t is not None and (type(t) is not int or t <= 0) for t in (join_by, work_until)):
        raise ValueError("Use a positive Unix timestamp or null for each team deadline.")
    member = TeamInvitation(
        Path(profile["control"]), profile["project_id"], profile["project_name"], profile["binding_id"],
        profile["binding_revision"], profile["role_label"], profile["task_id"], profile["workspace_id"],
        work_until, tuple(SharedText(**item) for item in profile["sources"]),
        profile["reference_id"], profile["handback_id"], profile["instructions"], True, profile["workbench_id"],
        join_expires_at=join_by)
    if not member.control.is_absolute() or not member.access_active():
        raise ValueError("Choose an active worker grant for the original project.")
    peer = ServePeer(profile["target_node"], str(profile["target_owner"]), frozenset(profile["target_ips"]), whois)
    if not peer.addresses:
        raise ValueError("Select the intended tailnet device before opening the invitation.")
    # The same private grant survives a restart; a change of recipient, origin
    # or role grant derives a different credential. The client cannot choose it.
    token = None
    if key is not None:
        if len(key) != 32:
            raise ValueError("Configure the invitation's private key.")
        grant = member.offer(origin)
        if "expires_at" in profile:
            # A manager may extend an already-enrolled worker's term. Keep
            # checking the original device, role and previously issued secret.
            grant.pop("membership_expires_at", None)
            grant.update(schema="taskcarry.worker-invite.v1", expires_at=profile["expires_at"])
        else:
            # The service enforces the current terms independently of the
            # installed member credential.
            grant.pop("expires_at")
            grant.pop("membership_expires_at", None)
            grant["schema"] = "taskcarry.team-grant.v2"
        basis = [grant, peer.node_id, peer.user_id, member.workspace_id, member.draft_reference_id,
                 member.handback_id, [item.reference() for item in member.sources]]
        signed = hmac.digest(key, json.dumps(basis, sort_keys=True, separators=(",", ":")).encode(), "sha256")
        token = base64.urlsafe_b64encode(signed).decode("ascii").rstrip("=")
    digest = hashlib.sha256(token.encode("ascii")).digest() if token else bytes.fromhex(profile["token_digest"])
    return create_team_app(origin, member, digest, peer, audit=audit, enrollment_token=token)


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description="Serve an existing worker's device-bound project invitation.")
    parser.add_argument("--profile", type=Path, required=True, help="Local profile prepared by the existing project manager")
    parser.add_argument("--origin", required=True, help="The private Tailscale Serve HTTPS origin, including its port")
    parser.add_argument("--port", required=True, type=int, help="Local loopback port for Tailscale Serve")
    args = parser.parse_args()
    profile = json.loads(args.profile.read_text(encoding="utf-8-sig"))

    def whois(address):
        try:
            result = subprocess.run(["tailscale", "whois", "--json", address], capture_output=True, check=True, timeout=5)
            return json.loads(result.stdout)
        except (ValueError, OSError, subprocess.SubprocessError):
            return {}

    app = make_team_app(profile, args.origin, whois, key=profile_key(args.profile))
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False, server_header=False)


if __name__ == "__main__":
    main()
