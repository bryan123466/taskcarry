"""Reproducible synthetic experience selection and old-agenda regression measurements.

Run: python -I -B scripts/measure_conditional_experience.py --output validation/local/experience-measure
The new output must be inside this checkout's validation/local directory. It never
opens a real control directory. No timings are model/token/cost savings claims.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sqlite3
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from taskcarry.api import invoke
from taskcarry.core import Core
from taskcarry.worker_channel import Caller, fingerprint, wire_size
from taskcarry.experience_contracts import validate_record


def digest(store):
    with store._connect(readonly=True) as db:
        return fingerprint([db.execute('SELECT * FROM records ORDER BY collection,key').fetchall(),
                            db.execute('SELECT * FROM events ORDER BY sequence').fetchall(),
                            db.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()])


def timed(call, repeats=10):
    samples = []
    for _ in range(repeats):
        start = time.perf_counter_ns()
        result = call()
        samples.append((time.perf_counter_ns() - start) / 1e6)
    return {'samples_ms': samples, 'first_ms': samples[0],
            'p50_ms': statistics.median(samples[1:]), 'p95_ms': max(samples[1:])}, result


def sql_work(call):
    """Untimed progress-handler sample; excluded from latency measurements."""
    counts = {'connections': 0, 'statements': 0, 'vm_steps_lower_bound': 0, 'progress_interval': 100}
    original = sqlite3.connect
    def connect(*args, **kwargs):
        db = original(*args, **kwargs)
        counts['connections'] += 1
        def progress():
            counts['vm_steps_lower_bound'] += 100
            return 0
        def statement(_): counts['statements'] += 1
        db.set_progress_handler(progress, 100)
        db.set_trace_callback(statement)
        return db
    with patch.object(sqlite3, 'connect', connect):
        call()
    return counts


def write(project, action, args, caller=None):
    plan = invoke(project, action, {'mode': 'plan', **args}, caller=caller)
    return invoke(project, action, {'mode': 'execute', 'plan_id': plan['plan_id']}, caller=caller)


def seed(folder, count):
    project = folder / 'control'
    Core.initialize(project, 'Synthetic conditional experience workshop')
    core = Core(project); pid = core.source()['source_id']
    work = folder / 'writing'; work.mkdir()
    core.task('copy', 'Synthetic copy', 'writing')
    core.task('other', 'Unrelated task', 'other')
    base = {'contract_version': 1, 'project_id': pid, 'revision': 1}
    write(project, 'worker_binding', {'expected_revision': 0, 'record': {**base,
        'binding_id': 'writer', 'role': 'worker', 'state': 'active', 'read_project_shared': True, 'share_project': True,
        'assignments': [{'task_id': 'copy', 'workspace_id': 'writing', 'write_actions': ['handback','experience_note','experience_feedback']}]},
        'workspaces': [{'workspace_id': 'writing', 'path': str(work)}]})
    caller = Caller('writer', 'worker', pid)
    (work / 'observation.md').write_text('Synthetic observation: route=revision; audience=internal.', encoding='utf-8')
    source = write(project, 'source_share', {'reference_id': 'observation', 'task_id': 'copy', 'workspace_id': 'writing',
        'path': 'observation.md', 'visibility': 'project', 'expected_revision': 0}, caller)['reference']
    template = {**base, 'experience_id': 'case-0', 'owner_binding_id': 'writer', 'task_id': 'copy', 'workspace_id': 'writing',
        'scope': 'task', 'state': 'active', 'problem': '修订合成文稿', 'suggestion': '同一成果保留身份并推进修订。',
        'applies_when': [{'key':'route', 'equals':'revision'}], 'exclusions': [{'key':'audience','equals':'external'}],
        'reevaluate_when': [], 'evidence_refs': [source], 'change_reason': 'Synthetic fixture'}
    for i in range(5):
        record = {**template, 'experience_id': 'case-' + str(i)}
        if i == 1:
            record['applies_when'] = [{'key':'route', 'equals':'different'}]
        if i == 2:
            record['applies_when'] = [{'key':'unknown', 'equals':'needed'}]
        if i == 3:
            record['exclusions'] = [{'key':'audience','equals':'internal'}]
        write(project, 'experience_note', {'record': record, 'expected_revision': 0}, caller)
    # Direct fixture writes only, after full record validation. They model retained
    # histories, not a production workflow or timed API throughput.
    with core.store.transaction():
        for i in range(count):
            key = f'old-{i:05}'
            note = validate_record('note', {**template, 'experience_id': key, 'state':'retired',
                                           'owner_binding_id':'other-writer', 'task_id':'other'})
            core.store.put('experience_notes', key, note)
            core.store.put('experience_note_versions', key + ':0000000001', note)
            feedback = validate_record('feedback', {**base, 'feedback_id':key, 'owner_binding_id':'other-writer',
                'task_id':'other', 'workspace_id':'other', 'experience_id':key, 'note_revision':1,
                'outcome':'helpful', 'summary':'Retained unrelated result.', 'evidence_refs':[source], 'change_reason':'Synthetic fixture'})
            core.store.put('experience_feedback', key, feedback)
    return core, caller, source


def full_scan(core):
    # Deliberately simple independent selector for this fixed synthetic corpus.
    records = core.store.list('experience_notes')
    expected = []
    for note in records:
        if note['state'] != 'active' or note['task_id'] != 'copy':
            continue
        values = {'route':'revision', 'audience':'internal'}
        rejected = any(values.get(c['key']) == c['equals'] for c in note['exclusions']) or any(
            c['key'] in values and values[c['key']] != c['equals'] for c in note['applies_when'])
        missing = any(c['key'] not in values for c in note['applies_when'] + note['exclusions'])
        state = 'not_applicable' if rejected else 'unknown' if missing else 'candidate'
        expected.append((note['experience_id'], state))
    return sorted(expected), len(records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--baseline-dir')
    args = parser.parse_args()
    out = (ROOT / args.output).resolve()
    allowed = (ROOT / 'validation/local').resolve()
    if not out.is_relative_to(allowed) or out.exists():
        raise ValueError('Use a new output directory inside validation/local')
    out.mkdir(parents=True)
    result = {'schema':'taskcarry.experience.measure.v1', 'python':platform.python_version(), 'platform':platform.platform(),
        'source_files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'taskcarry').glob('*.py'))},
        'sample_protocol':'First + nine warm calls; same process and conditions. Seeding excluded. p95 is maximum of nine warm samples.',
        'scope':'Synthetic engine selection, not semantic understanding or AI savings', 'cases':[]}
    for count in (100, 1000, 10000):
        folder = out / str(count); folder.mkdir()
        core, caller, source = seed(folder, count)
        before = digest(core.store)
        context = [{'key':key,'value':value,'source':source} for key,value in [('route','revision'),('audience','internal')]]
        indexed, page = timed(lambda: invoke(core.root, 'experience_query', {'context':context, 'limit':5}, caller=caller))
        scan, (expected, loaded) = timed(lambda: full_scan(core))
        indexed_work = sql_work(lambda: invoke(core.root, 'experience_query', {'context':context, 'limit':5}, caller=caller))
        scan_work = sql_work(lambda: full_scan(core))
        actual = [(item['experience_id'],item['applicability']) for item in page['items']]
        assert actual == expected and not page['has_more']
        assert before == digest(core.store)
        result['cases'].append({'retired_notes':count, 'retained_note_history':count, 'unrelated_feedback':count,
            'indexed':indexed, 'full_scan':scan, 'same_semantics':True, 'selected':actual,
            'indexed_sql_work':indexed_work, 'full_scan_sql_work':scan_work,
            'indexed_primary_loaded':page['loaded_records'], 'full_scan_loaded':loaded,
            'response_wire_bytes':wire_size(page), 'records_events_schema_unchanged':True})
    if args.baseline_dir:
        baseline = (ROOT / args.baseline_dir).resolve()
        if not baseline.is_relative_to(allowed) or not (baseline/'BASELINE_RAW.json').is_file():
            raise ValueError('Use an existing frozen synthetic baseline inside validation/local')
        old = json.loads((baseline/'BASELINE_RAW.json').read_text('utf-8'))
        assert old['python'] == platform.python_version(), 'Compare the same interpreter'
        regression = []
        for prior in old['cases']:
            core = Core(baseline / ('baseline-data-' + str(prior['history'])))
            before = digest(core.store)
            timings, page = timed(lambda: invoke(core.root, 'agenda', {'limit':5}))
            assert before == digest(core.store)
            assert page['counts'] == prior['counts'] and page['storage']['loaded_records'] == prior['storage']['loaded_records']
            regression.append({'history':prior['history'], 'current':timings, 'previous_p95_ms':prior['p95_ms'],
                'investigate':timings['p95_ms'] > max(prior['p95_ms']*2, prior['p95_ms']+5), 'records_events_schema_unchanged':True})
        result['old_agenda_regression'] = regression
    small, large = result['cases'][0]['indexed']['p95_ms'], result['cases'][-1]['indexed']['p95_ms']
    result['growth_investigate'] = large > max(3*small, small+10)
    (out/'RESULTS.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k != 'source_files'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
