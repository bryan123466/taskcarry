"""One public contract for conditional project experience (not executable recovery)."""
from .worker_tools import schema, string, REF, RECORD, PAGE, REV

MODES = string(enum=['plan', 'execute', 'get'])
CONTEXT = {'type': 'array', 'maxItems': 16, 'items': schema({
    'key': string(), 'value': string(), 'source': REF}, ['key', 'value', 'source'])}
SCHEMAS = {
    'experience_note': schema({'mode': MODES, 'plan_id': string(), 'record': RECORD,
        'expected_revision': REV, 'experience_id': string(), 'install_index': {'type': 'boolean'}}, ['mode']),
    'experience_feedback': schema({'mode': MODES, 'plan_id': string(), 'record': RECORD,
        'expected_revision': REV, 'feedback_id': string()}, ['mode']),
    'experience_query': schema({**PAGE,
        'section': string(enum=['notes', 'feedback', 'history', 'get', 'feedback_get', 'feedback_history'],
                          description='Defaults to notes. feedback/history/get require experience_id; feedback_get/feedback_history require feedback_id.'),
        'experience_id': string(description='Required for section=feedback, history or get; feedback lists results for this one experience.'),
        'feedback_id': string(description='Required for section=feedback_get or feedback_history.'),
        'revision': {'type': 'integer', 'minimum': 1,
                     'description': 'Exact record revision for get/feedback_get; exact note revision filter for feedback.'},
        'task_id': string(), 'state': string(enum=['proposed', 'active', 'paused', 'retired']),
        'context': CONTEXT, 'previous_fingerprint': string()}),
}
DESCRIPTIONS = {
    'experience_note': 'Plan/execute scoped conditional experience revisions, or get an owned/authorized record. Required record: contract_version,project_id,experience_id,revision,owner_binding_id,task_id,workspace_id,scope(task/project),state(proposed/active/paused/retired),problem,suggestion,applies_when,exclusions,reevaluate_when,evidence_refs,change_reason. Conditions use key/equals; source refs use exact reference_id/revision/content_sha256. Optional kind,rationale,bound_versions,decision_refs,rejected_alternatives. Requires explicit assignment experience_note; project scope requires governor. No executable commands or implicit task pause.',
    'experience_feedback': 'Plan/execute own natural result for an exact experience revision. Record: contract_version,project_id,feedback_id,revision,owner_binding_id,task_id,workspace_id,experience_id,note_revision,outcome(helpful/failed/corrected/not_applicable/observation),summary,evidence_refs,change_reason. Requires explicit experience_feedback scope. Failed/corrected marks that revision for review, never pauses a task or a newer revision.',
    'experience_query': 'Read bounded authorized conditional experience candidates, exact history or feedback. Default section=notes. Supply experience_id for feedback/history/get; supply feedback_id for feedback_get/feedback_history. Current context values carry exact source references; candidate means supplied-condition comparison, not verified effectiveness. missing_condition_groups distinguishes prerequisite, exclusion and recheck gaps without changing unknown. Missing sources, changed bound versions and counterevidence stay visible. No write, arbitrary file access or implied model adoption.',
}
