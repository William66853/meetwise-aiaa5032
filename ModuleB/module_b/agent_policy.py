"""Provisional coordinator policy for B results, independent of any LLM.

This policy recommends a next action; the caller owns conversation state and
must obtain consent and submit a new task before applying any change.
"""

def next_action(result, recovery=None):
    if not isinstance(result,dict) or not isinstance(result.get('evidence',[]),list):
        return {'action':'report_error','reason':'The scheduling response is malformed.'}
    status = result.get('status')
    rules = {e.get('rule') for e in result.get('evidence', []) if isinstance(e, dict)}
    if status == 'feasible':
        if not isinstance(result.get('candidates'),list) or not result['candidates']:
            return {'action':'report_error','reason':'A feasible response did not contain a candidate.'}
        return {'action':'present_candidates','reason':'A feasible result is available.'}
    if status == 'needs_information':
        if 'permission_denied' in rules:
            return {'action':'stop_permission_denied','reason':'The trusted identity lacks scheduling permission.'}
        if 'stale_snapshot' in rules:
            return {'action':'refresh_trusted_context','reason':'The snapshot must be refreshed before another search.'}
        return {'action':'request_clarification','reason':'Required information or trusted context is missing or invalid.'}
    if status == 'infeasible_proven':
        if result.get('search_complete') is not True or result.get('candidates') != []:
            return {'action':'report_error','reason':'Infeasibility was not supported by a complete empty search.'}
        suggestions = recovery.get('suggestions', []) if isinstance(recovery,dict) else []
        if suggestions:
            return {'action':'offer_adjustment','reason':'A hypothetical relaxation has been rechecked; user consent is required.'}
        return {'action':'report_infeasible','reason':'The finite search domain was exhausted without an available adjustment.'}
    if status == 'timeout':
        return {'action':'report_timeout','reason':'Search was incomplete; infeasibility has not been proven.'}
    return {'action':'report_error','reason':'The scheduling result is unavailable or unrecognized.'}
