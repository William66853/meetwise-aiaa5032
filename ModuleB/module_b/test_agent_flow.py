import copy, json, unittest
from pathlib import Path
from agent_flow import SchedulingFlow

class FlowTests(unittest.TestCase):
    def setUp(self):
        d=json.loads((Path(__file__).parent/'example.json').read_text(encoding='utf-8'))
        self.task,self.context=d['task'],d['context']; self.task['equipment']=['microscope']
        self.flow=SchedulingFlow()
    def test_accept_rechecks_a_new_task_without_mutating_original(self):
        original=copy.deepcopy(self.task)
        first=self.flow.submit(self.task,self.context)
        self.assertEqual(first['next_action']['action'],'offer_adjustment')
        result=self.flow.decide(first['offers'][0]['offer_id'],True,self.context)
        self.assertEqual(result['flow_status'],'rechecked'); self.assertEqual(result['scheduling']['status'],'feasible')
        self.assertNotEqual(result['previous_request_id'],result['revised_request_id'])
        self.assertEqual(self.task,original)
    def test_no_consent_or_unknown_offer_never_schedules(self):
        first=self.flow.submit(self.task,self.context); offer=first['offers'][0]['offer_id']
        self.assertEqual(self.flow.decide(offer,'yes',self.context)['flow_status'],'invalid_decision')
        self.assertEqual(self.flow.decide('unknown',True,self.context)['flow_status'],'unknown_offer')
        self.assertEqual(self.flow.decide(offer,False,self.context)['flow_status'],'declined')
        self.assertEqual(self.flow.decide(offer,True,self.context)['flow_status'],'no_pending_offer')
    def test_changed_context_is_revalidated(self):
        first=self.flow.submit(self.task,self.context); new=copy.deepcopy(self.context)
        new['snapshot_version']='new-version'; new['identity']['permissions']=[]
        result=self.flow.decide(first['offers'][0]['offer_id'],True,new)
        self.assertEqual(result['scheduling']['status'],'needs_information')
        self.assertEqual(result['scheduling']['evidence'][0]['rule'],'permission_denied')
        self.assertEqual(result['scheduling']['snapshot_version'],'new-version')
    def test_new_submission_invalidates_old_offer(self):
        first=self.flow.submit(self.task,self.context)
        other=copy.deepcopy(self.task); other['equipment']=[]
        self.flow.submit(other,self.context)
        self.assertEqual(self.flow.decide(first['offers'][0]['offer_id'],True,self.context)['flow_status'],'no_pending_offer')

if __name__=='__main__': unittest.main()
