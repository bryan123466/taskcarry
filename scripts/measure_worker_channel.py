"""Measure existing worker reads on disposable synthetic state, never a live project.

Run with -I -B. --package-root selects an explicit source checkout; omitting it
measures the selected interpreter's installed package. Each run needs a new
output directory below this checkout. Git initializes an empty fixture workspace;
no real branch or index is used. This is a protocol baseline, not an AI
conversation or a test of the future collaboration implementation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MARKER = 'taskcarry.synthetic.worker-baseline.v1'
READS = [('identify', {}), ('status', {}),
         ('context', {'task_id': 'review', 'limit': 3}), ('agenda', {'limit': 5})]


def dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def installed_identity():
    import taskcarry
    package = Path(taskcarry.__file__).resolve().parent
    return {'version': taskcarry.__version__, 'python': platform.python_version(),
            'package': str(package), 'files': {
                name: sha((package / name).read_bytes())
                for name in ['api.py', 'mcp.py', 'core.py', 'store.py', 'task_context.py']}}


def safe_project(project):
    project = project.resolve()
    marker = project.parent.parent / 'SYNTHETIC.json'
    if not marker.is_file() or json.loads(marker.read_text('utf-8')).get('schema') != MARKER:
        raise ValueError('Refusing any project without this benchmark synthetic marker')
    if project.name != 'control' or project.is_symlink():
        raise ValueError('Unexpected synthetic control location')
    return project


def seed(project, history):
    from taskcarry.core import Core
    project = safe_project(project)
    if project.exists():
        raise ValueError('Seed requires an absent synthetic control')
    Core.initialize(project, 'Synthetic Mosaic Workshop')
    core = Core(project)
    for task, state in [('build', 'active'), ('review', 'active'),
                        ('copy', 'waiting'), ('archive', 'complete')]:
        core.task(task, title=task, workstream=task, state=state)
    workspace = project.parent / 'writer'
    workspace.mkdir()
    subprocess.run(['git', '-c', 'core.autocrlf=false', 'init', '--quiet', str(workspace)],
                   check=True, capture_output=True)
    body = '# 合成评审资料\n' + '需要依据当前成果版本复核，草稿共享不表示业务已经接受。\n' * 2048
    (workspace / 'review.md').write_text(body, encoding='utf-8')
    checkpoint = core.checkpoint('review', str(workspace), ['review.md'],
                                 next_step='Review the current shared draft', decision='Synthetic only')
    with core.store.transaction():
        core.store.put('observations', 'current-draft', {
            'observation_id': 'current-draft', 'task_id': 'review', 'revision': 1,
            'source_ref': 'writer/review.md', 'source_revision': sha(body.encode('utf-8')),
            'summary': 'Draft awaiting professional review; not accepted.'})
        core.store.put('issues', 'review-needed', {
            'issue_id': 'review-needed', 'task_id': 'review', 'state': 'open',
            'summary': 'Await review of selected version', 'condition': 'draft_changed', 'revision': 1})
        for index in range(history):
            key = f'old-{index:05d}'
            core.store.put('observations', key, {
                'observation_id': key, 'task_id': 'archive', 'revision': 1,
                'source_ref': 'archive/retired.txt', 'source_revision': 'historical',
                'summary': '已完成历史记录，与当前岗位无关。' * 16})
    return {'history_count': history, 'checkpoint': checkpoint['checkpoint_id'],
            'source_bytes': len(body.encode('utf-8')), 'source_sha256': sha(body.encode('utf-8')),
            'workspace_kind': 'new empty synthetic Git workspace; read measurements do not run Git',
            'runtime': installed_identity()}


def record_digest(store):
    with store._connect(readonly=True) as db:
        rows = db.execute('SELECT collection,key,value FROM records ORDER BY collection,key').fetchall()
        events = db.execute('SELECT sequence,kind,payload FROM events ORDER BY sequence').fetchall()
    return sha(dump([rows, events]).encode('utf-8'))


def measure(project):
    from taskcarry.core import Core
    from taskcarry.mcp import Server
    core = Core(safe_project(project))
    before = record_digest(core.store)
    server = Server(project)
    print(dump({'kind': 'runtime', **installed_identity()}), file=sys.stderr)
    for line in sys.stdin:
        request = json.loads(line)
        start = time.perf_counter_ns()
        response = server.handle(request)
        elapsed = time.perf_counter_ns() - start
        if response is None:
            continue
        encoded = dump(response) + '\n'
        sys.stdout.write(encoded)
        if request.get('method') == 'tools/call':
            result = response.get('result', {})
            envelope = result.get('structuredContent')
            if envelope is None and result.get('content'):
                envelope = json.loads(result['content'][0]['text'])
            value = (envelope or {}).get('result', {})
            print(dump({'kind': 'sample', 'id': request['id'], 'elapsed_ns': elapsed,
                        'request_bytes': len(line.encode('utf-8')),
                        'response_bytes': len(encoded.encode('utf-8')),
                        'result_bytes': len(dump(value).encode('utf-8')),
                        'ok': (envelope or {}).get('ok', False),
                        'loaded_records': value.get('storage', {}).get('loaded_records'),
                        'storage_mode': value.get('storage', {}).get('mode')}), file=sys.stderr)
    assert before == record_digest(core.store), 'Read protocol changed records or events'
    print(dump({'kind': 'read_only', 'records_unchanged': True}), file=sys.stderr)


def probe(project):
    """Feasibility only: generic schema-1 records are not implemented handbacks."""
    from taskcarry.core import Core
    core = Core(safe_project(project))
    before = core.context('review')['fingerprint']
    expected = {'handback_id': 'synthetic-probe', 'revision': 1, 'task_id': 'review',
                'state': 'submitted', 'summary': 'Generic-record feasibility probe only'}
    core.store.put('worker_handbacks', 'synthetic-probe', expected)
    after = core.context('review')['fingerprint']
    agenda = core.agenda()
    core.task('build', title='Synthetic old writer still works')
    reopened = Core(project)
    preserved = reopened.store.get('worker_handbacks', 'synthetic-probe') == expected
    core.store.put('worker_handbacks', 'synthetic-probe', {**expected, 'state': 'complete'})
    with core.store._connect(readonly=True) as db:
        active, state = db.execute('SELECT active,state FROM current_records '
                                  'WHERE collection=? AND key=?',
                                  ('worker_handbacks', 'synthetic-probe')).fetchone()
    return {'runtime': installed_identity(), 'generic_record_preserved_after_old_task_write': preserved,
            'new_collection_changes_existing_context_fingerprint': before != after,
            'new_collection_has_agenda_count': 'worker_handbacks' in agenda['counts'],
            'terminal_unknown_collection_projection': {'active': active, 'state': state},
            'meaning': 'Storage feasibility and known gaps, NOT candidate coexistence acceptance'}


def child_command(args, mode, project, history=0):
    cmd = [sys.executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
           '--child', mode, '--project', str(project), '--history', str(history)]
    if args.package_root:
        cmd += ['--package-root', str(args.package_root.resolve())]
    return cmd


def run(args):
    output = args.output.resolve()
    if not output.is_relative_to(ROOT) or output.exists():
        raise ValueError('Choose a new output directory inside this checkout')
    output.mkdir(parents=True)
    (output / 'SYNTHETIC.json').write_text(dump({'schema': MARKER}), encoding='utf-8')
    cases = []
    for history in [0, 100, 1000]:
        case = output / f'history-{history}'
        case.mkdir()
        project = case / 'control'
        seeded = subprocess.run(child_command(args, 'seed', project, history),
                                capture_output=True, text=True, encoding='utf-8', timeout=60, check=True)
        seed_result = json.loads(seeded.stdout)
        requests = [ {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-11-25', 'capabilities': {},
            'clientInfo': {'name': 'synthetic-worker-baseline', 'version': '1'}}},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list', 'params': {}}]
        labels = {}
        for sample in range(args.samples):
            for action, arguments in READS:
                identity = len(requests) + 1
                labels[identity] = {'action': action, 'sample': sample,
                                    'condition': 'first_in_process' if sample == 0 else 'repeat_in_process'}
                requests.append({'jsonrpc': '2.0', 'id': identity, 'method': 'tools/call',
                                 'params': {'name': 'taskcarry_' + action, 'arguments': arguments}})
        started = time.perf_counter_ns()
        measured = subprocess.run(child_command(args, 'measure', project),
                                  input=''.join(dump(x) + '\n' for x in requests),
                                  capture_output=True, text=True, encoding='utf-8', timeout=60, check=True)
        wall_ns = time.perf_counter_ns() - started
        (case / 'responses.jsonl').write_text(measured.stdout, encoding='utf-8')
        rows = [json.loads(line) for line in measured.stderr.splitlines()]
        samples = [{**row, **labels[row['id']]} for row in rows if row['kind'] == 'sample']
        assert len(samples) == args.samples * len(READS) and all(s['ok'] for s in samples)
        (case / 'samples.json').write_text(dump(samples), encoding='utf-8')
        responses = [json.loads(line) for line in measured.stdout.splitlines()]
        tools = [tool['name'] for tool in responses[1]['result']['tools']]
        gaps = [name for name in ['worker_brief', 'source_read', 'worker_handback']
                if 'taskcarry_' + name not in tools]
        stats = {}
        for action, _ in READS:
            selected = [s for s in samples if s['action'] == action]
            stats[action] = {'first_ms': selected[0]['elapsed_ns'] / 1e6,
                             'repeat_median_ms': statistics.median(s['elapsed_ns'] for s in selected[1:]) / 1e6,
                             'result_bytes': selected[0]['result_bytes'],
                             'response_bytes': selected[0]['response_bytes'],
                             'loaded_records': selected[0]['loaded_records']}
        probed = subprocess.run(child_command(args, 'probe', project), capture_output=True,
                                text=True, encoding='utf-8', timeout=60, check=True)
        probe_result = json.loads(probed.stdout)
        (case / 'storage-probe.json').write_text(dump(probe_result), encoding='utf-8')
        cases.append({'history': history, 'seed': seed_result, 'samples': len(samples),
                      'process_wall_ns': wall_ns, 'stats': stats, 'missing_tools': gaps,
                      'read_only': rows[-1], 'storage_probe': probe_result})
    summary = {'schema': MARKER, 'cases': cases,
               'method': 'Actual stdio JSON-RPC through Server.handle; no model or host UI. '
                         'Elapsed samples exclude serialization, process wall includes it. '
                         'First/repeat are process conditions, not controlled OS cache states.',
               'coverage': {'project_state_and_role': 'existing reads measured',
                            'shared_source_body': 'not supplied by existing tool contract',
                            'scoped_handback_and_disposition': 'not implemented',
                            'human_interaction_counts': None},
               'meaning': 'Before-change baseline, not a completed worker collaboration flow'}
    (output / 'SUMMARY.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'summary': str(output / 'SUMMARY.json'), 'cases': len(cases),
                      'tool_samples': sum(c['samples'] for c in cases)}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--package-root', type=Path)
    parser.add_argument('--samples', type=int, default=8)
    parser.add_argument('--child', choices=['seed', 'measure', 'probe'], help=argparse.SUPPRESS)
    parser.add_argument('--project', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--history', type=int, default=0, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        if args.package_root:
            sys.path.insert(0, str(args.package_root.resolve()))
        result = {'seed': lambda: seed(args.project, args.history),
                  'measure': lambda: measure(args.project), 'probe': lambda: probe(args.project)}[args.child]()
        if result is not None:
            print(dump(result))
    else:
        if args.output is None or not 2 <= args.samples <= 20:
            parser.error('--output and 2..20 samples required')
        run(args)


if __name__ == '__main__':
    main()
