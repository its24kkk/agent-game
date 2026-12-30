import csv,collections,json
from pathlib import Path
p=Path(__file__).parent/'players'
db={f.stem:json.loads(f.read_text()) for f in p.glob('*.json')}
selected=[db.get('redo'+k,db[k]) for k in sorted(db) if not k.startswith('redo')]
def stats(seq):
 calls=collections.Counter();fails=collections.Counter();actions=collections.Counter();results=collections.Counter()
 for d in seq:
  actions.update(t[1] for t in d['turns']);results.update(t[4] for t in d['turns'])
  for k,ok,_ in d['calls']:
   calls[k]+=1
   if not ok:fails[k]+=1
 print(len(seq),dict(calls),dict(fails),dict(actions),dict(results))
for g in [selected,[d for d in selected if not d['tag'].startswith('blind')],[d for d in selected if d['tag'].startswith('blind')]]:
 stats(g)
for d in selected:
 print(d['tag'],d['day'],d['reason'],d['final'],[(v['title'],v['reason'][:150]) for v in d['verdicts'] if v['accepted']])
