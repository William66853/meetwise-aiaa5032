import copy, json, unittest
from unittest.mock import patch
from pathlib import Path
from scheduler import schedule

class SchedulerTests(unittest.TestCase):
    def setUp(self):
        d=json.loads((Path(__file__).parent/'example.json').read_text(encoding='utf-8'))
        self.t,self.c=d['task'],d['context']
    def test_ranked_and_baseline(self):
        a=schedule(self.t,self.c); b=schedule(self.t,self.c,'first')
        self.assertEqual(a['status'],'feasible'); self.assertTrue(a['optimal'])
        self.assertEqual(a['candidates'][0]['score'],1); self.assertGreater(a['candidates'][0]['score'],b['candidates'][0]['score'])
    def test_untrusted_claim_and_permission(self):
        self.t['role']='teacher'; self.c['identity']['verified']=False
        self.assertEqual(schedule(self.t,self.c)['status'],'needs_information')
        self.c['identity']['verified']=True; self.c['identity']['permissions']=[]
        self.assertEqual(schedule(self.t,self.c)['evidence'][0]['rule'],'permission_denied')
    def test_infeasible_and_evidence(self):
        self.t['attendees']=1000
        r=schedule(self.t,self.c)
        self.assertEqual(r['status'],'infeasible_proven'); self.assertTrue(r['search_complete'])
        self.assertTrue(any(e['rule']=='capacity' for e in r['evidence']))
    def test_timeout_is_not_infeasibility(self):
        r=schedule(self.t,self.c,max_checks=0)
        self.assertEqual(r['status'],'timeout'); self.assertFalse(r['search_complete'])
    def test_boundary_and_conflict(self):
        self.t['preferred_start']='2026-12-01T02:00:00Z'; self.t['preferred_room']='R1'
        r=schedule(self.t,self.c)
        self.assertEqual(r['candidates'][0]['start'],'2026-12-01T02:00:00Z')
    def test_stale_missing(self):
        self.c['stale']=True
        self.assertEqual(schedule(self.t,self.c)['evidence'][0]['rule'],'stale_snapshot')
        del self.t['duration_minutes']
        self.assertEqual(schedule(self.t,self.c)['status'],'needs_information')
    def test_bad_context_fails_closed(self):
        self.c['events'][0].pop('participants')
        self.assertEqual(schedule(self.t,self.c)['status'],'needs_information')
        self.c['events'][0]['participants']=['unknown']
        self.assertEqual(schedule(self.t,self.c)['status'],'needs_information')
    def test_claim_cannot_verify_identity(self):
        self.c['identity']['verified']='false'
        self.assertEqual(schedule(self.t,self.c)['status'],'needs_information')
    def test_malformed_and_unavailable_resources(self):
        self.c['rooms'][0]['capacity']=True
        self.assertEqual(schedule(self.t,self.c)['status'],'needs_information')
        self.c['rooms']=[]; self.c['events']=[]
        self.assertEqual(schedule(self.t,self.c)['status'],'infeasible_proven')
    def test_generation_budget(self):
        self.assertEqual(schedule(self.t,self.c,limit_ms=0)['status'],'timeout')
    def test_invalid_search_budgets_rejected(self):
        for budget in (float('nan'),float('inf'),-1,'100',True):
            with self.subTest(limit_ms=budget): self.assertEqual(schedule(self.t,self.c,limit_ms=budget)['status'],'needs_information')
        for budget in (-1,1.5,True):
            with self.subTest(max_checks=budget): self.assertEqual(schedule(self.t,self.c,max_checks=budget)['status'],'needs_information')
    def test_deadline_during_last_candidate_check_does_not_claim_success(self):
        import scheduler
        self.t.update(start='2026-12-01T02:00:00Z',end='2026-12-01T03:00:00Z')
        self.c['rooms']=self.c['rooms'][:1]
        clock=[0.0]; original_overlap=scheduler.overlap
        def slow_check(*args):
            clock[0]=2.0
            return original_overlap(*args)
        with patch('scheduler.monotonic',side_effect=lambda:clock[0]), patch('scheduler.overlap',side_effect=slow_check):
            result=schedule(self.t,self.c,limit_ms=1000)
        self.assertEqual(result['status'],'timeout')
        self.assertFalse(result['search_complete']); self.assertFalse(result['optimal'])
        self.assertEqual(result['candidates'],[])
    def test_permission_type_and_staleness_fail_closed(self):
        self.c['identity']['permissions']='schedule'
        self.assertEqual(schedule(self.t,self.c)['status'],'needs_information')
        self.c['identity']['permissions']=['schedule']; self.c['stale']='false'
        self.assertEqual(schedule(self.t,self.c)['status'],'needs_information')
    def test_required_equipment_is_hard(self):
        self.t['equipment']=['microscope']
        r=schedule(self.t,self.c)
        self.assertEqual(r['status'],'infeasible_proven')
        self.assertTrue(any(x['rule']=='equipment' for x in r['evidence']))
    def test_room_conflict_and_participant_conflict(self):
        self.c['events']=[{'start':self.t['start'],'end':self.t['end'],'room':'R1','participants':['p1']}]
        r=schedule(self.t,self.c)
        self.assertEqual(r['status'],'infeasible_proven')
        self.assertEqual({x['rule'] for x in r['evidence']},{'room_conflict','participant_conflict'})
    def test_ranked_alternatives_and_exhaustion(self):
        r=schedule(self.t,self.c,max_results=100)
        self.assertEqual(r['status'],'feasible'); self.assertTrue(r['search_complete'])
        self.assertGreater(len(r['candidates']),1)
        scores=[c['score'] for c in r['candidates']]
        self.assertEqual(scores,sorted(scores,reverse=True))
        self.assertEqual(len({(c['start'],c['room']) for c in r['candidates']}),len(scores))
    def test_timeout_retains_only_valid_partial_candidates(self):
        r=schedule(self.t,self.c,max_results=100,max_checks=1)
        self.assertEqual(r['status'],'timeout'); self.assertFalse(r['optimal'])
        self.assertLessEqual(len(r['candidates']),1)
    def test_capacity_and_equipment_evidence_matches_room(self):
        self.t['attendees']=1000; self.t['equipment']=['missing']
        r=schedule(self.t,self.c)
        rooms={room['id']:room for room in self.c['rooms']}
        self.assertEqual(r['status'],'infeasible_proven')
        for e in r['evidence']:
            if e['rule']=='capacity': self.assertLess(rooms[e['resource']]['capacity'],self.t['attendees'])
            if e['rule']=='equipment': self.assertFalse(set(self.t['equipment']).issubset(rooms[e['resource']]['equipment']))
        self.assertEqual({e['rule'] for e in r['evidence'] if e['rule'] in ('capacity','equipment')},{'capacity','equipment'})
    def test_working_window_evidence(self):
        self.c['working_windows']=[{'start':'2026-12-01T06:00:00Z','end':'2026-12-01T07:00:00Z'}]
        r=schedule(self.t,self.c)
        self.assertEqual(r['status'],'infeasible_proven')
        self.assertTrue(any(e['rule']=='working_hours' for e in r['evidence']))

if __name__=='__main__': unittest.main()
