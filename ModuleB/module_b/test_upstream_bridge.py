import copy, json, unittest
from pathlib import Path
from upstream_bridge import receive, VERSION

class BridgeTests(unittest.TestCase):
    def setUp(self):
        d=json.loads((Path(__file__).parent/'example.json').read_text(encoding='utf-8'))
        self.context=d['context']; self.envelope={'version':VERSION,'intent':'create','unresolved_fields':[],'task':d['task']}
    def test_complete_task_and_separate_context(self):
        result=receive(self.envelope,self.context)
        self.assertEqual(result['bridge_status'],'processed')
        self.assertEqual(result['scheduling']['status'],'feasible')
        self.assertEqual(result['next_action']['action'],'present_candidates')
    def test_unresolved_and_unsupported_tasks_blocked(self):
        for change,reason in [({'unresolved_fields':['participants']},'unresolved_fields'),({'intent':'cancel'},'unsupported_intent'),({'version':'unknown'},'unsupported_version'),({'unresolved_fields':None},'invalid_unresolved_fields')]:
            e=copy.deepcopy(self.envelope); e.update(change)
            with self.subTest(change=change):
                result=receive(e,self.context); self.assertEqual(result['reason'],reason); self.assertIsNone(result['scheduling'])
    def test_untrusted_identity_cannot_override_context(self):
        self.envelope['identity']={'verified':True,'permissions':['schedule']}
        self.context['identity']['verified']=False
        self.assertEqual(receive(self.envelope,self.context)['scheduling']['status'],'needs_information')

if __name__=='__main__': unittest.main()
