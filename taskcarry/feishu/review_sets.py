"""Recognize an older publisher's completed multi-file receipts in its per-file event stream."""
from collections import Counter, defaultdict
import hashlib
import json

from taskcarry.worker_channel import packed

MAX_SET_FILES = 64


def completed_sets(db, project, rows, window):
    """Return (first index, last index, publication) without reading any draft or changing the ledger."""
    native = {(e["actor"], r["reference_id"], r["revision"]) for _, kind, e in rows
              if kind == "project_sources_shared" and e["project_id"] == project for r in e["references"]}
    keys = []
    for _, kind, event in rows:
        key = (event["actor"], event["id"], event["revision"]) if kind == "worker_source" else None
        keys.append(None if key in native else key)
    # A legacy set emits consecutive child events inside one transaction. A
    # lone publication (and an idle poll) needs no historical plan lookup.
    limit = len(keys) if window is None else min(window, len(keys))
    actors = {key[0] for i, key in enumerate(keys[:limit]) if key and i + 1 < len(keys)
              and keys[i + 1] and keys[i + 1][0] == key[0] and rows[i + 1][0] == rows[i][0] + 1}
    if not actors:
        return []
    scope = (" FROM records WHERE collection='worker_plans' AND json_extract(value,'$.project_id')=? "
             "AND json_extract(value,'$.actor') IN (SELECT value FROM json_each(?)) "
             "AND json_extract(value,'$.state')='completed' ")
    params = (project, json.dumps(sorted(actors)))
    receipts = defaultdict(lambda: defaultdict(set))
    for actor, intent, effect in db.execute(
            "SELECT json_extract(value,'$.actor'),json_extract(value,'$.payload'),json_extract(value,'$.result')" +
            scope + "AND json_extract(value,'$.action')='source_share_set' "
            "AND json_extract(value,'$.result.published')=1 AND json_extract(value,'$.result.effects_executed')=1", params):
        plan, result = json.loads(intent), json.loads(effect)
        manifest, count = plan.get("manifest"), plan.get("file_count")
        if (isinstance(manifest, dict) and isinstance(manifest.get("sha256"), str) and type(manifest.get("size")) is int
                and type(count) is int and 2 <= count <= MAX_SET_FILES
                and result.get("manifest") == manifest and result.get("file_count") == count):
            receipts[actor][count].add((manifest["sha256"], manifest["size"]))
    if not receipts:
        return []

    wanted = {key for key in keys if key and key[0] in receipts}
    children = {}
    ids = sorted({key[1] for key in wanted})
    for pid, actor, raw in db.execute(
            "SELECT key,json_extract(value,'$.actor'),json_extract(value,'$.result.reference')" + scope +
            "AND json_extract(value,'$.action')='source_share' AND json_extract(value,'$.result.published')=1 "
            "AND json_extract(value,'$.result.reference.reference_id') IN (SELECT value FROM json_each(?))",
            (*params, json.dumps(ids))):
        ref = json.loads(raw)
        key = (actor, ref["reference_id"], ref["revision"])
        if key in wanted:
            children[key] = (pid, ref) if key not in children else None

    matches = []
    for first, key in enumerate(keys):
        if not children.get(key):
            continue
        for count, manifests in receipts[key[0]].items():
            last = first + count - 1
            if last >= len(keys) or rows[last][0] != rows[first][0] + count - 1:
                continue
            member_keys = keys[first:last + 1]
            if not all(k and k[0] == key[0] and children.get(k) for k in member_keys):
                continue
            block = [children[k] for k in member_keys]
            # The original manifest is the canonical JSON array of ordered
            # child plan IDs. Matching both receipts proves this exact set.
            data = packed([child[0] for child in block])
            digest = hashlib.sha256(data).hexdigest()
            if (digest, len(data)) in manifests:
                matches.append((first, last, {"actor": key[0], "project_id": project,
                    "event_id": "legacy-set:" + digest, "references": [child[1] for child in block]}))
    # Reused child plans can occur in overlapping historical sets. If the
    # receipts do not establish a unique grouping, keep those file notices.
    covered = Counter(i for first, last, _ in matches for i in range(first, last + 1))
    return [(first, last, event) for first, last, event in matches
            if first < limit and all(covered[i] == 1 for i in range(first, last + 1))]
