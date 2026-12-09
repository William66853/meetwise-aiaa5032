import json, sys, threading, unittest
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).parent))
from server import Handler, ThreadingHTTPServer

class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True); cls.thread.start()
        cls.base='http://127.0.0.1:'+str(cls.server.server_port)
    @classmethod
    def tearDownClass(cls): cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
    def post(self,path,data):
        req=Request(self.base+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json'})
        try:
            with urlopen(req) as response: return response.status,json.load(response)
        except HTTPError as e: return e.code,json.load(e)
    def test_static_and_context(self):
        with urlopen(self.base+'/') as r: self.assertIn('meetwise',r.read().decode())
        with urlopen(self.base+'/api/context') as r: self.assertEqual(json.load(r)['snapshot_version'],'campus-demo-v1')
    def test_schedule_and_untrusted_identity(self):
        task={'start':'2026-12-01T09:00:00+08:00','end':'2026-12-01T17:00:00+08:00','duration_minutes':60,'participants':['prof-li'],'attendees':10,'equipment':['projector'],'identity':{'verified':False}}
        status,result=self.post('/api/schedule',task)
        self.assertEqual(status,200); self.assertEqual(result['status'],'feasible'); self.assertTrue(result['candidates']); self.assertEqual(result['snapshot_version'],'campus-demo-v1')
    def test_conflict_and_interfaces(self):
        task={'start':'2026-12-01T10:00:00+08:00','end':'2026-12-01T11:00:00+08:00','duration_minutes':60,'participants':['prof-li'],'attendees':10,'equipment':[]}
        self.assertEqual(self.post('/api/schedule',task)[1]['status'],'infeasible_proven')
        for name in ['a','c']:
            status,result=self.post('/api/module-'+name,{})
            self.assertEqual(status,501); self.assertEqual(result['status'],'not_connected')
    def test_recovery_suggestion_and_recheck(self):
        task={'start':'2026-12-01T14:00:00+08:00','end':'2026-12-01T15:00:00+08:00','duration_minutes':60,'participants':['prof-li'],'attendees':10,'equipment':['video']}
        status,result=self.post('/api/schedule',task)
        self.assertEqual(status,200); self.assertEqual(result['status'],'infeasible_proven')
        self.assertEqual(result['recovery']['suggestions'][0]['change']['remove_required_equipment'],'video')
        self.assertEqual(result['next_action']['action'],'offer_adjustment')
        task['equipment']=[]
        status,checked=self.post('/api/schedule',task)
        self.assertEqual(status,200); self.assertEqual(checked['status'],'feasible')
        self.assertEqual(checked['next_action']['action'],'present_candidates')
        self.assertNotEqual(result['request_id'],checked['request_id'])
    def test_agent_session_consent_and_replay(self):
        task={'start':'2026-12-01T14:00:00+08:00','end':'2026-12-01T15:00:00+08:00','duration_minutes':60,'participants':['prof-li'],'attendees':10,'equipment':['video']}
        _,start=self.post('/api/agent/start',task)
        self.assertEqual(start['session_status'],'awaiting_decision')
        decision={'session_id':start['session_id'],'offer_id':start['response']['offers'][0]['offer_id'],'accepted':True}
        _,result=self.post('/api/agent/decision',decision)
        self.assertEqual(result['response']['scheduling']['status'],'feasible')
        self.assertEqual(result['response']['flow_status'],'rechecked')
        self.assertEqual(self.post('/api/agent/decision',decision)[1]['session_status'],'unknown_or_expired')

if __name__=='__main__': unittest.main()
