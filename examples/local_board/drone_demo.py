"""Create a synthetic drone project for the local board in an unused directory."""
import argparse
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taskcarry.api import invoke
from taskcarry.core import Core
from taskcarry.worker_channel import Caller


def create_demo(root, language="zh", *, review_set=False):
    if language not in ("zh", "en"):
        raise ValueError("Use zh or en for the example content.")
    def phrase(zh, en):
        return en if language == "en" else zh
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("Choose an empty directory for the synthetic board project.")
    control = root / "control"
    Core.initialize(control, phrase("无人机演示项目", "Vision Drone Demo"))
    core = Core(control)
    pid = core.source()["source_id"]

    def execute(action, args, actor=None):
        plan = invoke(control, action, {"mode": "plan", **args}, caller=actor)
        return invoke(control, action, {"mode": "execute", "plan_id": plan["plan_id"]}, caller=actor)

    def header(rev):
        return {"contract_version": 1, "revision": rev, "project_id": pid}

    members = (
        ("development", phrase("研发", "Engineering"), "viewer-status", phrase("画面状态与提示", "Camera status prompts"), "active",
         phrase("根据产品反馈修订画面提示。", "Revise camera prompts after product feedback.")),
        ("product", phrase("产品验收", "Product review"), "acceptance", phrase("产品验收", "Product acceptance"), "waiting",
         phrase("用第 2 版复核两个画面状态。", "Check both camera states against revision 2.")),
        ("review", phrase("独立复核", "Independent review"), "walkthrough", phrase("体验走查", "Viewer walkthrough"), "complete",
         phrase("已共享首次观众的走查记录。", "The first-time viewer's notes have been shared.")),
    )
    for member, label, task, title, state, next_step in members:
        work = root / member
        work.mkdir()
        core.task(task, title, member, state)
        role = {**header(1), "binding_id": member, "display_name": label, "role": "worker",
                "state": "active", "read_project_shared": True, "share_project": True,
                "assignments": [{"workspace_id": member, "task_id": task,
                    "write_actions": ["progress", "checkpoint", "handback", "read_receipt", "experience_note", "experience_feedback"]}]}
        execute("worker_binding", {"record": role, "expected_revision": 0,
                "workspaces": [{"workspace_id": member, "path": str(work)}]})
        actor = Caller(member, "worker", pid)
        execute("worker_report", {"workspace_id": member, "task_id": task, "report_id": member + "-progress",
                                  "kind": "progress", "summary": title, "next_step": next_step}, actor)

    def share(owner, task, key, title, text, rev=1):
        f = root / owner / (key + ".md")
        f.write_text("# " + title + "\n\n" + text + "\n", encoding="utf-8")
        return execute("source_share", {"reference_id": key, "task_id": task, "workspace_id": owner,
                   "expected_revision": rev - 1, "visibility": "project", "media_type": "text/markdown",
                   "display_title": title, "path": f.name}, Caller(owner, "worker", pid))["reference"]

    prompt_title = phrase("画面状态提示", "Camera status prompts")
    def deliver(owner, task, handback, refs, rev, summary, next_step):
        actor = Caller(owner, "worker", pid)
        card = invoke(control, "worker_brief", {"section": "tasks", "task_id": task}, caller=actor)
        record = {**header(rev), "handback_id": handback, "binding_id": owner,
                  "task_id": task, "workspace_id": owner, "kind": "document",
                  "state": "submitted", "summary": summary, "next_step": next_step, "sources": refs,
                  "basis": {"binding_revision": 1, "task_fingerprint": card["items"][0]["task_fingerprint"]}}
        execute("worker_handback", {"expected_revision": rev - 1, "record": record}, actor)

    original = share("development", "viewer-status", "viewer-status", prompt_title,
                     phrase("第一版区分收到画面和本拍缺帧两种状态。", "Revision one distinguishes a received image from a missing frame."))
    deliver("development", "viewer-status", "viewer-copy-review", [original], 1, prompt_title,
            phrase("请产品核对画面提示。", "Ask Product review to check the camera prompts."))
    audit = share("product", "acceptance", "acceptance-notes", phrase("首轮产品验收记录", "First product review"),
                  phrase("已核对第 1 版的空帧、缺帧与恢复提示。更改措辞后需要复核新版本。",
                         "Empty, missing and recovered frames were checked in revision one. Recheck the revised wording."))
    execute("worker_disposition", {"record": {**header(1), "disposition_id": "first-receipt",
            "actor_binding_id": "local-governor", "handback_id": "viewer-copy-review",
            "handback_revision": 1, "verdict": "received", "summary": phrase("第 1 版已收件。", "Revision one received."),
            "sources": [original, audit]}, "expected_revision": 0})
    walkthrough = share("review", "walkthrough", "viewer-walkthrough", phrase("首次观众走查记录", "First-time viewer walkthrough"),
                        phrase("观众只看画面下方的提示，记录能否分清画面缺失与画面有效。",
                               "The viewer used the caption to distinguish a missing image from a valid frame."))
    updated = share("development", "viewer-status", "viewer-status", prompt_title,
                    phrase("本拍未收到画面，障碍情况未知。\n\n本拍已收到画面，未检测到障碍。\n\n本轮交由产品验收复核这两句提示。",
                           "No image received. Obstacles unknown.\n\nImage received. No obstacles detected.\n\nProduct review will check both captions."), 2)
    deliver("development", "viewer-status", "viewer-copy-review", [updated, audit, walkthrough], 2, prompt_title,
            phrase("请产品验收复核本轮更新的两句画面提示。", "Product review will check the two updated camera prompts."))
    note = {**header(1), "experience_id": "frame-copy-recheck", "owner_binding_id": "product",
            "task_id": "acceptance", "workspace_id": "product", "scope": "task", "state": "active",
            "problem": phrase("画面提示改了，原来的验收还能沿用吗？", "Does an earlier review cover a changed camera prompt?"),
            "suggestion": phrase("提示文案有改动时，重新核对缺帧与有效空帧两种状态。", "Recheck missing and valid empty frames when the wording changes."),
            "applies_when": [{"key": "scenario", "equals": phrase("画面状态验收", "Camera status review")}],
            "exclusions": [{"key": "change", "equals": phrase("仅排版", "Layout only")}],
            "reevaluate_when": [{"key": "change", "equals": phrase("提示文案变更", "Wording changed")}],
            "bound_versions": [original], "evidence_refs": [audit],
            "change_reason": phrase("同一场景的文案修订需复核。", "Recheck revised prompts in the same scene.")}
    execute("experience_note", {"record": note, "expected_revision": 0}, Caller("product", "worker", pid))
    if review_set:
        core.task("viewer-status", phrase(
            "画面状态与提示：逐拍核对空帧、缺帧和恢复画面时的提示文字与颜色，让首次使用者也能判断当前状态",
            "Camera status prompts: check text and colors for empty, missing and recovered frames with a first-time viewer"))
        core.task("acceptance", phrase("产品验收：核对每一拍的可见提示", "Product acceptance: verify the on-screen prompt for each frame"))
        core.task("lighting-check", phrase(
            "受光线变化影响时核对无人机在墙面、货架和门口的画面提示、恢复提示与记录",
            "Check camera prompts, recovery messages and logs near walls, shelves and doorways as the lighting changes"))
        files = []
        for key, revision, title, body in (
            ("viewer-status", 3, prompt_title, phrase("补记第 3 拍画面恢复时的状态。", "Record camera recovery at frame three.")),
            ("frame-checklist", 1, phrase("逐拍验收表", "Frame-by-frame review checklist"),
             phrase("逐拍核对有效空帧、缺帧和恢复提示。", "Check the prompts for a valid empty frame, missing frames and recovery.")),
            ("status-colors", 1, phrase("两种画面状态的色标", "Camera status color key"),
             phrase("绿色表示收到画面，琥珀色表示本拍缺帧。", "Green marks a received frame. Amber marks a missing frame.")),
        ):
            source_path = root / "development" / (key + ".md")
            source_path.write_text("# " + title + "\n\n" + body + "\n", encoding="utf-8")
            files.append({"reference_id": key, "workspace_id": "development", "task_id": "viewer-status",
                          "path": source_path.name, "expected_revision": revision - 1, "visibility": "project",
                          "media_type": "text/markdown", "display_title": title})
        author = Caller("development", "worker", pid)
        plan = invoke(control, "source_share_set", {"mode": "plan", "files": files}, caller=author)
        invoke(control, "source_share_set", {"mode": "execute", "plan_id": plan["plan_id"]}, caller=author)
        shared = {f["reference_id"]: {k: f[k] for k in ("reference_id", "revision", "content_sha256")}
                  for f in plan["files"]}
        for owner, task, ref, received in (
            ("development", "viewer-status", shared["frame-checklist"], False),
            ("development", "viewer-status", shared["status-colors"], True),
            ("product", "acceptance", audit, True),
            ("review", "walkthrough", walkthrough, True),
        ):
            handback = ref["reference_id"] + "-handoff"
            deliver(owner, task, handback, [ref], 1, phrase("本轮记录", "Review notes"),
                    phrase("核对所附版次。", "Review the attached revision."))
            if received:
                execute("worker_disposition", {"expected_revision": 0, "record": {
                    **header(1), "disposition_id": handback + "-receipt", "actor_binding_id": "local-governor",
                    "handback_id": handback, "handback_revision": 1, "verdict": "received",
                    "summary": phrase("第 1 版已收件。", "Revision one received."), "sources": [ref]}})
    return control


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--language", choices=("zh", "en"), default="zh")
    parser.add_argument("--review-set", action="store_true", help="Include the four tasks and five submissions shown in the board guide.")
    opts = parser.parse_args()
    print(create_demo(opts.directory, opts.language, review_set=opts.review_set))

