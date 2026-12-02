"""Selected immutable exchange media. No extraction, checkout or authority import."""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile

from .core import validate_relative_path
from .remote_transfer import _git, _out, _repository, _identity, _remote_url
from .store import GovernanceError
from .worker_channel import packed

SCHEMA = 'taskcarry.collaboration-packet.v1'
EXPERIENCE_SCHEMA = 'taskcarry.collaboration-packet.v2'
MAX_OBJECT = 32 * 1024 * 1024
MAX_PACKET = 32 * 1024 * 1024
MAX_MANIFEST = 1024 * 1024
MAX_OBJECTS = 256


def require(condition, message, code='EXCHANGE_INVALID'):
    if not condition:
        raise GovernanceError(code, message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'Duplicate JSON keys are not accepted.')
        result[key] = value
    return result


def parse(data):
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=_unique,
                          parse_constant=lambda value: require(False, 'Nonfinite JSON number.'))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise GovernanceError('EXCHANGE_INVALID', 'Invalid UTF-8 JSON.') from exc


def build(body, objects):
    require(isinstance(body, dict) and body.get('kind') in {'view', 'reply'}, 'Choose a view or reply packet.')
    require(len(objects) <= MAX_OBJECTS, 'Too many selected objects.')
    for key, data in objects.items():
        require(key == sha(data) and len(data) <= MAX_OBJECT, 'Invalid object digest or size.')
    manifest = {'schema': packet_schema(body), 'body': body,
                'objects': [{'sha256': key, 'size': len(data)} for key, data in sorted(objects.items())]}
    raw = packed(manifest)
    require(len(raw) <= MAX_MANIFEST and len(raw) + sum(map(len, objects.values())) <= MAX_PACKET,
            'Select a smaller exchange batch.')
    buffer = io.BytesIO()
    # Stored entries make the byte/space limit independent of compression ratios.
    with zipfile.ZipFile(buffer, 'w', compression=zipfile.ZIP_STORED) as archive:
        for name, data in [('manifest.json', raw), *[('objects/' + k, v) for k, v in sorted(objects.items())]]:
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.external_attr = 0o100600 << 16
            archive.writestr(info, data)
    result = buffer.getvalue()
    require(len(result) <= MAX_PACKET, 'Packet exceeds the transfer limit.')
    return result


def packet_schema(body):
    # An older endpoint rejects v2 rather than silently discarding experience.
    return EXPERIENCE_SCHEMA if 'experience' in body or 'experience_feedback' in body else SCHEMA


def inspect(data, expected_sha256=None):
    require(len(data) <= MAX_PACKET, 'Packet exceeds the transfer limit.')
    if expected_sha256 is not None:
        require(sha(data) == expected_sha256, 'Packet differs from its expected digest.', 'EXCHANGE_CHANGED')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            require(len(members) <= MAX_OBJECTS + 1, 'Too many archive members.')
            names = [x.filename for x in members]
            require(len(names) == len(set(names)) and 'manifest.json' in names, 'Invalid archive directory.')
            require(all(x.compress_type == zipfile.ZIP_STORED and not x.flag_bits & 1
                        and not x.is_dir() and x.file_size <= MAX_OBJECT for x in members),
                    'Only bounded, unencrypted ordinary stored entries are accepted.')
            require(archive.getinfo('manifest.json').file_size <= MAX_MANIFEST, 'Manifest too large.')
            manifest = parse(archive.read('manifest.json'))
            require(set(manifest) == {'schema', 'body', 'objects'} and manifest['schema'] in {SCHEMA, EXPERIENCE_SCHEMA},
                    'Unsupported packet format.')
            require(isinstance(manifest['body'], dict) and manifest['body'].get('kind') in {'view', 'reply'},
                    'Unknown packet direction.')
            require(manifest['schema'] == packet_schema(manifest['body']), 'Packet capabilities and version disagree.')
            descriptors = manifest['objects']
            require(isinstance(descriptors, list) and len(descriptors) <= MAX_OBJECTS, 'Invalid object list.')
            objects = {}
            for item in descriptors:
                require(isinstance(item, dict) and set(item) == {'sha256', 'size'}, 'Invalid object descriptor.')
                key = item['sha256']
                require(isinstance(key, str) and re.fullmatch('[0-9a-f]{64}', key)
                        and key not in objects and type(item['size']) is int
                        and 0 <= item['size'] <= MAX_OBJECT, 'Invalid object identity.')
                blob = archive.read('objects/' + key)
                require(len(blob) == item['size'] and sha(blob) == key, 'Object bytes do not match the manifest.')
                objects[key] = blob
            require(set(names) == {'manifest.json', *('objects/' + key for key in objects)},
                    'Unselected paths in packet.')
            return manifest['body'], objects
    except (KeyError, TypeError, ValueError, zipfile.BadZipFile, NotImplementedError) as exc:
        raise GovernanceError('EXCHANGE_INVALID', 'Malformed selected-content packet.') from exc


def git_source(repository, remote, ref, path):
    root = _repository(repository)
    require(isinstance(ref, str) and ref.startswith('refs/') and
            _git(root, 'check-ref-format', ref, check=False).returncode == 0, 'Use an exact Git ref.')
    validate_relative_path(root, path)
    return {'repository': str(root), 'identity': _identity(root), 'remote': remote,
            'url': _remote_url(root, remote), 'ref': ref, 'path': path}


def read_git(source, commit):
    current = git_source(source['repository'], source['remote'], source['ref'], source['path'])
    require(current == source, 'The pinned repository or remote changed.', 'EXCHANGE_SOURCE_CHANGED')
    require(isinstance(commit, str) and re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', commit),
            'Select a complete Git commit identity.')
    root = source['repository']
    require(_out(root, 'cat-file', '-t', commit) == 'commit', 'The selected object is not a commit.')
    tip = _out(root, 'rev-parse', '--verify', source['ref'] + '^{commit}')
    require(_git(root, 'merge-base', '--is-ancestor', commit, tip, check=False).returncode == 0,
            'Commit is not reachable from the invited input ref.', 'EXCHANGE_REF_MISMATCH')
    entry = _git(root, 'ls-tree', '-z', commit, '--', source['path']).stdout.rstrip(b'\0')
    require(bool(entry), 'Selected packet is absent from this commit.')
    meta, path = entry.split(b'\t', 1)
    mode, kind, oid = meta.decode().split()
    require(path.decode('utf-8') == source['path'] and mode in {'100644', '100755'} and kind == 'blob',
            'Select an exact ordinary packet file, not a link or tree.')
    require(int(_out(root, 'cat-file', '-s', oid)) <= MAX_PACKET, 'Git packet exceeds the transfer limit.')
    data = _git(root, 'cat-file', 'blob', oid).stdout
    inspect(data)
    return data, {'commit': commit, 'blob': oid, 'observed_ref': tip, 'sha256': sha(data), 'bytes': len(data)}
