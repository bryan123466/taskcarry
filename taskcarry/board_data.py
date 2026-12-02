"""Read a bounded, project-shared view for the human at the local computer."""
from __future__ import annotations

from contextlib import contextmanager
import base64
from functools import lru_cache
import hashlib
import json
import re

from . import experience_storage
from .core import _linked
from .experience_notes import ExperienceNotes
from .feishu.display import document_title
from .identification import source
from .project_collaboration import ProjectCollaboration
from .store import GovernanceError
from .worker_channel import WorkerChannel, fail


PAGE = 12
PREVIEW_LIMIT = 64 * 1024
IMAGE_LIMIT = 4 * 1024 * 1024
TEXT_TYPES = {"text/plain", "text/markdown", "application/json"}
SOURCE_FLAGS = "json_extract(value,'$.visibility')='project' AND json_extract(value,'$.state')='active'"
SECTIONS = ("tasks", "members", "sources", "reviews", "experience")
STATES = {"tasks": {"open", "active", "waiting", "paused", "complete"},
          "experience": {"current", "proposed", "active", "paused", "retired"},
          "reviews": {"open", "pending", "needs_revision", "needs_decision", "received", "technically_received"}}
OPEN_REVIEW = "(verdict IS NULL OR verdict IN ('needs_revision','needs_decision'))"

# Older publishers record individual source events. A matching batch supersedes those rows.
SHARE_FEED = """WITH batched AS (
    SELECT e.sequence seq,e.created_at at,j.key pos,json_extract(j.value,'$.reference_id') id,
           json_extract(j.value,'$.revision') rev,json_extract(j.value,'$.content_sha256') sha
    FROM events e JOIN json_each(e.payload,'$.references') j
    WHERE e.kind='project_sources_shared' AND json_extract(e.payload,'$.project_id')=?),
    shares AS (SELECT * FROM batched UNION ALL
        SELECT e.sequence,e.created_at,0,json_extract(e.payload,'$.id'),json_extract(e.payload,'$.revision'),NULL
        FROM events e LEFT JOIN batched b ON b.id=json_extract(e.payload,'$.id') AND b.rev=json_extract(e.payload,'$.revision')
        WHERE e.kind='worker_source' AND b.seq IS NULL),
    visible AS (SELECT s.*,v.value FROM shares s CROSS JOIN records c ON c.collection='worker_sources' AND c.key=s.id
        CROSS JOIN records v ON v.collection='worker_versions' AND v.key='source:'||s.id||':'||s.rev
        WHERE json_extract(c.value,'$.project_id')=? AND json_extract(c.value,'$.project_id')=json_extract(v.value,'$.project_id')
        AND (s.sha IS NULL OR s.sha=json_extract(v.value,'$.content_sha256'))
        AND json_extract(c.value,'$.visibility')='project' AND json_extract(c.value,'$.state')='active'
        AND json_extract(v.value,'$.visibility')='project' AND json_extract(v.value,'$.state')='active') """


def fields(value, *names):
    return {name: value.get(name) for name in names}


def source_fields(value):
    return fields(value, "reference_id", "revision", "content_sha256", "display_title",
                  "task_id", "owner_binding_id", "media_type", "size")

def raster_dimensions(data, mime):
    if mime == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if mime == "image/jpeg" and data.startswith(b"\xff\xd8"):
        pos = 2
        while pos + 4 <= len(data) and data[pos] == 255:
            marker = data[pos + 1]
            if marker == 255:
                pos += 1
                continue
            size = int.from_bytes(data[pos+2:pos+4], "big")
            if size < 2 or pos + 2 + size > len(data) or marker in (0xDA, 0xD9):
                break
            if marker in (0xC0, 0xC1, 0xC2) and size >= 8:
                return int.from_bytes(data[pos+7:pos+9], "big"), int.from_bytes(data[pos+5:pos+7], "big")
            pos += 2 + size
    return 0, 0


class SharedChannel(WorkerChannel):
    """Use the original source/version rules, with project visibility at both ends."""
    def _source(self, reference):
        original = super()._source(reference)
        current = self.store.get("worker_sources", reference["reference_id"])
        if any(r.get("visibility") != "project" or r.get("state") != "active" or
               r.get("project_id") != self.project_id for r in (original, current)):
            fail("BOARD_SOURCE_UNAVAILABLE", "This revision is unavailable in the project board.")
        return original


class BoardExperience(ExperienceNotes):
    def feedback_visible(self, record):
        return record.get("visibility", "task") != "self" and super().feedback_visible(record)


class BoardData:
    def __init__(self, project):
        self.channel = SharedChannel(project)
        self.channel._auth("source_read")
        self.store = self.channel.store
        self.identity = self.channel.core.source()
        self.project_id = self.identity["source_id"]
        @lru_cache(maxsize=256)
        def shared_title(digest, mime, size):
            return document_title(self.store.root, {"content_sha256": digest, "media_type": mime, "size": size})
        self.shared_title = shared_title

    @staticmethod
    def _task_title(db, task_id):
        row = db.execute("SELECT json_extract(value,'$.title') FROM records WHERE collection='tasks' AND key=?",
                         (task_id,)).fetchone()
        return row[0] if row and row[0] else task_id

    def _source_fields(self, value, db=None):
        info = source_fields(value)
        if not info["display_title"]:
            info["display_title"] = self.shared_title(info["content_sha256"], info["media_type"], info["size"]) or None
        if db is not None:
            info["task_title"] = self._task_title(db, info["task_id"])
        return info

    def _search_title(self, raw):
        record = json.loads(raw)
        if (record.get("project_id") == self.project_id and record.get("visibility") == "project"
                and record.get("state") == "active" and record.get("reference_id")):
            return (self._source_fields(record)["display_title"] or "").casefold()
        return ""

    @contextmanager
    def snapshot(self):
        with self.store._connect(readonly=True) as db:
            self.store._local.connection = db
            try:
                cfg = self.store.get("config", "project") or {}
                ident = source(self.store.root, cfg)
                if (cfg.get("schema_version") != 1 or ident["source_id"] != self.project_id or
                        ident.get("replica_id") != self.identity.get("replica_id")):
                    fail("BOARD_PROJECT_CHANGED", "Reopen the intended project.")
                yield db, cfg
            finally:
                self.store._local.connection = None

    def brief(self, section=None, page=0, stamp=None, *, query="", owner="", state=""):
        if section is not None and section not in SECTIONS or not 0 <= page <= 1_000_000:
            raise ValueError("Invalid page")
        if len(query) > 160 or len(owner) > 160 or ((query or owner) and section != "sources"):
            raise ValueError("Invalid search")
        if state and state not in STATES.get(section, ()):
            raise ValueError("Invalid state")
        with self.snapshot() as (db, cfg):
            last = db.execute("SELECT sequence,created_at FROM events ORDER BY sequence DESC LIMIT 1").fetchone()
            sequence, updated = last or (0, None)
            if stamp is not None and stamp != sequence:
                fail("BOARD_CHANGED", "Refresh to read the latest project snapshot.")
            if section:
                return self._section(db, section, page, query.strip(), owner, state)
            result = {"project": cfg["name"], "standby": cfg.get("recovery_writer_state") == "standby",
                      "updated_at": updated, "stamp": sequence}
            for name in SECTIONS:
                result[name] = self._section(db, name, 0)
            result["recent"] = self._recent(db, result["sources"]["items"])
            result["owners"] = [dict(id=key, name=name or key) for key, name in db.execute("""
                SELECT DISTINCT json_extract(s.value,'$.owner_binding_id'),json_extract(b.value,'$.display_name')
                FROM records s LEFT JOIN records b ON b.collection='worker_bindings'
                    AND b.key=json_extract(s.value,'$.owner_binding_id')
                WHERE s.collection='worker_sources' AND json_extract(s.value,'$.project_id')=?
                    AND json_extract(s.value,'$.state')='active' AND json_extract(s.value,'$.visibility')='project'
                ORDER BY 2,1""", [self.project_id])]
            return result

    def _recent(self, db, fallback):
        # Group only the members of the same committed share event, including its exact older versions.
        rows = db.execute(SHARE_FEED + """, batches AS (SELECT DISTINCT seq FROM visible ORDER BY seq DESC LIMIT 5)
            SELECT seq,at,value FROM visible JOIN batches USING(seq) ORDER BY seq DESC,pos""",
            [self.project_id, self.project_id])
        groups = {}
        for seq, at, raw in rows:
            groups.setdefault(seq, {"at": at, "items": []})["items"].append(self._source_fields(json.loads(raw), db))
        result = list(groups.values())
        for item in fallback:
            if len(result) >= 5:
                break
            if not item["published_at"]:
                result.append({"at": None, "items": [item]})
        return result

    def _section(self, db, section, page, query="", owner="", state=""):
        if section == "reviews":
            return self._reviews(db, page, state)
        collection = {"sources": "worker_sources", "members": "worker_bindings",
                      "tasks": "tasks", "experience": "experience_notes"}[section]
        where = "r.collection=?"
        params = [collection]
        if section != "tasks":
            where += " AND json_extract(r.value,'$.project_id')=?"
            params.append(self.project_id)
        if section == "sources":
            where += " AND " + SOURCE_FLAGS
            if query:
                db.create_function("board_search_title", 1, self._search_title)
                where += " AND (instr(lower(r.key),lower(?)) OR instr(board_search_title(r.value),?))"
                params.extend([query, query.casefold()])
            if owner:
                where += " AND json_extract(r.value,'$.owner_binding_id')=?"
                params.append(owner)
        if state == "open":
            where += " AND json_extract(r.value,'$.state') IN ('active','waiting')"
        elif state == "current":
            where += " AND json_extract(r.value,'$.state')!='retired'"
        elif state:
            where += " AND json_extract(r.value,'$.state')=?"
            params.append(state)
        total = db.execute("SELECT count(*) FROM records r WHERE " + where, params).fetchone()[0]
        metadata = {"total": total, "page": page, "more": (page + 1) * PAGE < total, "items": []}
        if section == "experience":
            try:
                index_ready = experience_storage.ready(self.store)
            except GovernanceError as exc:
                if exc.code not in ("EXPERIENCE_INDEX_INCOMPLETE", "EXPERIENCE_SCHEMA_UNSUPPORTED"):
                    raise
                index_ready = False
            if not index_ready:
                return {**metadata, "available": False}
        if section == "sources":
            # Old projects may predate the committed shared-event feed.
            query = SHARE_FEED + """, published AS (SELECT id,rev,max(seq) seq,at FROM visible GROUP BY id,rev)
                SELECT r.value,p.at FROM records r LEFT JOIN published p ON
                    p.id=r.key AND p.rev=json_extract(r.value,'$.revision')
                WHERE """ + where + " ORDER BY p.seq DESC,r.key"
            params = [self.project_id, self.project_id, *params]
        else:
            ordering = ("CASE json_extract(r.value,'$.state') WHEN 'active' THEN 0 WHEN 'waiting' THEN 1 "
                        "WHEN 'proposed' THEN 1 WHEN 'paused' THEN 2 ELSE 3 END, " if section in ("tasks", "experience") else "")
            query = "SELECT r.value,NULL FROM records r WHERE " + where + " ORDER BY " + ordering + "r.key"
        rows = db.execute(query + " LIMIT ? OFFSET ?", [*params, PAGE, page * PAGE]).fetchall()
        records = [(json.loads(raw), published_at) for raw, published_at in rows]
        if section == "members":
            unnamed = {v["binding_id"] for v, _ in records if not v.get("display_name")}
            legacy_names = ProjectCollaboration(self.channel).published_role_labels(db, unnamed)
        for value, published_at in records:
            if section == "tasks":
                item = fields(value, "task_id", "title", "state", "latest_checkpoint", "next_step", "workstream")
            elif section == "members":
                item = fields(value, "binding_id", "display_name", "role", "state")
                key = item["binding_id"]
                item["role_label"] = item["display_name"] or legacy_names.get(key, key)
                item["tasks"] = [a["task_id"] for a in value["assignments"]]
                item["task_titles"] = [self._task_title(db, task_id) for task_id in item["tasks"]]
            elif section == "sources":
                item = {**self._source_fields(value, db), "published_at": published_at}
            else:
                item = self._experience(db, value)
            metadata["items"].append(item)
        return metadata

    def _public_refs(self, record, db=None):
        refs = record.get("sources", [])
        if not refs:
            return None
        try:
            return [self._source_fields(self.channel._source(ref), db) for ref in refs]
        except GovernanceError:
            return None

    def _reviews(self, db, page, state=""):
        # Select visible handbacks before counting/pagination. A later private revision
        # or withdrawal also removes the reference from historical review summaries.
        sql = """SELECT r.value FROM records r WHERE r.collection='worker_handbacks'
            AND json_extract(r.value,'$.project_id')=? AND json_extract(r.value,'$.state')='submitted'
            AND json_array_length(r.value,'$.sources')>0 AND NOT EXISTS (
              SELECT 1 FROM json_each(r.value,'$.sources') j WHERE NOT EXISTS (
                SELECT 1 FROM records c JOIN records v ON v.collection='worker_versions' AND
                 v.key='source:'||c.key||':'||json_extract(j.value,'$.revision')
                WHERE c.collection='worker_sources' AND c.key=json_extract(j.value,'$.reference_id')
                 AND json_extract(c.value,'$.project_id')=json_extract(r.value,'$.project_id')
                 AND json_extract(v.value,'$.project_id')=json_extract(r.value,'$.project_id')
                 AND json_extract(c.value,'$.visibility')='project' AND json_extract(c.value,'$.state')='active'
                 AND json_extract(v.value,'$.visibility')='project' AND json_extract(v.value,'$.state')='active'
                 AND json_extract(v.value,'$.content_sha256')=json_extract(j.value,'$.content_sha256')))"""
        with_status = """WITH visible AS (""" + sql + """), matched AS (
          SELECT h.value,(SELECT json_extract(d.value,'$.verdict') FROM records d
            WHERE d.collection='worker_dispositions'
              AND json_extract(d.value,'$.project_id')=json_extract(h.value,'$.project_id')
              AND json_extract(d.value,'$.handback_id')=json_extract(h.value,'$.handback_id')
              AND json_extract(d.value,'$.handback_revision')=json_extract(h.value,'$.revision')
            ORDER BY d.key LIMIT 1) verdict FROM visible h) """
        selection = {"open": " WHERE " + OPEN_REVIEW, "pending": " WHERE verdict IS NULL"}.get(state)
        params = [self.project_id]
        if selection is None:
            selection = " WHERE verdict=?" if state else ""
            if state:
                params.append(state)
        count, pending = db.execute(with_status + "SELECT count(*),count(*) FILTER (WHERE " + OPEN_REVIEW +
                                    ") FROM matched" + selection, params).fetchone()
        rows = db.execute(with_status + "SELECT value,verdict FROM matched" + selection + " ORDER BY "
                          + OPEN_REVIEW + " DESC, "
                          "json_extract(value,'$.handback_id') LIMIT ? OFFSET ?",
                          [*params, PAGE, page * PAGE]).fetchall()
        items = []
        for raw, verdict in rows:
            record = json.loads(raw)
            previous = db.execute("""SELECT value FROM records WHERE collection='worker_versions'
                AND key GLOB 'disposition:*'
                AND json_extract(value,'$.project_id')=? AND json_extract(value,'$.handback_id')=?
                AND json_extract(value,'$.handback_revision')<? AND json_extract(value,'$.verdict')
                IN ('received','technically_received') AND NOT EXISTS (
                    SELECT 1 FROM records newer WHERE newer.collection='worker_versions'
                    AND newer.key GLOB 'disposition:*'
                    AND json_extract(newer.value,'$.disposition_id')=json_extract(records.value,'$.disposition_id')
                    AND json_extract(newer.value,'$.handback_revision')=json_extract(records.value,'$.handback_revision')
                    AND json_extract(newer.value,'$.revision')>json_extract(records.value,'$.revision'))
                ORDER BY json_extract(value,'$.handback_revision') DESC LIMIT 1""",
                [self.project_id, record["handback_id"], record["revision"]]).fetchone()
            prior = None
            if previous:
                old = json.loads(previous[0])
                history = self.store.get("worker_versions", "handback:" + record["handback_id"] + ":" + str(old["handback_revision"]))
                if history and self._public_refs(history):
                    prior = fields(old, "handback_revision", "verdict")
            items.append({**fields(record, "handback_id", "binding_id", "task_id", "revision", "next_step", "summary"),
                          "task_title": self._task_title(db, record["task_id"]),
                          "sources": self._public_refs(record, db), "verdict": verdict, "previous": prior})
        return {"total": count, "pending": pending, "page": page, "more": (page + 1) * PAGE < count, "items": items}

    def history(self, ref, page, stamp):
        if not 0 <= page <= 1_000_000:
            raise ValueError("Invalid history page")
        with self.snapshot() as (db, _):
            self.channel._source(ref)
            if stamp != db.execute("SELECT coalesce(max(sequence),0) FROM events").fetchone()[0]:
                fail("BOARD_CHANGED", "Refresh to read the latest project snapshot.")
            rows = db.execute("""SELECT value FROM records WHERE collection='worker_versions'
                AND key GLOB 'source:*' AND json_extract(value,'$.reference_id')=?
                AND json_extract(value,'$.project_id')=? AND """ + SOURCE_FLAGS +
                " ORDER BY json_extract(value,'$.revision') DESC LIMIT ? OFFSET ?",
                [ref["reference_id"], self.project_id, PAGE + 1, page * PAGE]).fetchall()
            items = [self._source_fields(json.loads(row[0]), db) for row in rows[:PAGE]]
            by_revision = {(s["revision"], s["content_sha256"]): s for s in items}
            for item in items:
                item["receipts"] = []
            if items:
                # The source revision and the handback revision are independent counters.
                records = db.execute("""SELECT h.value,json_extract(j.value,'$.revision'),json_extract(j.value,'$.content_sha256')
                    FROM records h JOIN json_each(h.value,'$.sources') j
                    WHERE h.collection='worker_versions' AND h.key GLOB 'handback:*'
                    AND json_extract(h.value,'$.project_id')=? AND json_extract(h.value,'$.state')='submitted'
                    AND json_extract(j.value,'$.reference_id')=?
                    AND json_extract(j.value,'$.revision') BETWEEN ? AND ?
                    ORDER BY json_extract(h.value,'$.revision') DESC,h.key""",
                    [self.project_id, ref["reference_id"], items[-1]["revision"], items[0]["revision"]])
                for raw, rev, sha in records:
                    entry = by_revision.get((rev, sha))
                    if entry is None:
                        continue
                    handback = json.loads(raw)
                    hid = handback["handback_id"]
                    current = self.store.get("worker_handbacks", hid)
                    if not current or current["state"] != "submitted" or not self._public_refs(current) or not self._public_refs(handback):
                        continue
                    if len(entry["receipts"]) >= PAGE:
                        entry["more_receipts"] = True
                        continue
                    match = db.execute("""SELECT json_extract(value,'$.verdict') FROM records
                        WHERE collection='worker_versions' AND key GLOB 'disposition:*'
                        AND json_extract(value,'$.project_id')=? AND json_extract(value,'$.handback_id')=?
                        AND json_extract(value,'$.handback_revision')=? ORDER BY json_extract(value,'$.revision') DESC LIMIT 1""",
                        [self.project_id, hid, handback["revision"]]).fetchone()
                    entry["receipts"].append({"handback_id": hid, "revision": handback["revision"],
                                              "verdict": match[0] if match else None})
            return {"items": items, "more": len(rows) > PAGE, "page": page}

    def _experience(self, db, note):
        engine = BoardExperience(self.channel)
        assessed = engine.assessed(note, {})
        if assessed.get("content_withheld"):
            return {**fields(note, "experience_id", "state", "revision"),
                    "withheld": True, "applicability": "unknown"}
        basis = []
        for ref in note.get("bound_versions", []):
            historical = self.channel._source(ref)
            current = self.store.get("worker_sources", ref["reference_id"])
            basis.append({**self._source_fields(historical), "current_revision": current["revision"]})
        readable = db.execute("""SELECT value FROM records WHERE collection='experience_feedback'
            AND json_extract(value,'$.experience_id')=? AND json_extract(value,'$.note_revision')=?
            AND coalesce(json_extract(value,'$.visibility'),'task')!='self' ORDER BY key LIMIT 65""",
            [note["experience_id"], note["revision"]]).fetchall()
        feedback = [record for (value,) in readable[:64] if engine.feedback_readable(record := json.loads(value))]
        return {**fields(note, "experience_id", "state", "scope", "task_id", "revision", "problem", "suggestion",
                         "applies_when", "exclusions", "exclusion_groups", "reevaluate_when"),
                **fields(assessed, "applicability", "review_needed", "reason_codes", "feedback_warning", "missing_evidence"),
                "basis": basis,
                "feedback_count": len(feedback),
                "feedback": [fields(item, "owner_binding_id", "outcome", "summary") for item in feedback[:5]],
                "feedback_limited": len(readable) > 64}

    def _related_lessons(self, db, ref):
        found = db.execute("""SELECT n.value FROM records n WHERE n.collection='experience_notes'
            AND json_extract(n.value,'$.project_id')=? AND json_extract(n.value,'$.state')='active'
            AND EXISTS (SELECT 1 FROM json_each(n.value,'$.bound_versions') b
                WHERE json_extract(b.value,'$.reference_id')=?
                UNION ALL SELECT 1 FROM json_each(n.value,'$.evidence_refs') e
                WHERE json_extract(e.value,'$.reference_id')=?) ORDER BY n.key""",
            [self.project_id, ref["reference_id"], ref["reference_id"]])
        result = []
        for (raw,) in found:
            note = json.loads(raw)
            info = self._experience(db, note)
            if not info.get("withheld"):
                cited = sorted({r["revision"] for r in [*note.get("bound_versions", []), *note.get("evidence_refs", [])]
                                if r["reference_id"] == ref["reference_id"]})
                result.append({"note": info, "cited_revisions": cited})
            if len(result) == 5:
                break
        return result

    def preview(self, ref, offset=0):
        if (not isinstance(ref.get("reference_id"), str) or type(ref.get("revision")) is not int
                or ref["revision"] < 1 or not re.fullmatch(r"[0-9a-f]{64}", ref.get("content_sha256", ""))
                or not 0 <= offset < PREVIEW_LIMIT):
            raise ValueError("Invalid source reference")
        with self.snapshot() as (db, _):
            info = self.channel._source(ref)
            current = self.store.get("worker_sources", ref["reference_id"])
            related = self._related_lessons(db, ref)
            meta = {**self._source_fields(info, db), "current": self._source_fields(current, db), "related": related,
                    "text": None, "next": None, "limited": False}
        image = info["media_type"] in ("image/png", "image/jpeg")
        if image and info["size"] > IMAGE_LIMIT:
            return {**meta, "image_unavailable": "size"}
        if not image and info["media_type"] not in TEXT_TYPES:
            return meta
        limit = IMAGE_LIMIT if image else PREVIEW_LIMIT
        path = self.store.directory / "objects" / ref["content_sha256"]
        if _linked(path.parent) or _linked(path) or not path.is_file() or path.stat().st_size != info["size"]:
            fail("BOARD_SOURCE_UNAVAILABLE", "The exact source is unavailable.")
        digest = hashlib.sha256()
        excerpt = bytearray()
        size = 0
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(65536), b""):
                size += len(block)
                if size > info["size"]:
                    fail("BOARD_SOURCE_UNAVAILABLE", "The source changed.")
                digest.update(block)
                if len(excerpt) < limit:
                    excerpt.extend(block[:limit-len(excerpt)])
        if size != info["size"] or digest.hexdigest() != ref["content_sha256"]:
            fail("BOARD_SOURCE_UNAVAILABLE", "The exact source could not be verified.")
        with self.snapshot():
            self.channel._source(ref)
        if image:
            width, height = raster_dimensions(excerpt, info["media_type"])
            if offset or not (0 < width * height <= 16_777_216):
                return {**meta, "image_unavailable": "format"}
            return {**meta, "image": base64.b64encode(excerpt).decode("ascii"), "width": width, "height": height}
        if offset > len(excerpt):
            raise ValueError("Invalid preview offset")
        end = min(len(excerpt), offset + 4096)
        segment = bytes(excerpt[offset:end])
        try:
            text = segment.decode("utf-8")
        except UnicodeDecodeError as exc:
            if exc.reason != "unexpected end of data" or end == size:
                fail("BOARD_SOURCE_UNAVAILABLE", "The source is not UTF-8 text.")
            end = offset + exc.start
            text = segment[:exc.start].decode("utf-8")
        has_next = end < len(excerpt) and (len(excerpt) < PREVIEW_LIMIT or end < PREVIEW_LIMIT - 3)
        return {**meta, "text": text, "next": end if has_next else None, "limited": not has_next and end < size}

