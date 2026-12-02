"""Channel indexes independent of the legacy current-record projection.

Only explicit mutations install these indexes. Triggers cover legacy compatible
writers; readers never rebuild state or scan unrelated historical payloads.
"""
import json
from .store import GovernanceError


def ready(store):
    with store._connect(readonly=True) as db:
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE name='worker_channel_schema' AND type='table'").fetchone()
        if not exists:
            return False
        row = db.execute('SELECT version FROM worker_channel_schema').fetchone()
        if row != (1,):
            raise GovernanceError('WORKER_SCHEMA_UNSUPPORTED', 'Use a compatible worker channel.')
        return True


def install(store):
    if ready(store):
        return
    with store._connect() as db:
        db.execute('CREATE TABLE worker_channel_schema(version INTEGER NOT NULL)')
        db.execute('INSERT INTO worker_channel_schema VALUES(1)')
        db.execute('CREATE TABLE worker_channel_revision(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL)')
        db.execute('INSERT INTO worker_channel_revision VALUES(1,1)')
        for name, expression in (
            ('task', "json_extract(value,'$.task_id')"),
            ('owner', "json_extract(value,'$.owner_binding_id')"),
            ('binding', "json_extract(value,'$.binding_id')"),
            ('visibility', "json_extract(value,'$.visibility')"),
            ('handback', "json_extract(value,'$.handback_id'),json_extract(value,'$.handback_revision')"),
        ):
            db.execute('CREATE INDEX worker_records_' + name + ' ON records(collection,' + expression + ',key)')
        for op, side in [('INSERT', 'NEW'), ('UPDATE', 'NEW'), ('DELETE', 'OLD')]:
            condition = side + ".collection IN ('tasks','observations','issues','checkpoints','worker_bindings','worker_sources','worker_handbacks','worker_dispositions','worker_reads','worker_reports')"
            if op == 'UPDATE':
                condition += ' AND OLD.value IS NOT NEW.value'
            db.execute('CREATE TRIGGER worker_channel_' + op.lower() + ' AFTER ' + op +
                       ' ON records WHEN ' + condition +
                       ' BEGIN UPDATE worker_channel_revision SET revision=revision+1 WHERE id=1; END')


def revision(store):
    if not ready(store):
        raise GovernanceError('WORKER_CHANNEL_NOT_READY', 'A governor must explicitly register the channel before use.')
    with store._connect(readonly=True) as db:
        return db.execute('SELECT revision FROM worker_channel_revision WHERE id=1').fetchone()[0]


def select(store, collection, where='1', params=(), after='', limit=5, projection='value'):
    # Callers supply only static SQL fragments; all user values are parameters.
    with store._connect(readonly=True) as db:
        count = db.execute('SELECT count(*) FROM records r WHERE collection=? AND ' + where,
                           (collection, *params)).fetchone()[0]
        rows = db.execute('SELECT key,' + projection + ' FROM records r WHERE collection=? AND (' + where +
                          ') AND key>? ORDER BY key LIMIT ?', (collection, *params, after, limit + 1)).fetchall()
    return count, [(key, json.loads(value)) for key, value in rows]
