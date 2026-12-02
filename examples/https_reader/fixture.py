"""Create a disposable project with one invited text and one separate project-shared text."""
from pathlib import Path
import secrets

from taskcarry.api import invoke
from taskcarry.core import Core
from taskcarry.worker_channel import Caller
from taskcarry_https.reader import ReaderInvitation, SharedText


def execute(control, action, args, caller=None):
    plan = invoke(control, action, {"mode": "plan", **args}, caller=caller)
    return invoke(control, action, {"mode": "execute", "plan_id": plan["plan_id"]}, caller=caller)


def make_fixture(directory: Path, expires_at: int):
    directory.mkdir(parents=True, exist_ok=False)
    control = directory / "control"
    name = "星图展台协作演练"
    Core.initialize(control, name)
    core = Core(control)
    project_id = core.source()["source_id"]
    for label, task, role in (("studio", "prepare-guide", "worker"), ("guest", "review-guide", "reader")):
        workspace = directory / label
        workspace.mkdir()
        core.task(task, "准备导览卡" if role == "worker" else "核对导览卡", label)
        record = {"contract_version": 1, "project_id": project_id, "revision": 1, "binding_id": label,
                  "role": role, "state": "active", "read_project_shared": True, "share_project": role == "worker",
                  "assignments": [{"task_id": task, "workspace_id": label,
                                   "write_actions": ["handback"] if role == "worker" else []}]}
        execute(control, "worker_binding", {"record": record, "expected_revision": 0,
                                            "workspaces": [{"workspace_id": label, "path": str(workspace)}]})
    marker = "STAR-" + secrets.token_hex(6).upper()
    sources = (("visitor-guide", "展台导览卡", "当入口灯亮起，请先到蓝色指引牌报到。\n本次读回校验词为 " + marker),
               ("internal-note", "内部备料单", "这是单独共享给项目内部的合成对照资料。"))
    references = []
    for ref_id, title, document in sources:
        filename = ref_id + ".md"
        (directory / "studio" / filename).write_bytes((f"# {title}\n\n{document}\n").encode())
        result = execute(control, "source_share", {"reference_id": ref_id, "task_id": "prepare-guide",
                         "workspace_id": "studio", "path": filename, "visibility": "project",
                         "expected_revision": 0, "media_type": "text/markdown"}, Caller("studio", "worker", project_id))
        references.append(SharedText(title, **result["reference"]))
    invite = ReaderInvitation(control, project_id, name, "guest", 1, "导览卡校对员", "review-guide", "guest",
                              expires_at, (references[0],))
    return invite, references[1], marker
