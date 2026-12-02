"""Public cache/outbox interface; project authority stays at the governor."""
from .worker_tools import schema, string, REF, RECORD

SCHEMAS = {'endpoint': schema({
    'action': string(enum=['join_plan', 'refresh_plan', 'reply_plan', 'acquire_plan', 'execute', 'inspect', 'read']),
    'plan_id': string(), 'repository': string(), 'remote': string(), 'input_ref': string(), 'packet_path': string(),
    'commit': string(), 'expected_sha256': string(), 'project_id': string(), 'binding_id': string(),
    'invitation_id': string(), 'output_path': string(),
    'task_id': string(), 'workspace_id': string(), 'path': string(),
    'workspaces': {'type': 'array', 'maxItems': 64, 'items': schema({'workspace_id': string(), 'path': string()}, ['workspace_id', 'path'])},
    'sources': {'type': 'array', 'maxItems': 64, 'items': RECORD},
    'handbacks': {'type': 'array', 'maxItems': 64, 'items': RECORD},
    'reads': {'type': 'array', 'maxItems': 64, 'items': RECORD},
    'preservations': {'type': 'array', 'maxItems': 64, 'items': RECORD},
    'experience_feedback': {'type': 'array', 'maxItems': 32, 'items': RECORD},
    'section': string(enum=['overview', 'tasks', 'role', 'sources', 'handbacks', 'dispositions']),
    'reference': REF, 'cursor': string(), 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 20},
    'max_bytes': {'type': 'integer', 'minimum': 256, 'maximum': 4096}}, ['action'])}

DESCRIPTIONS = {'endpoint': 'Plan/review/execute a local Git collaboration cache and selected outbox. No task database is created. Join/refresh pins an independently reviewed exact project/member/view digest and existing Git source. Replies retain last-known basis and are subject to current governor checks; not centrally received until import. No network publication or Git worktree changes.'}
OFFLINE_ACTIONS = frozenset({'identify', 'doctor', 'worker_brief', 'source_read', 'source_acquire', 'endpoint', 'experience_query'})


def offline_invoke(project, action, arguments, **kwargs):
    from .contracts import validate, action_schema
    from .exchange_endpoint import ExchangeEndpoint
    from .exchange_packets import require
    from .worker_channel import WorkerChannel
    require(action in OFFLINE_ACTIONS, 'This cached endpoint cannot mutate central governance.', 'WORKER_ACTION_DENIED')
    validate(arguments, action_schema(action))
    endpoint = ExchangeEndpoint(project)
    config = endpoint.config()
    if action in {'identify', 'doctor'}:
        from . import __version__
        result = {'project_id': config['project_id'], 'binding_id': config['binding_id'],
                  'toolkit_version': __version__, 'last_known': True, 'live_governor_checked': False,
                  'effective_role': 'worker', 'second_control_created': False, 'effects_executed': False}
        result['conditional_experience_available'] = 'experience' in endpoint.view()[1]
    elif action == 'experience_query':
        from .experience_exchange import CachedExperience
        _, view, objects = endpoint.view()
        result = CachedExperience(view, objects).read(view, **arguments)
    elif action == 'worker_brief':
        require(not any(k not in {'section', 'limit', 'cursor'} for k in arguments),
                'Cached directory supports section, limit and cursor; fetch a newer view for current decisions.')
        result = endpoint.brief(**arguments)
    elif action == 'source_read':
        result = endpoint.read(**arguments)
    elif action == 'source_acquire':
        data = dict(arguments)
        mode = data.pop('mode')
        require(mode in {'plan', 'execute'}, 'Use plan or execute for cache acquisition.')
        if mode == 'execute':
            from .core import _id
            plan = endpoint._json('plans/' + _id(data.get('plan_id'), 'Plan') + '.json')
            require(plan and plan['operation'] == 'acquire', 'Use the exact acquisition plan.', 'WORKER_ACTION_DENIED')
        result = endpoint.invoke(action='acquire_plan' if mode == 'plan' else 'execute', **data)
    else:
        require(arguments.get('action') in {'inspect', 'read', 'reply_plan', 'execute'},
                'Join and refresh are explicit local connection operations.', 'WORKER_ACTION_DENIED')
        if arguments['action'] == 'execute':
            from .core import _id
            plan = endpoint._json('plans/' + _id(arguments.get('plan_id'), 'Plan') + '.json')
            require(plan and plan['operation'] == 'reply', 'This endpoint can execute only its outgoing reply plans.', 'WORKER_ACTION_DENIED')
        result = endpoint.invoke(**arguments)
    WorkerChannel._budget(result)
    return result
