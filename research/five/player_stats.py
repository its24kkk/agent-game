from pathlib import Path
import json,collections,csv
root=Path(__file__).resolve().parent/'players'
logs=[json.loads(p.read_text()) for p in sorted(root.glob('*.json'))]
calls=collections.Counter();fails=collections.Counter();acts=collections.Counter();scores=[];steps=[];ends=[]
for x in logs:
 t=x['turns'];n=x['tag'];cc=collections.Counter(a[1] for a in t);acts.update(cc)
 for k,ok,_ in x['calls']:
  calls[k]+=1
  if not ok:fails[k]+=1
 assert len(t)<=sum(k=='player' and ok for k,ok,_ in x['calls'])
 scores.append([n,x['day'],x['minutes'],x['reason'] or x['status'],len(t),sum(a[4]=='executed' for a in t),len(cc),len(x['clues']),*x['final'],len(x['verdicts']),sum(k=='player' and not ok for k,ok,_ in x['calls'])])
 print(*scores[-1],','.join(cc))
 for j,a in enumerate(t):steps.append([n,j+1,*a])
 for v in x['verdicts']:ends.append([n,v['title'],v['final'],v['accepted'],v['reason'],v['sources']])
for fn,header,rows in [('results','分支 天 分鐘 結局 操作 執行 類型 線索 好感 信任 懷疑 結局審查 玩家無效呼叫',scores),('choices','分支 序號 日 行動 目標 文字 結果 回饋 所在地',steps),('verdicts','分支 標題 終局 採用 理由 來源',ends)]:
 with (root/(fn+'.csv')).open('w',encoding='utf-8-sig') as f:
  w=csv.writer(f);w.writerow(header.split());w.writerows(rows)
print(calls,fails,acts,len(steps),len(ends),(root/'requests').read_text())
