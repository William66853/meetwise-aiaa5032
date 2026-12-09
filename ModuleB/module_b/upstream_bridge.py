"""Provisional upstream boundary; not the team's final SchedulingTask schema."""
from copy import deepcopy
from scheduler import schedule
from agent_policy import next_action

VERSION='b-bridge-demo/0.1'

def receive(envelope, trusted_context):
    """Accept a fully resolved create task or explicitly block it.

    Identity and schedule must arrive separately through a trusted caller.
    The caller owns revisions and must assign a fresh B request_id for changes.
    No natural-language interpretation or directory resolution takes place.
    """
    def blocked(reason):
        return {'bridge_status':'blocked','reason':reason,'scheduling':None}
    if not isinstance(envelope,dict): return blocked('invalid_envelope')
    if envelope.get('version')!=VERSION: return blocked('unsupported_version')
    if envelope.get('intent')!='create': return blocked('unsupported_intent')
    unresolved=envelope.get('unresolved_fields')
    if not isinstance(unresolved,list) or any(not isinstance(x,str) or not x for x in unresolved): return blocked('invalid_unresolved_fields')
    if unresolved: return blocked('unresolved_fields')
    if not isinstance(envelope.get('task'),dict): return blocked('missing_structured_task')
    result=schedule(deepcopy(envelope['task']),trusted_context,max_results=3)
    return {'bridge_status':'processed','scheduling':result,'next_action':next_action(result)}
