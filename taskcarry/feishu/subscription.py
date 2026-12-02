"""Observe selected committed project shares and deliver one notice per revision.

The project ledger is opened read-only. Delivery attempts belong to the
operator's separate subscription, so a network failure cannot undo a share.
"""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from .review_sets import MAX_SET_FILES, completed_sets


def project_connection(control):
    path = (Path(control) / ".taskcarry" / "state.sqlite3").resolve(strict=True)
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def last_sequence(db):
    return db.execute("SELECT coalesce(max(sequence),0) FROM events").fetchone()[0]


def discussion_events(db, project, after, end, mode):
    if mode not in ("mentions", "all"):
        return []
    kind = "discussion_attention" if mode == "mentions" else "discussion_shared"
    result = []
    for seq, raw in db.execute("SELECT sequence,payload FROM events WHERE kind=? AND sequence>? AND sequence<=? ORDER BY sequence",
                               (kind,after,end)):
        value = json.loads(raw)
        if value.get("project_id") == project:
            result.append({**value, "event_kind":"discussion", "sequence":seq,
                           "event_id":"discussion:" + value["sha256"]})
    return result


def visible_discussion(db, event, project):
    """Only an explicitly enrolled internal group receives discussion metadata."""
    from taskcarry.worker_channel import fingerprint
    if event.get("project_id") != project:
        return None
    key = event["topic_id"]
    pair = db.execute("SELECT v.value,c.value FROM records v JOIN records c ON c.collection='discussion_topics' AND c.key=? "
                      "WHERE v.collection='discussion_versions' AND v.key=?",(key,f"{key}:{event['revision']}")).fetchone()
    if not pair:
        return None
    version, current = map(json.loads,pair)
    if fingerprint(version) != event["sha256"] or version["author"] != event["actor"]:
        return None
    for ref in version["sources"] + current["sources"]:
        owner = db.execute("SELECT json_extract(value,'$.owner_binding_id') FROM records WHERE collection='worker_sources' "
                           "AND key=?", (ref["reference_id"],)).fetchone()
        if not owner or not visible_version(db, project, owner[0], ref):
            return None
    return version


def visible_version(db, project_id, actor, ref):
    """An old worker_source event may mean a private save or a revocation."""
    rid, revision = ref["reference_id"], ref["revision"]
    pair = db.execute(
        "SELECT v.value,c.value FROM records v JOIN records c ON c.collection='worker_sources' AND c.key=? "
        "WHERE v.collection='worker_versions' AND v.key=?", (rid, f"source:{rid}:{revision}")
    ).fetchone()
    if not pair:
        return None
    version, current = map(json.loads, pair)
    if any((s["project_id"], s["owner_binding_id"], s["visibility"], s["state"])
           != (project_id, actor, "project", "active") for s in (version, current)):
        return None
    digest = version["content_sha256"]
    if version["revision"] != revision or ref.get("content_sha256", digest) != digest:
        return None
    return version


def publications(control, project_id, after, selected=None, *, window=None, discussions="off"):
    """Read one committed snapshot. Prefer a single batch event over its child records."""
    groups = []
    legacy = {}
    grouped = set()
    with closing(project_connection(control)) as db:
        db.execute("BEGIN")
        end = last_sequence(db)
        if end < after:
            raise ValueError("Project history no longer contains the subscription cursor.")
        # Read through a set crossing the page boundary and any competing
        # legacy manifest that overlaps it. The cursor still advances by events.
        query = ("SELECT sequence,kind,payload FROM events WHERE sequence>? AND sequence<=? "
                 "AND kind IN ('worker_source','project_sources_shared') ORDER BY sequence LIMIT ?")
        rows = [(seq, kind, json.loads(raw)) for seq, kind, raw in db.execute(
            query, (after, end, window + 2 * MAX_SET_FILES if window else -1))]
        sets = completed_sets(db, project_id, rows, window)
        if window and len(rows) > window:
            head = {(e["actor"], e["id"], e["revision"]) for _, kind, e in rows[:window] if kind == "worker_source"}
            take = window
            for i, (_, kind, e) in enumerate(rows[window:], window):
                if kind == "project_sources_shared" and any(
                        (e["actor"], r["reference_id"], r["revision"]) in head for r in e["references"]):
                    take = i + 1
                    break
            for first, last, _ in sets:
                if first < take:
                    take = max(take, last + 1)
            rows = rows[:take]
            end = rows[-1][0]
        # Keep each original event for visibility checks and partial selections.
        # The verified set receipt suppresses only the member versions it covers.
        batch_rows = [(rows[last][0], "completed_source_share_set", event)
                      for _, last, event in sets if last < len(rows)]
        rows.extend(batch_rows)
        for seq, kind, event in rows:
            actor = event["actor"]
            if kind == "worker_source":
                refs = [{"reference_id": event["id"], "revision": event["revision"]}]
                event_id = f"legacy:{actor}:{event['id']}:{event['revision']}"
            else:
                if event["project_id"] != project_id:
                    continue
                refs = event["references"]
                event_id = event["event_id"]
            group = {"event_id": event_id, "event_kind": kind, "sequence": seq, "actor": actor, "refs": []}
            for ref in refs:
                key = (actor, ref["reference_id"], ref["revision"])
                if selected is not None and key not in selected:
                    continue
                source = visible_version(db, project_id, actor, ref)
                if source is None:
                    continue
                group["refs"].append({k: source[k] for k in ("reference_id", "revision", "content_sha256")})
                if kind == "worker_source":
                    legacy[key] = group
                else:
                    grouped.add(key)
            if kind != "worker_source" and group["refs"]:
                groups.append(group)
        if selected is None:
            groups.extend(discussion_events(db, project_id, after, end, discussions))
    groups.extend(group for key, group in legacy.items() if key not in grouped)
    return end, sorted(groups, key=lambda group: group["sequence"])


def matching_shares(control, project_id, after, targets):
    """Return only the actor/version selections of a finite trial."""
    selected = {(t["actor"], t["reference_id"], t["revision"]): t for t in targets}
    _, groups = publications(control, project_id, after, selected)
    return [{**selected[group["actor"], ref["reference_id"], ref["revision"]],
             "sha256": ref["content_sha256"], "sequence": group["sequence"], "event_kind": group["event_kind"]}
            for group in groups for ref in group["refs"]]


def notice(item):
    return (f"TaskCarry 资料共享 · {item['label']}\n"
            f"{item['reference_id']} · 第 {item['revision']} 版 · 指纹 {item['sha256'][:8]}\n"
            "可在项目工作台查看。")


class DeliveryLog:
    """One file per subscription. Claim before POST, never replay an ambiguous result."""

    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS attempts (actor TEXT, reference_id TEXT, "
                       "revision INTEGER, sha256 TEXT, sequence INTEGER, event_kind TEXT, "
                       "state TEXT, code INTEGER, utc TEXT, PRIMARY KEY(actor,reference_id,revision))")

    def deliver(self, item, send, *, retry_rejected=False):
        key = (item["actor"], item["reference_id"], item["revision"])
        with closing(sqlite3.connect(self.path)) as db:
            with db:
                stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
                claim = db.execute("INSERT OR IGNORE INTO attempts VALUES(?,?,?,?,?,?,'unknown',NULL,?)",
                                   (*key, item["sha256"], item["sequence"], item["event_kind"], stamp))
                if claim.rowcount == 0 and retry_rejected:
                    claim = db.execute("UPDATE attempts SET state='unknown',code=NULL,utc=? "
                                       "WHERE actor=? AND reference_id=? AND revision=? AND sha256=? AND state='rejected'",
                                       (stamp, *key, item["sha256"]))
                if claim.rowcount != 1:
                    return None
            # A crash or timeout can leave an unknown result. Re-running the
            # subscription must not send a second copy to the same group.
            result = send(notice(item))
            with db:
                db.execute("UPDATE attempts SET state=?,code=? WHERE actor=? AND reference_id=? AND revision=?",
                           (result["state"], result.get("provider_code", result.get("http_status")), *key))
            return result

    def receipts(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM attempts ORDER BY sequence")]
