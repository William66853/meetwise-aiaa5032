import unittest
from evaluation_checks import assess

class AssessmentTests(unittest.TestCase):
    def setUp(self): self.oracle=[('t1','r1',1.0),('t2','r2',0.5)]
    def test_timeout_is_not_proven_infeasible(self):
        r=assess({'status':'timeout','candidates':[]},[])
        self.assertFalse(r['status_correct']); self.assertTrue(r['candidate_valid'])
    def test_invalid_candidate_and_inflated_score(self):
        r=assess({'status':'feasible','candidates':[{'start':'t2','room':'r2','score':1.0}]},self.oracle)
        self.assertTrue(r['candidate_valid']); self.assertFalse(r['score_correct']); self.assertFalse(r['optimal'])
        r=assess({'status':'feasible','candidates':[{'start':'wrong','room':'r2','score':1.0}]},self.oracle)
        self.assertFalse(r['candidate_valid']); self.assertFalse(r['optimal'])
    def test_feasible_missing_candidate_and_false_infeasible(self):
        r=assess({'status':'infeasible_proven','candidates':[]},self.oracle)
        self.assertFalse(r['status_correct']); self.assertFalse(r['candidate_valid']); self.assertIsNone(r['optimal'])
    def test_correct_solution_and_correct_infeasible(self):
        r=assess({'status':'feasible','candidates':[{'start':'t1','room':'r1','score':1.0}]},self.oracle)
        self.assertTrue(all((r['status_correct'],r['candidate_valid'],r['score_correct'],r['optimal'])))
        r=assess({'status':'infeasible_proven','candidates':[]},[])
        self.assertTrue(r['status_correct']); self.assertIsNone(r['optimal'])
