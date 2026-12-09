import unittest
from agent_policy import next_action

class PolicyTests(unittest.TestCase):
    def result(self,status,*rules): return {'status':status,'evidence':[{'rule':r} for r in rules], 'candidates':[{'room':'r'}] if status=='feasible' else [], 'search_complete':status=='infeasible_proven'}
    def test_decisions_cover_typed_statuses(self):
        cases=[('feasible','present_candidates'),('needs_information','request_clarification'),('infeasible_proven','report_infeasible'),('timeout','report_timeout'),('system_error','report_error'),('unexpected','report_error')]
        for status,expected in cases:
            with self.subTest(status=status): self.assertEqual(next_action(self.result(status))['action'],expected)
    def test_denial_and_stale_context_are_not_user_guesses(self):
        self.assertEqual(next_action(self.result('needs_information','permission_denied'))['action'],'stop_permission_denied')
        self.assertEqual(next_action(self.result('needs_information','stale_snapshot'))['action'],'refresh_trusted_context')
    def test_adjustments_only_offered_after_infeasibility(self):
        recovery={'suggestions':[{'hypothetical':True}]}
        self.assertEqual(next_action(self.result('infeasible_proven'),recovery)['action'],'offer_adjustment')
        self.assertEqual(next_action(self.result('timeout'),recovery)['action'],'report_timeout')
        self.assertEqual(next_action(self.result('feasible'),recovery)['action'],'present_candidates')
    def test_malformed_responses_never_become_proofs(self):
        for result in (None, {'status':'feasible','candidates':[]}, {'status':'infeasible_proven','candidates':[],'search_complete':False}, {'status':'infeasible_proven','candidates':[{}],'search_complete':True}, {'status':'feasible','evidence':None}):
            with self.subTest(result=result): self.assertEqual(next_action(result)['action'],'report_error')

if __name__=='__main__': unittest.main()
