from pathlib import Path
import json,csv,collections
p=Path(__file__).resolve().parent/'players'
ds={f.stem:json.loads(f.read_text()) for f in p.glob('*.json')}
def terminal(x):return x['status']!='ongoing' or bool(x['reason'])
rows=[]
for cat in ['main','blind','excluded']:
 for role in ['case','love','fight','wild']:
  for seed in [7,29,83]:
   tag=role+str(seed)
   if cat=='blind':tag='blind'+tag
   elif cat=='main' and not terminal(ds[tag]):tag='redo'+tag
   elif cat=='excluded' and terminal(ds[tag]):continue
   if tag not in ds:continue
   d=ds[tag];t=d['turns'];a=[u[1] for u in t]
   rows.append([cat,tag,d['reason'] or d['status'],len(t),sum(x[4]=='executed' for x in t),len(set(a)),a.count('talk')+a.count('social')+a.count('confront'),a.count('move'),d['final'][0],d['final'][1],d['final'][2],len(d['clues']),len(d['verdicts']),sum(not x[1] for x in d['calls'])])
with (p/'cohorts.csv').open('w',encoding='utf-8-sig') as f:
 w=csv.writer(f);w.writerow(['組別','場次','結局','決策','執行','行動種類','社交','移動','好感','信任','懷疑','線索','審查','回退或重請']);w.writerows(rows)
for r in rows:print(*r)
for key in ['main','paired','blind','excluded']:
 b=[r for r in rows if (r[0]=='main' and ('love' in r[1] or 'fight' in r[1]))] if key=='paired' else [r for r in rows if r[0]==key]
 print(key,len(b),[sum(r[i] for r in b) for i in [3,4,6,7,11,12]],collections.Counter(x[1] for r in b for x in ds[r[1]]['turns']))
