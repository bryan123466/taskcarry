"""Small partial indexes over the authoritative records, installed only by a write plan."""
from .store import GovernanceError

COLLECTIONS = ('experience_notes', 'experience_note_versions', 'experience_feedback', 'experience_feedback_versions')


def ready(store):
    with store._connect(readonly=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='experience_schema'").fetchone():
            return False
        if db.execute('SELECT version FROM experience_schema').fetchone() != (1,):
            raise GovernanceError('EXPERIENCE_SCHEMA_UNSUPPORTED', 'Use a compatible conditional experience reader/writer.')
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type IN ('index','trigger')")}
        required = {'experience_notes_scope', 'experience_feedback_note',
                    'experience_changed_insert', 'experience_changed_update', 'experience_changed_delete'}
        if not required <= names:
            raise GovernanceError('EXPERIENCE_INDEX_INCOMPLETE', 'Explicit index repair is required before use.')
        return True


def install(store, repair=False):
    try:
        if ready(store):
            return
    except GovernanceError as exc:
        if not repair or exc.code != 'EXPERIENCE_INDEX_INCOMPLETE':
            raise
    with store._connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS experience_schema(version INTEGER NOT NULL, revision INTEGER NOT NULL)')
        if not db.execute('SELECT 1 FROM experience_schema').fetchone():
            db.execute('INSERT INTO experience_schema VALUES(1,1)')
        else:
            db.execute('UPDATE experience_schema SET revision=revision+1')
        db.execute("CREATE INDEX IF NOT EXISTS experience_notes_scope ON records(json_extract(value,'$.state'),json_extract(value,'$.scope'),json_extract(value,'$.task_id'),key) WHERE collection='experience_notes'")
        db.execute("CREATE INDEX IF NOT EXISTS experience_feedback_note ON records(json_extract(value,'$.experience_id'),json_extract(value,'$.note_revision'),json_extract(value,'$.outcome'),key) WHERE collection='experience_feedback'")
        collections = ','.join("'" + name + "'" for name in (*COLLECTIONS, 'worker_sources', 'worker_bindings', 'governance_facts'))
        for op, side in [('INSERT', 'NEW'), ('UPDATE', 'NEW'), ('DELETE', 'OLD')]:
            condition = side + '.collection IN (' + collections + ')'
            if op == 'UPDATE':
                condition = '(' + condition + ' OR OLD.collection IN (' + collections + ')) AND OLD.value IS NOT NEW.value'
            db.execute('CREATE TRIGGER IF NOT EXISTS experience_changed_' + op.lower() + ' AFTER ' + op +
                       ' ON records WHEN ' + condition + ' BEGIN UPDATE experience_schema SET revision=revision+1; END')


def version(store):
    if not ready(store):
        with store._connect(readonly=True) as db:
            if db.execute("SELECT 1 FROM records WHERE collection IN ('experience_notes','experience_feedback') LIMIT 1").fetchone():
                raise GovernanceError('EXPERIENCE_INDEX_REQUIRED', 'Existing experience needs explicit index installation, not an empty result.')
        return None
    with store._connect(readonly=True) as db:
        return db.execute('SELECT revision FROM experience_schema').fetchone()[0]


def selection(channel, task_id=None):
    """Static SQL fragments with parameterized scope; no source content is selected here."""
    binding = channel.binding
    if task_id:
        channel.core._task(task_id)
    params = []
    if binding['role'] == 'governor':
        visibility = '1'
    else:
        assigned = sorted({a['task_id'] for a in binding['assignments']})
        visibility = "(json_extract(n.value,'$.owner_binding_id')=? OR (json_extract(n.value,'$.scope')='task' AND json_extract(n.value,'$.task_id') IN (" + ','.join('?' for _ in assigned) + '))'
        params = [channel.actor, *assigned]
        if binding['read_project_shared']:
            visibility += " OR json_extract(n.value,'$.scope')='project'"
        visibility += ')'
    if task_id:
        visibility += " AND (json_extract(n.value,'$.scope')='project' OR json_extract(n.value,'$.task_id')=?)"
        params.append(task_id)
    return "json_extract(n.value,'$.project_id')=? AND (" + visibility + ')', [channel.project_id, *params]


def feedback_scope(channel, alias='f'):
    if channel.binding['role'] == 'governor':
        return "json_extract(" + alias + ".value,'$.project_id')=?", [channel.project_id]
    assigned = sorted({a['task_id'] for a in channel.binding['assignments']})
    value = alias + '.value'
    sql = "(json_extract(" + value + ",'$.owner_binding_id')=? OR (coalesce(json_extract(" + value + ",'$.visibility'),'task')='task' AND json_extract(" + value + ",'$.task_id') IN (" + ','.join('?' for _ in assigned) + '))'
    if channel.binding['read_project_shared']:
        sql += " OR json_extract(" + value + ",'$.visibility')='project'"
    return "json_extract(" + value + ",'$.project_id')=? AND " + sql + ')', [channel.project_id, channel.actor, *assigned]


def pointer(channel, task_id=None):
    revision = version(channel.store)
    base = {'available': True, 'index_installed': revision is not None,
            'query_tool': 'experience_query', 'requires_condition_check': True}
    if revision is None:
        return {**base, 'candidate_count': 0, 'counterevidence_count': 0}
    where, params = selection(channel, task_id)
    from .experience_notes import ExperienceNotes
    engine = ExperienceNotes(channel)
    with channel.store._connect(readonly=True) as db:
        rows = db.execute("SELECT n.key,json_extract(n.value,'$.revision') FROM records n INDEXED BY experience_notes_scope WHERE n.collection='experience_notes' AND json_extract(n.value,'$.state')='active' AND " + where, params)
        count, warnings = 0, 0
        for key, note_revision in rows:
            count += 1
            warnings += bool(engine.feedback_count(key, note_revision))
    return {**base, 'candidate_count': count, 'counterevidence_count': warnings}


def legacy_pointer(core, task_id=None, db=None):
    """Same compact discovery for the unrestricted local-administrator entrypoints."""
    from types import SimpleNamespace
    if db is None:
        with core.store._connect(readonly=True) as connection:
            return legacy_pointer(core, task_id, connection)
    previous = getattr(core.store._local, 'connection', None)
    if db is not None:
        core.store._local.connection = db
    try:
        current_revision = version(core.store)
        if current_revision is None:
            return {'available':True, 'index_installed':False, 'query_tool':'experience_query',
                    'requires_condition_check':True, 'candidate_count':0, 'counterevidence_count':0, 'revision':None}
        channel = SimpleNamespace(core=core, store=core.store, actor='local-governor',
            project_id=core.source()['source_id'], binding={'role': 'governor', 'assignments': [], 'read_project_shared': True})
        result = pointer(channel, task_id)
        return {**result, 'revision': current_revision}
    finally:
        if db is not None:
            core.store._local.connection = previous
