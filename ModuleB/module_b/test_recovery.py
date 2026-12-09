import copy, json, unittest
from pathlib import Path
from recovery import equipment_relaxation_suggestions

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        d=json.loads((Path(__file__).parent/'example.json').read_text(encoding='utf-8'))
        self.t,self.c=d['task'],d['context']
    def test_relaxation_is_rechecked_and_does_not_modify_request(self):
        self.t['equipment']=['microscope']; original=copy.deepcopy(self.t)
        r=equipment_relaxation_suggestions(self.t,self.c)
        self.assertEqual(r['original_status'],'infeasible_proven')
        self.assertEqual(r['suggestions'][0]['change']['remove_required_equipment'],'microscope')
        self.assertTrue(r['suggestions'][0]['hypothetical']); self.assertEqual(self.t,original)
    def test_no_suggestion_for_unauthorized_or_timeout(self):
        self.t['equipment']=['microscope']; self.c['identity']['verified']=False
        self.assertEqual(equipment_relaxation_suggestions(self.t,self.c)['suggestions'],[])
        self.c['identity']['verified']=True
        self.assertEqual(equipment_relaxation_suggestions(self.t,self.c,max_checks=0)['original_status'],'timeout')
    def test_single_relaxation_insufficient(self):
        self.t['equipment']=['microscope','scanner']
        r=equipment_relaxation_suggestions(self.t,self.c)
        self.assertEqual(len(r['tests']),2); self.assertEqual(r['suggestions'],[])

if __name__=='__main__': unittest.main()
