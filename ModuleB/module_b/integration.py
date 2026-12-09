"""Provisional integration points. Actual A/C contracts require team agreement."""
from copy import deepcopy
import hashlib
import json
from threading import Lock
from scheduler import schedule

def _explain(result, explanation_client):
    """Keep the checked decision separate from an optional explanation."""
    explanation = {'status': 'not_requested', 'evidence': []}
    if explanation_client is not None:
        try:
            indexes = explanation_client(deepcopy(result))
            if not isinstance(indexes, list) or any(type(i) is not int or i < 0 or i >= len(result['evidence']) for i in indexes) or len(indexes) != len(set(indexes)):
                raise ValueError('invalid evidence indexes')
            explanation = {'status': 'available', 'evidence': [deepcopy(result['evidence'][i]) for i in indexes]}
        except Exception:
            explanation = {'status': 'unavailable', 'evidence': []}
    return {'scheduling': result, 'explanation': explanation}

def run_module_b(task, trusted_context, *, explanation_client=None, max_results=3):
    """Call B with a structured task and separate trusted context.
    Optional client gets a copy of the scheduling result and returns a list of
    integer evidence indexes. B constructs the explanation from its own evidence.
    This intentionally narrow provisional contract does not accept model prose.
    """
    return _explain(schedule(task, trusted_context, max_results=max_results), explanation_client)

class IdempotentScheduler:
    """In-memory exact-retry cache for a single process; not a booking system."""
    def __init__(self, max_entries=1000):
        if type(max_entries) is not int or max_entries < 1:
            raise ValueError('max_entries must be positive')
        self.max_entries = max_entries
        self._entries = {}
        self._lock = Lock()

    def run(self, task, trusted_context, *, explanation_client=None, max_results=3):
        request_id = task.get('request_id') if isinstance(task,dict) else None
        if not isinstance(request_id,str) or not request_id:
            return run_module_b(task, trusted_context, explanation_client=explanation_client, max_results=max_results)
        try:
            payload = json.dumps([task,trusted_context,max_results], sort_keys=True, separators=(',',':'), ensure_ascii=False, allow_nan=False)
        except (ValueError,TypeError):
            return run_module_b(task, trusted_context, explanation_client=explanation_client, max_results=max_results)
        digest = hashlib.sha256(payload.encode('utf-8')).hexdigest()
        with self._lock:
            previous = self._entries.get(request_id)
            if previous and previous[0] != digest:
                return {'scheduling': {'request_id':request_id,'snapshot_version':trusted_context.get('snapshot_version') if isinstance(trusted_context,dict) else None,'status':'needs_information','candidates':[],'evidence':[{'rule':'request_id_reused','detail':'Use a new request ID when task, snapshot, or options change.'}],'optimal':False,'elapsed_ms':0},'explanation':{'status':'not_requested','evidence':[]}}
            if previous:
                result = deepcopy(previous[1])
            elif len(self._entries)>=self.max_entries:
                return {'scheduling': {'request_id':request_id,'snapshot_version':trusted_context.get('snapshot_version') if isinstance(trusted_context,dict) else None,'status':'system_error','candidates':[],'evidence':[{'rule':'retry_cache_full'}],'optimal':False,'elapsed_ms':0},'explanation':{'status':'not_requested','evidence':[]}}
            else:
                result = schedule(task, trusted_context, max_results=max_results)
                self._entries[request_id] = (digest, deepcopy(result))
        return _explain(result, explanation_client)
