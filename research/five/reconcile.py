"""Audit recorded trajectories, leaving all original records unchanged."""
from pathlib import Path
import csv,json,collections
root=Path(__file__).resolve().parent/'players'
data={f.stem:json.loads(f.read_text()) for f in root.glob('*.json')}
rows=[];calls=collections.Counter();fails=collections.Counter();actions=collections.Counter()
for role in ['case','love','fight','wild','blindlove','blindfight']:
 for seed in [7,29,83]:
  name=role+str(seed)
  tag=next((k for k in ['redo'+name,name] if k in data and data[k]['reason']),name)
  if tag not in data:
   rows.append([name,'無終局快照']);continue
  d=data[tag];t=d['turns']
  result=d['reason'] or '未結算'
  if result and d['status']=='ongoing' and d['reason']:
   result+='（GM 停止，另查裁決理由）'
  rows.append([tag,result,d['day'],len(t),sum(x[4]=='executed' for x in t),sum(x[1]=='talk' for x in t),sum(x[1]=='move' for x in t),*d['final']])
  if not d['reason'] or role.startswith('blind'):continue
  actions.update(x[1] for x in t)
  for k,ok,_ in d['calls']:
   calls[k]+=1
   if not ok:fails[k]+=1
with (root/'audit.csv').open('w',encoding='utf-8-sig') as f:
 w=csv.writer(f);w.writerow(['場次','結果','天數','玩家決策','執行','對話','移動','好感','信任','懷疑']);w.writerows(rows)
print(calls,fails,actions)
