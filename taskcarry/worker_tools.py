"""Public tool shapes for the project governor/worker channel."""

TURN_READ_GUIDANCE = (
    "If an expected turn is missing, delayed, or sharing is off, report the gap to the user. "
    "Do not inspect other chats through desktop automation, screenshots, or private client files "
    "without separate, explicit user authorization."
)


def schema(properties=None, required=()):
    return {'type': 'object', 'properties': properties or {}, 'required': list(required), 'additionalProperties': False}


def string(**kwargs):
    return {'type': 'string', **kwargs}

MODE = string(enum=['plan', 'execute', 'get'])
PAGE = {'limit': {'type': 'integer', 'minimum': 1, 'maximum': 20}, 'cursor': string()}
REV = {'type': 'integer', 'minimum': 0}
RECORD = {'type': 'object', 'additionalProperties': True}
PLAN = {'mode': MODE, 'plan_id': string()}
REF = schema({'reference_id': string(), 'revision': {'type': 'integer', 'minimum': 1},
              'content_sha256': string()}, ['reference_id', 'revision', 'content_sha256'])
DISPLAY_TITLE = string(description='Short human-readable artifact title suitable for group notifications.')
SHARE_FILE = schema({'reference_id': string(), 'task_id': string(), 'workspace_id': string(), 'display_title': DISPLAY_TITLE,
    'path': string(), 'visibility': string(enum=['self', 'project']), 'expected_revision': REV,
    'media_type': string(), 'git_commit': string()},
    ['reference_id', 'task_id', 'workspace_id', 'path', 'expected_revision'])
SCHEMAS = {
    'source_share_set': schema({**PLAN, **PAGE,
        'files': {'type': 'array', 'items': SHARE_FILE, 'minItems': 1, 'maxItems': 64}}, ['mode']),
    'worker_connect': schema({**PLAN, 'binding_id': string(), 'workspace_id': string(),
        'role': string(enum=['reader', 'worker', 'governor']), 'server_name': string(),
        'client': string(enum=['codex', 'antigravity', 'fragment'])}, ['mode']),
    'worker_exchange': schema({**PLAN, 'operation': string(enum=['invite', 'export', 'import']),
        'invitation_id': string(), 'binding_id': string(), 'expected_revision': REV,
        'repository': string(), 'remote': string(), 'input_ref': string(), 'packet_path': string(),
        'output_path': string(), 'references': {'type': 'array', 'items': REF, 'minItems': 1, 'maxItems': 64},
        'experience_references': {'type': 'array', 'maxItems': 32, 'items': schema({
            'experience_id': string(), 'revision': {'type': 'integer', 'minimum': 1},
            'content_sha256': string()}, ['experience_id', 'revision', 'content_sha256'])},
        'commit': string(), 'revoke': {'type': 'boolean'}}, ['mode']),
    'worker_binding': schema({**PLAN, 'binding_id': string(), 'expected_revision': REV,
        'record': RECORD, 'workspaces': {'type': 'array', 'maxItems': 64, 'items': schema({
            'workspace_id': string(), 'path': string()}, ['workspace_id', 'path'])}}, ['mode']),
    'worker_brief': schema({**PAGE, 'section': string(enum=['overview', 'tasks', 'role', 'sources',
        'handbacks', 'dispositions', 'read_reports', 'project_map']), 'task_id': string(), 'pending_only': {'type': 'boolean'},
        'previous_fingerprint': string()}),
    'source_share': schema({**PLAN, 'reference_id': string(), 'task_id': string(), 'workspace_id': string(), 'display_title': DISPLAY_TITLE,
        'path': string(), 'visibility': string(enum=['self', 'project']), 'expected_revision': REV,
        'media_type': string(), 'git_commit': string(), 'revoke': {'type': 'boolean'}}, ['mode']),
    'source_read': schema({'reference': REF, 'cursor': string(),
        'max_bytes': {'type': 'integer', 'minimum': 256, 'maximum': 4096}}, ['reference']),
    'source_acquire': schema({**PLAN, 'reference': REF, 'task_id': string(), 'workspace_id': string(),
        'path': string()}, ['mode']),
    'worker_handback': schema({**PLAN, 'handback_id': string(), 'record': RECORD,
        'expected_revision': REV}, ['mode']),
    'worker_submit_text': schema({'mode': string(enum=['plan', 'execute']), 'plan_id': string(),
        'task_id': string(), 'workspace_id': string(), 'reference_id': string(), 'handback_id': string(),
        'expected_revision': REV, 'display_title': DISPLAY_TITLE, 'basis': schema({'binding_revision': {'type': 'integer', 'minimum': 1},
            'task_fingerprint': string()}, ['binding_revision', 'task_fingerprint']), 'text': string()}, ['mode']),
    'worker_disposition': schema({**PLAN, 'disposition_id': string(), 'record': RECORD,
        'expected_revision': REV}, ['mode']),
    'worker_read': schema({**PLAN, 'receipt_id': string(), 'record': RECORD,
        'expected_revision': REV}, ['mode']),
    'worker_report': schema({**PLAN, 'report_id': string(), 'task_id': string(), 'workspace_id': string(),
        'kind': string(enum=['progress', 'checkpoint']), 'summary': string(), 'next_step': string(),
        'state': string(enum=['active', 'waiting', 'paused']),
        'paths': {'type': 'array', 'items': string(), 'minItems': 1, 'maxItems': 100, 'uniqueItems': True}}, ['mode']),
}
DESCRIPTIONS = {
    'source_share_set': 'Plan/get/execute an explicitly selected multi-file review set in one atomic publication. Same source ownership, revision and byte checks as source_share. Follow plan pages to review all selected paths. Same artifact revisions keep reference_id; distinct alternatives may use separate identities. Does not finalize, hand back or acknowledge reading.',
    'worker_connect': 'Governor only: generate member-specific MCP fragments and methods in the assigned folder. Codex and Antigravity can merge a workspace connector and routing rule. Confirm with a native role readback in the actual chat.',
    'worker_exchange': 'Governor only: plan/execute an invitation pinned to an existing Git input, export selected versioned views, or import an exact reply commit into existing worker contracts. get with an export plan_id checks actual file and central registration after interruption. No fetch/push, checkout, second project database, model read claim or business acceptance. Execute only the returned plan.',
    'worker_binding': 'Governor only: plan/execute a versioned member binding and trusted workspace mapping. Caller identity comes from server startup, never from these arguments. get reads the current contract.',
    'worker_brief': 'Read a paginated project directory and own role card, shared source metadata, handbacks, dispositions or read reports. No acknowledgment. Follow next_cursor to complete coverage; pending is separate from scanning.',
    'source_share': 'Plan/execute publication of one chosen file in an assigned workspace, or revoke an owned source. Keeps immutable bytes and exact revision/hash; no implicit public sharing or task completion.',
    'source_read': 'Read exact authorized source bytes as bounded UTF-8 pages. Binary sources return metadata; use source_acquire to view a local copy. Not a model read acknowledgment.',
    'source_acquire': 'Plan/execute materialization of an exact authorized source into your assigned workspace. Preserves conflicting existing files. No arbitrary source paths or URLs.',
    'worker_handback': 'Plan/execute a scoped versioned handback record. Required: contract_version,project_id,revision,handback_id,binding_id,task_id,workspace_id,kind(document/code),state(draft/submitted),summary,next_step,basis(binding_revision,task_fingerprint),sources(reference_id,revision,content_sha256). Code additionally requires exact base/commit/paths and uses the existing Git submit engine.',
    'worker_submit_text': 'Plan/execute publication of your own bounded UTF-8 Markdown and submit that exact version for project review in one transaction. Plan with your current task basis, assigned workspace, stable reference and handback IDs, and prior revision (0 for new work). Execute with only the returned plan ID. A retry of the same plan cannot create a second revision. The project governor reviews the submission.',
    'worker_disposition': 'Governor only: plan/execute disposition of an exact handback revision. Record: contract_version,project_id,revision,disposition_id,actor_binding_id,handback_id,handback_revision,verdict(received/needs_revision/needs_decision/technically_received),summary,sources. Received is not business acceptance.',
    'worker_read': 'Plan/execute your own acquisition/read report. Record: contract_version,project_id,revision,receipt_id,binding_id,reference,phase(acquired/read),evidence_refs,summary. A read report requires actual conversation evidence; the tool cannot attest model comprehension.',
    'worker_report': 'Plan/execute own task progress or exact checkpoint. Checkpoints preserve selected Git layers/files, never declare delivery. Does not change other tasks or require a Git repository for plain-file work.',
}

from .experience_tools import SCHEMAS as EXPERIENCE_SCHEMAS, DESCRIPTIONS as EXPERIENCE_DESCRIPTIONS
SCHEMAS.update(EXPERIENCE_SCHEMAS)
DESCRIPTIONS.update(EXPERIENCE_DESCRIPTIONS)

HISTORY_KINDS = ['decision', 'observation', 'checkpoint', 'source', 'handback', 'disposition', 'stage', 'task']
SCHEMAS.update({
    'member_lookup': schema({**PAGE, 'query': string()}, ['query']),
    'project_history': schema({**PAGE, 'kind': string(enum=HISTORY_KINDS), 'key': string(), 'sha256': string(),
        'task_id': string(), 'query': string(), 'offset': REV}),
    'project_overview': schema({**PAGE, 'revision': REV, 'entry_id': string()}),
    'overview_publish': schema({**PLAN, 'expected_revision': REV,
        'entries': {'type': 'array', 'items': RECORD, 'maxItems': 128}}, ['mode']),
    'discussion': schema({**PAGE, 'topic_id': string(), 'revision': REV, 'state': string(enum=['open','resolved','archived']),
        'task_id': string(), 'participant': string(), 'query': string(), 'since': string(), 'until': string(), 'offset': REV}),
    'discussion_update': schema({**PLAN, 'expected_revision': REV, 'topic_id': string(), 'task_id': string(),
        'workspace_id': string(), 'record': RECORD}, ['mode']),
    'turn_read': schema({**PAGE, 'owner': string(), 'conversation_id': string(), 'turn_id': string(),
        'revision': REV, 'offset': REV}),
})
DESCRIPTIONS.update({
    'member_lookup': 'Find an active teammate by board label, role code or exact binding ID in the current project. For an ambiguous name choose a returned binding_id. Use it as discussion.participant or turn_read.owner.',
    'project_history': 'Find authorized project decisions, changes, checkpoints and submissions. Search by task, kind and words. For the exact version pass its kind, key and sha256, then page by offset.',
    'project_overview': 'Start with the current concise project snapshot. Follow a workline or decision entry and its frozen references for originals. Earlier snapshots accept revision.',
    'overview_publish': 'Governor: plan then execute a curated snapshot. Each entry has id, kind (workline/milestone/decision), title, summary and optional owner, state, task_id, sources, decision, audience. Identical entries keep their revision.',
    'discussion': 'Find a discussion by participant, topic, task, date or state. Resolve a role name with member_lookup for the participant filter. Start with the memo; request a topic_id and exact revision for its summary, decision, sources and optional conversation pointer. No transcript is preloaded.',
    'discussion_update': 'Plan then execute a topic or reply on your assigned task/workspace. Supply topic_id, expected_revision and record with action (open/update/reply/resolve/archive/reopen), summary and title for a new topic. Resolve requires a current decision pointer. Set include_current_turn for an exact link after your enrolled conversation finishes. Optional notify requests a team reminder.',
    'turn_read': ('Check sharing for your role, or use taskcarry_member_lookup for a teammate\'s binding ID '
                  'and pass it as owner to find their shared chats. Pass conversation_id for an index of the last '
                  '8 shared turns. Add turn_id and revision for the exact question and final reply (page by offset). '
                  + TURN_READ_GUIDANCE),
})

READ_ACTIONS = frozenset({'worker_brief', 'source_read', 'identify', 'doctor', 'context', 'status', 'agenda', 'experience_query',
                          'member_lookup', 'project_history', 'project_overview', 'discussion', 'turn_read'})
WORKER_ACTIONS = READ_ACTIONS | {'source_share', 'source_share_set', 'source_acquire', 'worker_handback', 'worker_submit_text', 'worker_read', 'worker_report', 'experience_note', 'experience_feedback', 'discussion_update'}
GOVERNOR_ACTIONS = WORKER_ACTIONS | {'worker_binding', 'worker_disposition', 'worker_exchange', 'worker_connect', 'overview_publish'}
