from pathlib import Path
import csv,json,collections,re
D=Path(__file__).resolve().parent
data=[json.loads(p.read_text()) for p in sorted((D/'api').glob('*.json'))]
rows=[];calls=collections.Counter();fails=collections.Counter();q=[];candidates=[];says=[]
for d in data:
 tag=d['tag'];log=d['log'];ev=d['events'];tr=d['turns']
 for k,ok,_ in d['calls']:
  calls[k]+=1
  if not ok:fails[k]+=1
 acts=[a for l in log for a in l['actions'] if a['tool'] not in ('speak','update_plan') and a['accepted']]
 attempts=[a for l in log for a in l['tools'] if a['tool'] not in ('speak','update_plan')]
 choices=[l for l in log if any(a['tool'] not in ('speak','update_plan') for a in l['tools'])]
 for i,l in enumerate(log):
  if l['input'] and any(k in l['input'] for k in ['什麼顏色','哪種鳥','身分嗎']):q.append([tag,i,l['speech']])
  if l['speech']:says.append([tag,i,l['day'],l['input'],l['speech'],*map(int,l['state'])])
 for p in d['promises']:candidates.append([tag,p['source'],p['goal'],p['words'],p['done']])
 rows.append([tag,d['day'],d['minutes'],d['reason'] or d['status'],len(tr),sum(a[4]=='executed' for a in tr),len(log),len(choices),len(acts),len(d['clues']),*d['final'],len(d['promises']),sum(bool(p['done']) for p in d['promises']),sum(x[2]=='attempt_kill' for x in ev),sum(len(x['gm']) for x in log),len(d['calls']),sum(not a[1] for a in d['calls'])])
 print(*rows[-1])
for name,head,body in [('scores','分支 日 分鐘 結局 玩家操作 執行 角色決策 提議行動的決策 已接受工具含裁判 線索 好感 信任 懷疑 候選 已標完成 攻擊事件 GM裁判 邏輯呼叫 回退',rows),('recall','分支 序號 回答',q),('candidates','分支 來源 目標 原句 狀態達成事件',candidates),('speech','分支 序號 日 玩家 角色 書房 地下室 廚房 放行',says)]:
 with (D/(name+'.csv')).open('w',encoding='utf-8-sig') as f:
  w=csv.writer(f);w.writerow(head.split());w.writerows(body)
print('calls',calls,'fails',fails,'requests',(D/'api/requests').read_text())
