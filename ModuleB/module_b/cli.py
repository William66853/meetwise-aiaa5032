import argparse, json
from scheduler import schedule

p=argparse.ArgumentParser(description='Suggestion-only scheduling; context must come from a trusted source.')
p.add_argument('input', help='JSON object with task and trusted context')
p.add_argument('--strategy',choices=['ranked','first'],default='ranked')
p.add_argument('--limit-ms',type=float,default=1000)
p.add_argument('--max-checks',type=int,default=100000)
p.add_argument('--max-results',type=int,default=1)
a=p.parse_args()
with open(a.input,encoding='utf-8') as f: data=json.load(f)
print(json.dumps(schedule(data['task'],data['context'],a.strategy,a.limit_ms,a.max_checks,a.max_results),indent=2))
