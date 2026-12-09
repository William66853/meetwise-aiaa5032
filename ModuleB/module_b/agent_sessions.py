"""Bounded in-process sessions for the provisional B agent interaction."""
from threading import Lock
from time import monotonic
from uuid import uuid4
from agent_flow import SchedulingFlow

class AgentSessions:
    def __init__(self, *, ttl_seconds=600, max_sessions=100, clock=monotonic):
        if ttl_seconds<=0 or type(max_sessions) is not int or max_sessions<1:
            raise ValueError('invalid session limits')
        self._ttl=ttl_seconds; self._max=max_sessions; self._clock=clock
        self._sessions={}; self._lock=Lock()

    def _prune(self, now):
        for key in [k for k,(_,deadline) in self._sessions.items() if now>=deadline]:
            del self._sessions[key]

    def start(self, task, trusted_context):
        """Open a session only when there is a pending suggestion."""
        with self._lock:
            now=self._clock(); self._prune(now)
            if len(self._sessions)>=self._max:
                return {'session_status':'capacity_reached'}
            flow=SchedulingFlow(); response=flow.submit(task,trusted_context)
            if response['offers']:
                session_id=str(uuid4())
                self._sessions[session_id]=(flow,self._clock()+self._ttl)
                return {'session_status':'awaiting_decision','session_id':session_id,'response':response}
            return {'session_status':'complete','session_id':None,'response':response}

    def decide(self, session_id, offer_id, accepted, trusted_context):
        """Consume one offer once; use freshly supplied trusted context for B."""
        with self._lock:
            now=self._clock(); self._prune(now)
            if not isinstance(session_id,str) or session_id not in self._sessions:
                return {'session_status':'unknown_or_expired'}
            flow,deadline=self._sessions[session_id]
            response=flow.decide(offer_id,accepted,trusted_context)
            status=response.get('flow_status')
            if status in ('invalid_decision','unknown_offer'):
                return {'session_status':'awaiting_decision','session_id':session_id,'response':response}
            if status=='rechecked' and response.get('offers'):
                self._sessions[session_id]=(flow,self._clock()+self._ttl)
                return {'session_status':'awaiting_decision','session_id':session_id,'response':response}
            del self._sessions[session_id]
            return {'session_status':'complete','session_id':None,'response':response}
