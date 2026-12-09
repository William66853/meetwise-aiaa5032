import copy, json, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from agent_sessions import AgentSessions

class SessionTests(unittest.TestCase):
    def setUp(self):
        data=json.loads((Path(__file__).parent/'example.json').read_text(encoding='utf-8'))
        self.t,self.c=data['task'],data['context']; self.t['equipment']=['microscope']
        self.now=0; self.sessions=AgentSessions(ttl_seconds=10,max_sessions=2,clock=lambda:self.now)
    def start(self):
        r=self.sessions.start(self.t,self.c)
        return r['session_id'],r['response']['offers'][0]['offer_id']
    def test_expiry_and_capacity(self):
        sid,offer=self.start(); self.start()
        self.assertEqual(self.sessions.start(self.t,self.c)['session_status'],'capacity_reached')
        self.now=10
        self.assertEqual(self.sessions.decide(sid,offer,True,self.c)['session_status'],'unknown_or_expired')
        self.assertEqual(self.sessions.start(self.t,self.c)['session_status'],'awaiting_decision')
    def test_accept_uses_current_context_and_once_only(self):
        sid,offer=self.start(); context=copy.deepcopy(self.c)
        context['snapshot_version']='v2'; context['identity']['permissions']=[]
        r=self.sessions.decide(sid,offer,True,context)
        self.assertEqual(r['response']['scheduling']['status'],'needs_information')
        self.assertEqual(r['response']['scheduling']['evidence'][0]['rule'],'permission_denied')
        self.assertEqual(self.sessions.decide(sid,offer,True,context)['session_status'],'unknown_or_expired')
    def test_unknown_and_invalid_decisions_do_not_consume_offer(self):
        sid,offer=self.start()
        self.assertEqual(self.sessions.decide(sid,offer,'yes',self.c)['response']['flow_status'],'invalid_decision')
        self.assertEqual(self.sessions.decide(sid,'wrong',True,self.c)['response']['flow_status'],'unknown_offer')
        self.assertEqual(self.sessions.decide(sid,offer,False,self.c)['response']['flow_status'],'declined')
    def test_parallel_accept_consumes_once(self):
        sid,offer=self.start()
        with ThreadPoolExecutor(max_workers=2) as executor:
            results=list(executor.map(lambda _:self.sessions.decide(sid,offer,True,self.c),range(2)))
        self.assertEqual(sorted(r['session_status'] for r in results),['complete','unknown_or_expired'])

if __name__=='__main__': unittest.main()
