"""A local, single-conversation demonstration of a B-powered agent loop.

Caller supplies trusted context afresh for each submission. This is not the
team coordinator, an identity provider, durable state, or a booking service.
"""
from copy import deepcopy
from uuid import uuid4
from scheduler import schedule
from recovery import equipment_relaxation_suggestions
from agent_policy import next_action

class SchedulingFlow:
    def __init__(self):
        self._pending = None

    def submit(self, task, trusted_context):
        """Run B and propose changes without mutating the submitted task."""
        self._pending = None
        task = deepcopy(task)
        result = schedule(task, trusted_context, max_results=3)
        recovery = None
        if result['status'] == 'infeasible_proven' and task.get('equipment'):
            recovery = equipment_relaxation_suggestions(task, trusted_context)
        action = next_action(result, recovery)
        offers = []
        if action['action'] == 'offer_adjustment':
            for suggestion in recovery['suggestions']:
                offers.append({'offer_id':str(uuid4()), 'change':deepcopy(suggestion['change']),
                               'candidate':deepcopy(suggestion['candidate']),
                               'snapshot_version':suggestion['snapshot_version'], 'hypothetical':True})
            self._pending = {'task':task, 'offers':deepcopy(offers)}
        return {'scheduling':result, 'next_action':action, 'offers':offers}

    def decide(self, offer_id, accepted, trusted_context):
        """Acknowledge an offer or re-run the modified task on current context."""
        if type(accepted) is not bool:
            return {'flow_status':'invalid_decision'}
        pending=self._pending
        if pending is None: return {'flow_status':'no_pending_offer'}
        offer=next((x for x in pending['offers'] if x['offer_id']==offer_id),None)
        if offer is None: return {'flow_status':'unknown_offer'}
        self._pending=None
        if not accepted: return {'flow_status':'declined'}
        revised=deepcopy(pending['task'])
        item=offer['change']['remove_required_equipment']
        revised['equipment']=[x for x in revised['equipment'] if x!=item]
        previous_id=revised['request_id']
        revised['request_id']=str(uuid4())
        response=self.submit(revised, trusted_context)
        response.update(flow_status='rechecked', previous_request_id=previous_id,
                        revised_request_id=revised['request_id'],
                        offered_snapshot_version=offer['snapshot_version'])
        return response
