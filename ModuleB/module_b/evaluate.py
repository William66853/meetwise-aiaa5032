"""Reproducible paired experiment, with an independently enumerated oracle."""
import argparse, csv, json, random, statistics
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from scheduler import schedule
from evaluation_checks import assess

root=Path(__file__).parent
parser=argparse.ArgumentParser()
parser.add_argument('--seed',type=int,default=5032)
parser.add_argument('--cases',type=int,default=300)
parser.add_argument('--output',default='results/evaluation_results.csv',help='Output path relative to module_b, or an absolute path')
args=parser.parse_args()
if args.cases < 1: parser.error('--cases must be positive')
base=json.loads((root/'example.json').read_text(encoding='utf-8'))
rng=random.Random(args.seed); rows=[]
origin=datetime(2026,12,1,1,tzinfo=timezone.utc)
def stamp(n): return (origin+timedelta(minutes=30*n)).isoformat().replace('+00:00','Z')
for i in range(args.cases):
    t=deepcopy(base['task']); c=deepcopy(base['context']); t['request_id']=str(i)
    t['preferred_start']=stamp(rng.randrange(7)); t['preferred_room']=rng.choice(['R1','R2'])
    t['attendees']=rng.choice([10,20,26,40]); c['events']=[]
    for j in range(rng.randrange(5)):
        n=rng.randrange(7); c['events'].append({'start':stamp(n),'end':stamp(n+1),'room':rng.choice(['R1','R2']), 'participants':rng.choice([[],['p1']])})
    # Oracle uses integer slot indices and separate logic from the implementation.
    feasible=[]
    for n in range(7):
        for room in c['rooms']:
            if room['capacity']<t['attendees']: continue
            if any(int((datetime.fromisoformat(e['start'].replace('Z','+00:00'))-origin).total_seconds()/1800) in (n,n+1) and (e['room']==room['id'] or 'p1' in e['participants']) for e in c['events']): continue
            feasible.append((stamp(n),room['id'],0.5*(stamp(n)==t['preferred_start'])+0.5*(room['id']==t['preferred_room'])))
    a=schedule(t,c,'ranked'); b=schedule(t,c,'first')
    for name,res in [('ranked',a),('first',b)]:
        cand=res['candidates'][0] if res['candidates'] else None
        checks=assess(res,feasible)
        rows.append({'case':i,'method':name,'status':res['status'],'score':cand['score'] if cand else '', 'oracle_feasible':bool(feasible),'valid':all(checks[k] for k in ('status_correct','candidate_valid','score_correct')),'status_correct':checks['status_correct'],'candidate_valid':checks['candidate_valid'],'score_correct':checks['score_correct'],'oracle_optimal':checks['optimal'], 'checked':res.get('checked',0),'elapsed_ms':res['elapsed_ms']})
output_path=root/args.output
output_path.parent.mkdir(parents=True,exist_ok=True)
with output_path.open('w',newline='',encoding='utf-8') as f:
    w=csv.DictWriter(f,fieldnames=rows[0]); w.writeheader(); w.writerows(rows)
for method in ['first','ranked']:
    group=[r for r in rows if r['method']==method]; scores=[r['score'] for r in group if r['score']!='' and r['valid']]
    print(method, 'cases',len(group),'feasible',len(scores),'invalid',sum(not r['valid'] for r in group),'nonoptimal',sum(r['oracle_optimal'] is False for r in group),'mean_score',round(statistics.mean(scores),4) if scores else None,'mean_checks',round(statistics.mean(r['checked'] for r in group),2))
paired=[(rows[2*i]['score']-rows[2*i+1]['score']) for i in range(args.cases) if rows[2*i]['score']!='' and rows[2*i+1]['score']!='' and rows[2*i]['valid'] and rows[2*i+1]['valid']]
bootstrap=random.Random(2026)
if paired:
    means=sorted(statistics.mean(bootstrap.choices(paired,k=len(paired))) for _ in range(10000))
    print('paired score difference ranked - first:',round(statistics.mean(paired),4), 'bootstrap 95% percentile CI:',round(means[249],4),round(means[9749],4), 'n:',len(paired))
