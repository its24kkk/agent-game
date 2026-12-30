import json,csv
from pathlib import Path
rows=[]
for f in sorted(Path('.').glob('multi?.json'))+sorted(Path('.').glob('cue?.json'))+sorted(Path('.').glob('retry?.json')):
 d=json.loads(f.read_text())
 print(d['name'],d['reflection'])
 for m,turns in d['arms'].items():
  for t in turns:
   gm=(t['gm'] or [{}])[0]
   print(m,t['turn'],int(t['after']),int(t['noGM']),gm.get('override_action','-'),t['speech'])
   rows.append([d['name'],m,t['turn'],t['line'],t['speech'],gm.get('override_action','-'),gm.get('reason',''),int(t['before']),int(t['after']),int(t['noGM']),','.join(t['events'])])
print(len(rows),sum(r[5]!='-' for r in rows),sum(r[8]!=r[9] for r in rows))
with open('multi.csv','w',encoding='utf-8-sig') as f:
 w=csv.writer(f);w.writerow(['場景','鎖定','輪次','玩家','角色','GM','裁決理由','先前達成','本輪達成狀態','同輪無GM','事件']);w.writerows(rows)
