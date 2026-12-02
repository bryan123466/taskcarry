"""Display names for a group's notifications. Keep locators separate from titles."""
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re

from taskcarry.core import _linked, read_file_bytes
from taskcarry.store import GovernanceError


def names_path(directory, sealed):
    # Replacing the recipient creates a new sealed blob. A different group
    # must opt into its own titles instead of inheriting the old group's choices.
    return directory / ("display-names-" + hashlib.sha256(sealed).hexdigest()[:20] + ".json")


def group_names(directory, project, sealed):
    """A local group's aliases never grant access to a source or follow it to another project."""
    try:
        data = json.loads(read_file_bytes(names_path(directory, sealed), max_bytes=128 * 1024))
    except (OSError, ValueError, GovernanceError):
        return {}
    return data if isinstance(data, dict) and data.get("project_id") == project else {}


def label(value):
    if not isinstance(value, str) or len(value) > 96 or not value.isprintable():
        return ""
    # Feishu gets one plain label, never a mention, link, filesystem path or credential assignment.
    if re.search(r"[@<>\\/]|(?:https?:|file:|www\.)|(?:bearer\s+|(?:token|password|secret|authorization|密钥|密码|口令)\s*[=:：])",
                 value, re.IGNORECASE):
        return ""
    return value.strip()


def lookup(names, section, key):
    entries = names.get(section)
    return entries.get(key) if isinstance(entries, dict) else None


def readable_id(key):
    return re.sub(r"[-_.]+", " ", key).strip() or key


def registered_name(db, collection, key, field):
    row = db.execute("SELECT json_extract(value,?) FROM records WHERE collection=? AND key=?",
                     ("$." + field, collection, key)).fetchone()
    return label(row[0]) if row else ""


def document_title(control, version):
    """Older publishers have no title field. Use only an explicit first H1 of this exact shared snapshot."""
    digest = version["content_sha256"]
    if version["media_type"] != "text/markdown" or version["size"] > 512 * 1024 or not re.fullmatch("[0-9a-f]{64}", digest):
        return ""
    objects = Path(control) / ".taskcarry" / "objects"
    try:
        if _linked(objects) or _linked(objects.parent):
            return ""
        data = read_file_bytes(objects / digest, max_bytes=512 * 1024)
        if len(data) != version["size"] or hashlib.sha256(data).hexdigest() != digest:
            return ""
        lines = BytesIO(data.removeprefix(b'\xef\xbb\xbf'))
        first = next((line.rstrip(b"\r\n") for line in lines if line.strip()), b"")
        if not first.startswith(b"# ") or len(first) > 400:
            return ""
        return label(first[2:].decode("utf-8").strip())
    except (OSError, UnicodeError, GovernanceError):
        return ""


def notice_fields(db, actor, versions, names):
    """Resolve ledger metadata inside the read snapshot. File reads and formatting happen after it closes."""
    worker = (label(lookup(names, "workers", actor)) or registered_name(db, "worker_bindings", actor, "display_name")
              or readable_id(actor))
    items = []
    for version in versions[:8]:
        rid, task_id = version["reference_id"], version["task_id"]
        source = lookup(names, "sources", rid)
        source = source if isinstance(source, dict) else {}
        task = label(source.get("task")) or label(lookup(names, "tasks", task_id))
        if not task and names.get("use_task_titles") is True:
            task = registered_name(db, "tasks", task_id, "title")
        items.append({"version": version, "task": task or readable_id(task_id),
                      "title": label(version.get("display_title")) or label(source.get("title"))})
    return worker, items


def format_notice(control, worker, items, total, *, use_document_titles=False, governor_set=False):
    titles = []
    for item in items:
        v = item["version"]
        title = item["title"]
        if not title and use_document_titles:
            title = document_title(control, v)
        if not title:
            path = v.get("origin", {}).get("path", "")
            kind = "配图" if v["media_type"].startswith("image/") else "资料"
            title = label(PurePosixPath(path).name) or f"{readable_id(v['reference_id'])}（{kind}）"
        locator = f"{v['reference_id']} · 第 {v['revision']} 版 · 指纹 {v['content_sha256'][:8]}"
        titles.append((item["task"], title, locator))
    if total == 1:
        task, title, locator = titles[0]
        verb = "共享了" if items[0]["version"]["revision"] == 1 else "更新了"
        return f"{worker} {verb}《{title}》\n任务 · {task}\nTaskCarry 资料共享 · {locator}"
    if governor_set:
        lines = [f"{worker}｜本轮治理更新（{total} 份资料）"]
        for task, title, locator in titles:
            lines.extend([f"• {task} · 《{title}》", f"  {locator}"])
    else:
        lines = [f"{worker} 共享了 {total} 份资料"]
        tasks = {}
        for task, title, locator in titles:
            tasks.setdefault(task, []).append((title, locator))
        for task, artifacts in tasks.items():
            lines.append(f"任务 · {task}")
            for title, locator in artifacts:
                lines.extend([f"• 《{title}》", f"  {locator}"])
    remainder = f"另有 {total - len(items)} 份资料，" if total > len(items) else ""
    lines.append(f"TaskCarry 资料共享 · {remainder}可在项目工作台查看。")
    return "\n".join(lines)
