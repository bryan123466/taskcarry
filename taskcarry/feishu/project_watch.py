"""Durable, opt-in notification subscription. All writes go to the local listener state."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from time import time

from .display import format_notice, group_names, label, notice_fields, registered_name
from .subscription import last_sequence, project_connection, publications, visible_version, visible_discussion
import hashlib


class ProjectWatch:
    def __init__(self, database, *, inspect_only=False):
        self.database = database
        self.inspect_only = inspect_only
        if inspect_only:
            return
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS settings(
                    id INTEGER PRIMARY KEY CHECK(id=1), project TEXT NOT NULL, enabled INTEGER NOT NULL,
                    position INTEGER NOT NULL, generation INTEGER NOT NULL, sealed BLOB,
                    heartbeat REAL, last_error TEXT);
                CREATE TABLE IF NOT EXISTS notices(
                    id TEXT PRIMARY KEY, seq INTEGER NOT NULL, event TEXT NOT NULL,
                    state TEXT NOT NULL, code INTEGER, attempted_at REAL, finished_at REAL);
                CREATE INDEX IF NOT EXISTS notices_due ON notices(state,seq);
                CREATE TABLE IF NOT EXISTS discussion_preferences(group_key TEXT PRIMARY KEY, mode TEXT NOT NULL);
            """)
            if "finished_at" not in {r["name"] for r in db.execute("PRAGMA table_info(notices)")}:
                db.execute("ALTER TABLE notices ADD COLUMN finished_at REAL")

    def connect(self):
        if self.inspect_only:
            db = sqlite3.connect(self.database.resolve().as_uri() + "?mode=ro", timeout=8, uri=True)
        else:
            db = sqlite3.connect(self.database, timeout=8)
        db.row_factory = sqlite3.Row
        return db

    def settings(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT * FROM settings WHERE id=1").fetchone()

    def discussion_mode(self, sealed, update=None):
        if not sealed:
            return "off"
        group = hashlib.sha256(sealed).hexdigest()
        with closing(self.connect()) as db, db:
            if update is not None:
                if update not in ("off","mentions","all"):
                    raise ValueError("Unknown discussion notice preference.")
                db.execute("INSERT OR REPLACE INTO discussion_preferences VALUES(?,?)", (group,update))
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='discussion_preferences'").fetchone():
                return "off"
            row = db.execute("SELECT mode FROM discussion_preferences WHERE group_key=?", (group,)).fetchone()
            return row[0] if row else "off"

    def enable(self, control, project, sealed, *, replace=False):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
            if old and old["project"] != project:
                raise ValueError("This subscription belongs to a different project.")
            if old and old["enabled"] and not replace:
                return
            with closing(project_connection(control)) as source:
                position = last_sequence(source)
            db.execute("UPDATE notices SET state='skipped' WHERE state='pending'")
            db.execute("INSERT OR REPLACE INTO settings VALUES(1,?,1,?,?,?,NULL,NULL)",
                       (project, position, old["generation"] + 1 if old else 1, sealed))

    def disable(self, *, forget=False):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE settings SET enabled=0,generation=generation+1,heartbeat=NULL,last_error=NULL, "
                       "sealed=CASE WHEN ? THEN NULL ELSE sealed END WHERE id=1", (forget,))
            db.execute("UPDATE notices SET state='skipped' WHERE state='pending'")

    def collect(self, control):
        sub = self.settings()
        if not sub or not sub["enabled"]:
            return
        position, events = publications(control, sub["project"], sub["position"], window=128,
                                        discussions=self.discussion_mode(sub["sealed"]))
        if position == sub["position"]:
            return
        with closing(self.connect()) as db, db:
            guard = db.execute("UPDATE settings SET position=? WHERE id=1 AND enabled=1 AND generation=? AND position=?",
                               (position, sub["generation"], sub["position"]))
            if guard.rowcount:
                db.executemany("INSERT OR IGNORE INTO notices(id,seq,event,state) VALUES(?,?,?,'pending')",
                               [(e["event_id"], e["sequence"], json.dumps(e, ensure_ascii=False)) for e in events])

    def transmit_one(self, control, generation, send):
        with closing(self.connect()) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT n.id,n.event,s.project,s.sealed FROM notices n JOIN settings s ON s.id=1 "
                                 "WHERE n.state='pending' AND s.enabled=1 AND s.generation=? ORDER BY n.seq LIMIT 1",
                                 (generation,)).fetchone()
                if not row:
                    return None
                event = json.loads(row["event"])
                names = group_names(Path(self.database).parent, row["project"], row["sealed"])
                with closing(project_connection(control)) as source:
                    source.execute("BEGIN")
                    discussion = None
                    if event["event_kind"] == "discussion" and self.discussion_mode(row["sealed"]) != "off":
                        discussion = visible_discussion(source,event,row["project"])
                    versions = [v for r in event.get("refs",[]) if (v := visible_version(source, row["project"], event["actor"], r))]
                    worker, items = notice_fields(source, event["actor"], versions, names)
                    governor_set = (len(versions) > 1 and
                                    registered_name(source, "worker_bindings", event["actor"], "role") == "governor")
                if not versions and not discussion:
                    db.execute("UPDATE notices SET state='skipped' WHERE id=?", (row["id"],))
                    return "skipped"
                # A crash after the request leaves an honest ambiguous result.
                db.execute("UPDATE notices SET state='unknown',attempted_at=? WHERE id=?", (time(), row["id"]))
            if discussion:
                title = label(discussion["title"]) or "项目讨论"
                text = (f"{worker} 更新了讨论《{title}》\n第 {discussion['revision']} 版 · 指纹 {event['sha256'][:8]}"
                        "\n可在项目看板的讨论纪要查看。")
            else:
                text = format_notice(control, worker, items, len(versions),
                                     use_document_titles=names.get("use_document_titles") is True, governor_set=governor_set)
            result = send(text)
            with db:
                db.execute("UPDATE notices SET state=?,code=?,finished_at=? WHERE id=?",
                           (result["state"], result.get("provider_code", result.get("http_status")), time(), row["id"]))
            return result["state"]

    def health(self, error=None):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE settings SET heartbeat=?,last_error=? WHERE id=1 AND enabled=1 AND "
                       "(heartbeat IS NULL OR heartbeat<? OR last_error IS NOT ?)",
                       (time(), error, time() - 30, error))

    def counts(self):
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT state,count(*) FROM notices GROUP BY state"))

    def last_success(self):
        with closing(self.connect()) as db:
            return db.execute("SELECT max(finished_at) FROM notices WHERE state='accepted'").fetchone()[0]
