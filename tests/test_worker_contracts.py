"""Observable contract rejection; these are not scope-enforcement tests."""
import copy
import json
import unittest

from taskcarry.store import GovernanceError
from taskcarry.worker_contracts import validate_record


def base():
    return {'contract_version': 1, 'project_id': 'synthetic-mosaic', 'revision': 1}


def reference():
    return {'reference_id': 'ref-review', 'revision': 1, 'content_sha256': 'a' * 64}


def binding():
    return {**base(), 'binding_id': 'member-review', 'role': 'worker', 'state': 'active',
            'read_project_shared': True, 'share_project': True,
            'assignments': [{'task_id': 'review', 'workspace_id': 'review-room',
                             'write_actions': ['handback', 'checkpoint']}]}


def handback():
    return {**base(), 'handback_id': 'review-01', 'binding_id': 'member-review',
            'task_id': 'review', 'workspace_id': 'review-room', 'kind': 'document',
            'state': 'submitted', 'summary': 'Synthetic draft for review', 'next_step': 'Review draft',
            'basis': {'binding_revision': 1, 'task_fingerprint': 'b' * 64}, 'sources': [reference()]}


class WorkerContractTests(unittest.TestCase):
    def reject(self, kind, value, code='WORKER_CONTRACT_INVALID'):
        before = copy.deepcopy(value)
        with self.assertRaises(GovernanceError) as caught:
            validate_record(kind, value)
        self.assertEqual(code, caught.exception.code)
        self.assertEqual(before, value)

    def test_wire_roundtrip_does_not_mutate_or_alias_input(self):
        incoming = json.loads(json.dumps(handback()))
        result = validate_record('handback', incoming)
        result['sources'][0]['revision'] = 2
        self.assertEqual(1, incoming['sources'][0]['revision'])

    def test_reader_cannot_carry_writes_or_sharing_in_record(self):
        for change in ({'role': 'reader'}, {'role': 'reader', 'assignments': []}):
            with self.subTest(change=change): self.reject('binding', {**binding(), **change})
        read = {**binding(), 'role': 'reader', 'assignments': [], 'share_project': False}
        self.assertEqual(read, validate_record('binding', read))

    def test_dynamic_assignment_revision_is_explicit(self):
        updated = binding()
        updated['revision'] = 2
        updated['assignments'][0]['task_id'] = 'copy'
        self.assertEqual('copy', validate_record('binding', updated)['assignments'][0]['task_id'])
        duplicate = binding()
        duplicate['assignments'] *= 2
        self.reject('binding', duplicate)

    def test_identity_matches_existing_core_limit(self):
        from taskcarry.core import _id
        for length in (1, 100):
            value = 'a' * length
            result = validate_record('handback', {**handback(), 'task_id': value})
            self.assertEqual(_id(value, 'Task ID'), result['task_id'])
        self.reject('handback', {**handback(), 'task_id': 'a' * 101})

    def test_unknown_role_and_request_authority_fields_rejected(self):
        self.reject('binding', {**binding(), 'role': 'admin'})
        self.reject('handback', {**handback(), 'role': 'governor'})
        self.reject('handback', {**handback(), 'permission': 'allow-all'})

    def test_version_and_revision_are_not_boolean_or_guessed(self):
        for field, value in [('revision', True), ('revision', 0), ('contract_version', 99)]:
            with self.subTest(field=field, value=value): self.reject('handback', {**handback(), field: value})

    def test_document_has_no_git_dependency_but_code_requires_exact_identity(self):
        self.assertEqual('document', validate_record('handback', handback())['kind'])
        self.reject('handback', {**handback(), 'kind': 'code'})
        payload = {'base': 'a' * 40, 'commit': 'b' * 40, 'paths': ['src/main.py']}
        code = {**handback(), 'kind': 'code', 'code': payload}
        self.assertEqual(payload, validate_record('handback', code)['code'])
        self.reject('handback', {**handback(), 'code': payload})
        self.reject('handback', {**code, 'code': {**payload, 'commit': 'abcdef1'}})

    def test_paths_do_not_accept_absolute_traversal_devices_or_case_collisions(self):
        for paths in [['../private.txt'], ['/absolute'], ['C:/outside.txt'], ['docs\\draft.md'],
                      ['NUL.txt'], ['docs/a:stream'], ['docs/a.md', 'docs/A.md']]:
            code = {**handback(), 'kind': 'code',
                    'code': {'base': 'a' * 40, 'commit': 'b' * 40, 'paths': paths}}
            with self.subTest(paths=paths): self.reject('handback', code)

    def test_source_kind_is_exclusive_and_version_bound(self):
        source = {**base(), **reference(), 'owner_binding_id': 'member-review', 'task_id': 'review',
                  'visibility': 'project', 'state': 'active', 'size': 10, 'media_type': 'text/markdown',
                  'origin': {'kind': 'artifact', 'artifact_id': 'artifact-review', 'artifact_revision': 1}}
        self.assertEqual(source, validate_record('source', source))
        mixed = copy.deepcopy(source)
        mixed['origin']['commit'] = 'b' * 40
        self.reject('source', mixed)
        self.reject('source', {**source, 'visibility': 'public'})
        self.reject('source', {**source, 'content_sha256': 'approximate'})

    def test_shared_or_delivered_never_silently_becomes_accepted(self):
        self.reject('handback', {**handback(), 'state': 'accepted'})
        disposition = {**base(), 'disposition_id': 'decision-01', 'actor_binding_id': 'governor',
                       'handback_id': 'review-01', 'handback_revision': 1,
                       'verdict': 'received', 'summary': 'Received for review', 'sources': [reference()]}
        self.assertEqual('received', validate_record('disposition', disposition)['verdict'])
        self.reject('disposition', {**disposition, 'verdict': 'business_accepted'})

    def test_read_claim_requires_its_own_evidence(self):
        receipt = {**base(), 'receipt_id': 'read-01', 'binding_id': 'member-review',
                   'reference': reference(), 'phase': 'acquired', 'evidence_refs': [],
                   'summary': 'Content returned by tool'}
        self.assertEqual('acquired', validate_record('read_receipt', receipt)['phase'])
        self.reject('read_receipt', {**receipt, 'phase': 'read'})
        self.assertEqual('read', validate_record('read_receipt', {
            **receipt, 'phase': 'read', 'evidence_refs': ['synthetic-turn-02']})['phase'])

    def test_duplicate_source_versions_and_large_chinese_metadata_fail(self):
        duplicate = handback()
        duplicate['sources'] *= 2
        self.reject('handback', duplicate)
        self.reject('handback', {**handback(), 'summary': '合成大段正文' * 1000}, 'WORKER_RECORD_TOO_LARGE')

    def test_channel_tools_are_registered_with_shared_contracts(self):
        from taskcarry.mcp import tools_list
        names = {t['name'] for t in tools_list()}
        self.assertIn('taskcarry_worker_handback', names)
        self.assertIn('taskcarry_source_read', names)


if __name__ == '__main__':
    unittest.main()
