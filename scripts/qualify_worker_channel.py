"""Synthetic after-baseline and installed-old/new interleaving qualification.

All fixtures and raw receipts remain below a fresh project-local directory.
--legacy-python is optional and runs only the supplied interpreter's installed
TaskCarry against these new synthetic fixtures, never an existing control.
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from taskcarry.api import invoke
from taskcarry.core import Core
from taskcarry.mcp import Server
from taskcarry.worker_channel import Caller


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def execute(project, action, arguments, caller=None):
    plan = invoke(project, action, {'mode': 'plan', **arguments}, caller=caller)
    return invoke(project, action, {'mode': 'execute', 'plan_id': plan['plan_id']}, caller=caller)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--legacy-python', type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or not output.is_relative_to(ROOT / 'validation' / 'local'):
        raise ValueError('Use a new directory under validation/local')
    output.mkdir(parents=True)
    dump(output / 'SYNTHETIC.json', {'synthetic': True, 'kind': 'worker-channel-qualification-v1'})
    samples, compatibility = [], []
    for history in (0, 100, 1000):
        fixture = output / str(history); fixture.mkdir()
        control, workspace = fixture / 'control', fixture / 'writer'
        workspace.mkdir(); (workspace / 'draft.md').write_text('合成项目的准确文稿。\n' * 100, encoding='utf-8')
        Core.initialize(control, 'Synthetic Mosaic Workshop')
        core = Core(control)
        for task, state in [('build', 'active'), ('review', 'active'), ('copy', 'waiting'), ('archive', 'complete')]:
            core.task(task, title=task, workstream=task, state=state)
        with core.store.transaction():
            for i in range(history):
                core.store.put('observations', 'unrelated-' + str(i), {'observation_id': 'unrelated-' + str(i),
                    'task_id': 'archive', 'summary': 'Synthetic unrelated history. ' * 24, 'revision': 1})
        pid = core.source()['source_id']
        record = {'contract_version': 1, 'project_id': pid, 'revision': 1, 'binding_id': 'writer', 'role': 'worker',
            'state': 'active', 'read_project_shared': True, 'share_project': True, 'assignments': [
                {'task_id': 'review', 'workspace_id': 'writer', 'write_actions': ['progress', 'checkpoint', 'handback', 'read_receipt']}]}
        execute(control, 'worker_binding', {'record': record, 'expected_revision': 0,
            'workspaces': [{'workspace_id': 'writer', 'path': str(workspace)}]})
        caller = Caller('writer', 'worker', pid)
        source = execute(control, 'source_share', {'reference_id': 'draft', 'task_id': 'review', 'workspace_id': 'writer',
            'path': 'draft.md', 'expected_revision': 0, 'visibility': 'project'}, caller)['reference']
        if args.legacy_python:
            before = invoke(control, 'worker_brief', {'section': 'tasks'}, caller=caller)
            prior = core.store.get('worker_sources', 'draft')
            proc = subprocess.run([str(args.legacy_python), '-I', '-B', '-X', 'utf8', '-m', 'taskcarry',
                '--project', str(control), 'task', '--json', json.dumps({'task_id': 'review', 'state': 'waiting'})],
                cwd=fixture, capture_output=True, text=True, encoding='utf-8', timeout=30)
            dump(fixture / 'legacy-write.json', {'exit': proc.returncode, 'stdout': proc.stdout, 'stderr': proc.stderr})
            if proc.returncode: raise RuntimeError('Legacy synthetic write failed')
            after = invoke(control, 'worker_brief', {'section': 'tasks'}, caller=caller)
            check = {'history': history, 'legacy_update_visible': core._task('review')['state'] == 'waiting',
                'worker_source_preserved': core.store.get('worker_sources', 'draft') == prior,
                'channel_fingerprint_changed': before['fingerprint'] != after['fingerprint'],
                'source_bytes_readable': bool(invoke(control, 'source_read', {'reference': source}, caller=caller)['text'])}
            compatibility.append(check)
            if not all(v for k, v in check.items() if k != 'history'): raise RuntimeError('Compatibility failed')
        server = Server(control, caller=caller)
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-11-25', 'capabilities': {}, 'clientInfo': {'name': 'synthetic-benchmark', 'version': '1'}}})
        events_before = core.store.events()
        reads = [('identify', {}), ('worker_brief', {'section': 'tasks', 'limit': 5}),
                 ('worker_brief', {'section': 'handbacks', 'pending_only': True, 'limit': 5}), ('source_read', {'reference': source})]
        for action, arguments in reads:
            for sample in range(8):
                start = time.perf_counter_ns()
                reply = server.handle({'jsonrpc': '2.0', 'id': sample + 2, 'method': 'tools/call',
                    'params': {'name': 'taskcarry_' + action, 'arguments': arguments}})
                elapsed = (time.perf_counter_ns() - start) / 1e6
                label = action + ('-' + arguments['section'] if 'section' in arguments else '')
                dump(fixture / (label + '-' + str(sample) + '.json'), reply)
                wire = len(json.dumps(reply, ensure_ascii=False).encode('utf-8'))
                envelope = reply['result']['structuredContent']
                if not envelope['ok'] or wire > 16384: raise RuntimeError('Channel result or wire budget failed')
                result = envelope['result']
                samples.append({'history': history, 'tool': label, 'sample': sample, 'elapsed_ms': elapsed,
                    'wire_bytes': wire, 'structured_bytes': len(json.dumps(envelope, ensure_ascii=False).encode('utf-8')),
                    'loaded_records': result.get('loaded_records'), 'ok': envelope['ok']})
        if events_before != core.store.events(): raise RuntimeError('Read mutated events')
    dump(output / 'samples.json', samples)
    groups = []
    for history in (0, 100, 1000):
        for tool in sorted({r['tool'] for r in samples}):
            group = [r for r in samples if r['history'] == history and r['tool'] == tool]
            groups.append({'history': history, 'tool': tool, 'n': len(group),
                'median_ms': statistics.median(r['elapsed_ms'] for r in group),
                'max_wire_bytes': max(r['wire_bytes'] for r in group),
                'max_loaded_records': max((r['loaded_records'] for r in group if r['loaded_records'] is not None), default=None)})
    package = ROOT / 'taskcarry'
    dump(output / 'summary.json', {'synthetic': True, 'samples': len(samples), 'groups': groups,
        'legacy_interleave': compatibility, 'source_hashes': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(package.glob('*.py'))}, 'read_only_events_unchanged': True,
        'interpretation': 'Tool I/O benchmark; not AI comprehension, cold OS cache, model token savings or native host validation.'})
    print(json.dumps({'output': str(output), 'samples': len(samples), 'compatibility': compatibility}))


if __name__ == '__main__': main()
