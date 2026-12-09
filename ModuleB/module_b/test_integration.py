import json, unittest
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from integration import run_module_b, IdempotentScheduler

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        d=json.loads((Path(__file__).parent/'example.json').read_text(encoding='utf-8'))
        self.task,self.context=d['task'],d['context']
        self.task['equipment']=['nonexistent']
    def test_upstream_and_grounded_evidence(self):
        result=run_module_b(self.task,self.context,explanation_client=lambda result:[0])
        self.assertEqual(result['scheduling']['status'],'infeasible_proven')
        self.assertEqual(result['explanation']['evidence'][0],result['scheduling']['evidence'][0])
    def test_failure_and_invalid_response_preserve_verdict(self):
        def fail(result): raise RuntimeError('C unavailable')
        for client in (fail, lambda result:['invented'], lambda result:[999]):
            response=run_module_b(self.task,self.context,explanation_client=client)
            self.assertEqual(response['scheduling']['status'],'infeasible_proven')
            self.assertEqual(response['explanation']['status'],'unavailable')
    def test_client_cannot_mutate_b_result(self):
        def mutate(result): result['status']='feasible'; return []
        self.assertEqual(run_module_b(self.task,self.context,explanation_client=mutate)['scheduling']['status'],'infeasible_proven')
    def test_exact_retry_and_mutated_payload(self):
        cache=IdempotentScheduler()
        first=cache.run(self.task,self.context)['scheduling']
        first['evidence'].clear()
        second=cache.run(self.task,self.context)['scheduling']
        self.assertTrue(second['evidence'])
        changed=deepcopy(self.task); changed['attendees']=11
        self.assertEqual(cache.run(changed,self.context)['scheduling']['evidence'][0]['rule'],'request_id_reused')
        context=deepcopy(self.context); context['snapshot_version']='new'
        self.assertEqual(cache.run(self.task,context)['scheduling']['evidence'][0]['rule'],'request_id_reused')
        changed['request_id']='new-revision'
        self.assertEqual(cache.run(changed,context)['scheduling']['status'],'infeasible_proven')
    def test_concurrent_exact_retries(self):
        cache=IdempotentScheduler()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(lambda _:cache.run(self.task,self.context)['scheduling'],range(20)))
        self.assertTrue(all(r==results[0] for r in results))
    def test_capacity_rejects_new_not_old_retry(self):
        cache=IdempotentScheduler(max_entries=1)
        first=cache.run(self.task,self.context)['scheduling']
        changed=deepcopy(self.task); changed['request_id']='other'
        self.assertEqual(cache.run(changed,self.context)['scheduling']['evidence'][0]['rule'],'retry_cache_full')
        self.assertEqual(cache.run(self.task,self.context)['scheduling'],first)

if __name__=='__main__': unittest.main()
