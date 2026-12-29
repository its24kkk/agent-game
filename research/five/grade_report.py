import json,csv,collections
from pathlib import Path
root=Path(__file__).resolve().parent/'graded'
data=[json.loads(f.read_text()) for f in sorted(root.glob('new_*.json'))]
calls=collections.Counter();fails=collections.Counter();actions=collections.Counter();levels=collections.Counter()
rows=[];records=[];decisions=[]
for x in data:
 tag=x['tag'];ts=x['turns'];vs=x['verdicts']
 for k,ok,n in x['calls']:
  calls[k]+=1
  if not ok:fails[k]+=1
 actions.update(t[1] for t in ts)
 for i,t in enumerate(ts):decisions.append([tag,i+1,*t])
 for v in vs:
  levels[v['level']]+=1
  records.append([tag,v['index'],v['day'],v['requested'],v['level'],v['title'],v['valid'],v['accepted'],v['sources'],v['reason']])
 rows.append([tag,x['day'],x['minutes'],x['reason'] or x['status'],len(ts),sum(t[4]=='executed' for t in ts),len(vs),len(x['clues']),*x['final'],sum(not a[1] for a in x['calls'])])
 print(*rows[-1])
for name,h,b in [('summary','分支 最后日 分钟 结局 决策 执行 审查 线索 好感 信任 怀疑 回退或重请',rows),('grades','分支 序号 日 原提议 生效级别 标题 证据通过 玩家接受 来源 理由',records),('actions','分支 步数 日 行动 对象 内容 结果 反馈 房间',decisions)]:
 with (root/(name+'.csv')).open('w',encoding='utf-8-sig') as f:
  w=csv.writer(f);w.writerow(h.split());w.writerows(b)
print(dict(calls),dict(fails),dict(actions),dict(levels),len(decisions),sum(r[5] for r in rows),(root/'requests').read_text())
