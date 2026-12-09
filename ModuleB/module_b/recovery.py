"""Explicit hypothetical equipment relaxations; no changes are applied."""
from copy import deepcopy
from scheduler import schedule

def equipment_relaxation_suggestions(task, trusted_context, *, max_checks=10000, limit_ms=1000):
    """Test removing one required equipment item at a time, after proven infeasibility.

    Each returned suggestion has been independently searched with the same
    identity and snapshot. It is hypothetical and needs user approval and a
    new request/revalidation. A timeout never becomes an infeasibility claim.
    """
    original=schedule(task,trusted_context,max_checks=max_checks,limit_ms=limit_ms)
    output={'original_status':original['status'],'suggestions':[],'tests':[]}
    if original['status']!='infeasible_proven': return output
    equipment=task.get('equipment',[])
    for item in equipment:
        revised=deepcopy(task)
        revised['equipment']=[x for x in equipment if x!=item]
        revised['request_id']=task['request_id']+'-hypothetical'
        candidate=schedule(revised,trusted_context,max_checks=max_checks,limit_ms=limit_ms)
        output['tests'].append({'removed_equipment':item,'status':candidate['status']})
        if candidate['status']=='feasible':
            output['suggestions'].append({'change':{'remove_required_equipment':item},'candidate':candidate['candidates'][0],'snapshot_version':candidate['snapshot_version'],'hypothetical':True})
    return output
