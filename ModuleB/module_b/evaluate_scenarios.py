"""Deterministic, manually specified acceptance cases; no human study implied."""
import csv, json
from copy import deepcopy
from pathlib import Path
from scheduler import schedule
from recovery import equipment_relaxation_suggestions
from agent_policy import next_action

ROOT=Path(__file__).parent
base=json.loads((ROOT/'example.json').read_text(encoding='utf-8'))
cases=[]
def add(name,expected,mutate=lambda t,c:None,*,rule=None,checks=100000,action=None):
    t,c=deepcopy(base['task']),deepcopy(base['context']); t['request_id']=name; mutate(t,c)
    cases.append((name,t,c,expected,rule,checks,action))
add('valid','feasible',action='present_candidates')
add('missing_duration','needs_information',lambda t,c:t.pop('duration_minutes'),rule='missing_fields',action='request_clarification')
add('unverified','needs_information',lambda t,c:c['identity'].update(verified=False),rule='unverified_identity',action='request_clarification')
add('denied','needs_information',lambda t,c:c['identity'].update(permissions=[]),rule='permission_denied',action='stop_permission_denied')
add('stale','needs_information',lambda t,c:c.update(stale=True),rule='stale_snapshot',action='refresh_trusted_context')
add('unknown_person','needs_information',lambda t,c:t.update(participants=['unknown']),rule='unknown_participants',action='request_clarification')
add('capacity','infeasible_proven',lambda t,c:t.update(attendees=1000),rule='capacity',action='report_infeasible')
add('equipment','infeasible_proven',lambda t,c:t.update(equipment=['microscope']),rule='equipment',action='report_infeasible')
add('timeout','timeout',checks=0,action='report_timeout')
add('bad_event','needs_information',lambda t,c:c['events'][0].pop('participants'),rule='invalid_input',action='request_clarification')
rows=[]
for name,task,context,expected,rule,checks,action in cases:
    result=schedule(task,context,max_checks=checks)
    actual_action=next_action(result)['action']
    evidence_rules=[e.get('rule') for e in result['evidence']]
    rows.append({'case':name,'expected_status':expected,'actual_status':result['status'],'expected_rule':rule or '',
                 'rule_found':rule is None or rule in evidence_rules,'expected_action':action,'actual_action':actual_action,
                 'pass':result['status']==expected and (rule is None or rule in evidence_rules) and actual_action==action})

# Controlled counterfactual: the known absent equipment is the only changed rule.
task,context=deepcopy(base['task']),deepcopy(base['context']); task['equipment']=['microscope']
out=equipment_relaxation_suggestions(task,context)
suggestions=out['suggestions']
ok=out['original_status']=='infeasible_proven' and len(suggestions)==1 and suggestions[0]['change']=={'remove_required_equipment':'microscope'}
rows.append({'case':'equipment_recovery','expected_status':'infeasible_proven','actual_status':out['original_status'],
             'expected_rule':'equipment relaxation','rule_found':ok,'expected_action':'offer_adjustment',
             'actual_action':next_action({'status':out['original_status'],'search_complete':True,'candidates':[],'evidence':[]},out)['action'],
             'pass':ok and next_action({'status':out['original_status'],'search_complete':True,'candidates':[],'evidence':[]},out)['action']=='offer_adjustment'})
path=ROOT/'results'/'scenario_acceptance.csv'; path.parent.mkdir(parents=True,exist_ok=True)
with path.open('w',encoding='utf-8',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=rows[0]); writer.writeheader(); writer.writerows(rows)
failed=[r['case'] for r in rows if not r['pass']]
print(f'{len(rows)-len(failed)}/{len(rows)} acceptance cases passed; failed: {failed}')
if failed: raise SystemExit(1)
