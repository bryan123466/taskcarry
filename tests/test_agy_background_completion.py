import json
import unittest

from taskcarry.agy_turns import indexed_pair


def step(kind, source, text, status='DONE', **extra):
    return dict(type=kind, source=source, status=status, content=text, **extra)


def pending(task):
    return step('GENERIC', 'MODEL', 'Created At: 2026-01-02T03:04:05Z\n'
                f'Tool is running as a background task with task id: {task}\nTool details.', 'RUNNING')


def receipt(task, result='The command exited with code 0.', state='finished'):
    return step('SYSTEM_MESSAGE', 'SYSTEM',
                'The following is a <SYSTEM_MESSAGE> not actually sent by the user. '
                'It is provided by the system as important information to pay attention to.\n\n'
                f'<SYSTEM_MESSAGE>\nTask id "{task}" {state} with result:\n'
                f'{result}\nOutput:\nPrivate tool output.\n</SYSTEM_MESSAGE>')


class BackgroundCompletionTests(unittest.TestCase):
    task = 'sample-chat/task-21'
    other = 'sample-chat/task-22'

    def parse(self, *middle, final=None):
        rows = [
            step('USER_INPUT', 'USER_EXPLICIT', '<USER_REQUEST>Which sample?</USER_REQUEST>'),
            *middle,
            final or step('PLANNER_RESPONSE', 'MODEL', 'The blue sample.'),
        ]
        data = b''.join((json.dumps(dict(row, step_index=i)) + '\n').encode()
                        for i, row in enumerate(rows, start=20))
        return indexed_pair(data, 20, 20 + len(rows))

    def assert_visible(self, pair):
        self.assertEqual(pair, ({'turn_id': 'turn-000000000020', 'user': 'Which sample?',
                                 'assistant': 'The blue sample.', 'omissions': False}, True))

    def test_correlates_lifecycle_steps_and_only_shares_visible_pair(self):
        progress = step('PLANNER_RESPONSE', 'MODEL', 'Intermediate progress.')
        notice = receipt(self.task, 'Created At: 2026-01-02T03:04:05Z\n'
                         'Completed At: 2026-01-02T03:04:10Z\nThe command exited with code 0.')
        self.assert_visible(self.parse(pending(self.task), progress, notice))
        self.assert_visible(self.parse(pending(self.task), notice, notice))
        self.assert_visible(self.parse(pending(self.task), pending(self.other), receipt(self.other), notice))

    def test_compact_host_receipt_requires_same_identity_and_success(self):
        start = step('GENERIC', 'MODEL', f'Background task is running: {self.task}', 'RUNNING')
        for task, code, expected in [(self.task, '0', True), (self.task, '12', False),
                                     ('other-chat/task-21', '0', False)]:
            with self.subTest(task=task, code=code):
                finish = step('SYSTEM_MESSAGE', 'SYSTEM',
                              f'Host system notice: task {task} finished with exit code {code}.')
                pair = self.parse(start, finish)
                if expected:
                    self.assert_visible(pair)
                else:
                    self.assertIsNone(pair)

    def test_incomplete_ambiguous_or_untrusted_signals_never_settle_a_task(self):
        start, done = pending(self.task), receipt(self.task)
        failures = {
            'no receipt': [start],
            'wrong chat': [start, receipt('other-chat/task-21')],
            'wrong step': [start, receipt('sample-chat/task-210')],
            'start points to a different step': [pending(self.other), receipt(self.other)],
            'early receipt': [receipt(self.other), pending(self.other)],
            'only one of two completed': [start, pending(self.other), done],
            'error': [start, receipt(self.task, 'The command exited with code 9.')],
            'cancelled': [start, receipt(self.task, state='was canceled')],
            'contradictory': [start, done, receipt(self.task, 'The command exited with code 1.')],
            'model quoting receipt': [start, dict(done, source='MODEL')],
            'tool quoting receipt': [start, dict(done, type='GENERIC')],
            'output quoting success': [start, receipt(self.task, 'Output:\nThe command exited with code 0.')],
            'failed exit then quoted success': [start, receipt(self.task, 'The command exited with code 2.\n'
                                                               'Output:\nThe command exited with code 0.')],
            'incomplete envelope': [start, dict(done, content=done['content'].split('</SYSTEM_MESSAGE>')[0])],
            'elided receipt': [start, dict(done, truncated_fields=['content'])],
            'partial tool call': [start, dict(done, tool_calls=['uncompleted'])],
            'wrong start type': [dict(start, type='PLANNER_RESPONSE'), done],
            'wrong start source': [dict(start, source='SYSTEM'), done],
            'output quoting start': [dict(start, content='Output:\n' + start['content']), done],
            'next human': [start, step('USER_INPUT', 'USER_EXPLICIT', '<USER_REQUEST>Next?</USER_REQUEST>'), done],
        }
        for label, rows in failures.items():
            with self.subTest(label=label):
                self.assertIsNone(self.parse(*rows))

    def test_requires_complete_visible_root_final_after_receipt(self):
        for final in [step('PLANNER_RESPONSE', 'MODEL', 'Progress.', 'RUNNING'),
                      step('PLANNER_RESPONSE', 'MODEL', 'Failure.', 'ERROR'),
                      step('PLANNER_RESPONSE', 'MODEL', 'Almost.', tool_calls=['next']),
                      receipt(self.task)]:
            with self.subTest(final=final['status'], kind=final['type']):
                self.assertIsNone(self.parse(pending(self.task), receipt(self.task), final=final))
