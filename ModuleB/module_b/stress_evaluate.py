"""Additional diverse synthetic cases checked against a separate brute-force oracle."""
import csv, random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from scheduler import schedule

rng=random.Random(8327); origin=datetime(2026,12,2,0,tzinfo=timezone.utc)
def ts(minutes): return (origin+timedelta(minutes=minutes)).isoformat().replace('+00:00','Z')
rows=[]
for case in range(300):
    participants=['p'+str(i) for i in range(rng.randint(1,5))]
    rooms=[{'id':'r'+str(i),'capacity':rng.choice([5,15,30,60]),'equipment':rng.choice([[],['screen'],['screen','board']])} for i in range(rng.randint(1,6))]
    duration=rng.choice([30,60,90]); total=rng.choice([180,240,360]); step=30
    task={'request_id':str(case),'start':ts(0),'end':ts(total),'duration_minutes':duration,'slot_minutes':step,'participants':participants,'attendees':rng.choice([5,15,30,60]),'equipment':rng.choice([[],['screen'],['board']]),'preferred_start':ts(rng.randrange(total//step)*step),'preferred_room':rng.choice(rooms)['id']}
    events=[]
    for _ in range(rng.randint(0,12)):
        start=rng.randrange(total//step)*step; end=min(total,start+rng.choice([30,60,90]))
        events.append({'start':ts(start),'end':ts(end),'room':rng.choice(rooms)['id'],'participants':rng.sample(participants,rng.randint(0,len(participants)))})
    context={'identity':{'id':'staff','verified':True,'permissions':['schedule']},'snapshot_version':'stress-v1','participants':participants,'rooms':rooms,'events':events,'working_windows':[{'start':ts(0),'end':ts(total)}]}
    # Oracle uses integer minutes, independent of scheduler's time comparison and evidence code.
    feasible=[]
    for minute in range(0,total-duration+1,step):
        for room in rooms:
            if room['capacity']<task['attendees'] or any(e not in room['equipment'] for e in task['equipment']): continue
            busy=False
            for ev in events:
                a=int((datetime.fromisoformat(ev['start'].replace('Z','+00:00'))-origin).total_seconds()/60)
                b=int((datetime.fromisoformat(ev['end'].replace('Z','+00:00'))-origin).total_seconds()/60)
                if minute<b and a<minute+duration and (ev['room']==room['id'] or any(p in ev['participants'] for p in participants)): busy=True; break
            if not busy:
                s=0.5*(ts(minute)==task['preferred_start'])+0.5*(room['id']==task['preferred_room'])
                feasible.append((ts(minute),room['id'],s))
    feasible.sort(key=lambda v:(-v[2],v[0],v[1]))
    result=schedule(task,context,max_results=3,limit_ms=5000)
    observed=[(c['start'],c['room'],c['score']) for c in result['candidates']]
    expected=feasible[:3]
    correct=result['status']==('feasible' if feasible else 'infeasible_proven') and observed==expected
    rows.append({'case':case,'participants':len(participants),'rooms':len(rooms),'events':len(events),'duration':duration,'oracle_feasible':len(feasible),'status':result['status'],'correct_top3':correct,'elapsed_ms':result['elapsed_ms']})
output_path=Path(__file__).parent/'results'/'stress_results.csv'
output_path.parent.mkdir(parents=True,exist_ok=True)
with output_path.open('w',encoding='utf-8',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=rows[0]); writer.writeheader(); writer.writerows(rows)
print('cases:',len(rows),'feasible:',sum(r['oracle_feasible']>0 for r in rows),'top-3 or status mismatches:',sum(not r['correct_top3'] for r in rows),'max elapsed ms:',max(r['elapsed_ms'] for r in rows))
