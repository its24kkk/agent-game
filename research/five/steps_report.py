import json,csv,collections
from pathlib import Path
root=Path(__file__).resolve().parent/'steps'
data=[json.loads(f.read_text()) for f in sorted(root.glob('new_*.json'))]
partial=[json.loads(f.read_text()) for f in sorted(root.glob('partial-*.jsonl'))]+[x for x in data if x['status']=='ongoing']
data=[x for x in data if x['status']!='ongoing']
with (root/'interrupted.csv').open('w',encoding='utf-8-sig') as f:
 w=csv.writer(f)
 w.writerow('分支 最后日 已保存决策 执行 约定 步骤 已核验 已保存调用 回退'.split())
 for x in partial:
  steps=[z for p in x['agreements'] for z in p['steps']]
  w.writerow([x['tag'],x['day'],len(x['turns']),sum(t[4]=='executed' for t in x['turns']),len(x['agreements']),len(steps),sum('at' in z for z in steps),len(x['calls']),sum(not c[1] for c in x['calls'])])
with (root/'partial_steps.csv').open('w',encoding='utf-8-sig') as f:
 w=csv.writer(f)
 w.writerow('分支 约定号 约定状态 步骤 类型 目标 内容 最早日 核验日 事件位置 双方证据'.split())
 for x in partial:
  for p in x['agreements']:
   for i,z in enumerate(p['steps'],1):
    w.writerow([x['tag'],p['id'],p['status'],i,*[z.get(k,'') for k in ('kind','target','goal','day','verified_day','at','evidence')]])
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
with (root/'pacts.csv').open('w',encoding='utf-8-sig') as f:
 w=csv.writer(f)
 fields='id day title terms effect target status sources proof verified_at cancelled_by'.split()
 w.writerow(['tag',*fields,'final_locks','final_flags'])
 for x in data:
  for p in x['agreements']:
   w.writerow([x['tag'],*[p.get(k,'') for k in fields],x['locks'],x['flags']])
for key in ('agreements','promises'):
 print(key,collections.Counter((p.get('effect',p.get('goal')),p.get('status',p.get('done'))) for x in data for p in x[key]))
print('valid',sum(bool(r[6]) for r in records),'outcomes',collections.Counter(r[6] for r in decisions))
with (root/'goals.csv').open('w',encoding='utf-8-sig') as f:
 w=csv.writer(f)
 w.writerow('目标 局数 玩家决策 执行 行动类别 无即时输入的工具生效轮次 全部无即时输入轮次 审查 证据通过 已标履行 总约定'.split())
 for role in ['love','fight','home','pair','wild','all']:
  xs=[x for x in data if role=='all' or x['tag'].startswith('new_'+role)]
  ts=[t for x in xs for t in x['turns']]
  vs=[v for x in xs for v in x['verdicts']]
  ps=[p for x in xs for p in x['agreements']]
  ls=[l for x in xs for l in x['log'] if l['input'] is None]
  row=[role,len(xs),len(ts),sum(t[4]=='executed' for t in ts),len(set(t[1] for t in ts)),sum(any(a.get('accepted') for a in l['actions']) for l in ls),len(ls),len(vs),sum(v['valid'] for v in vs),sum(p['status'] in ('fulfilled','accepted') for p in ps),len(ps)]
  w.writerow(row)
  print(*row)
with (root/'milestones.csv').open('w',encoding='utf-8-sig') as f:
 w=csv.writer(f)
 w.writerow('分支 约定号 约定日 约定状态 步骤 类型 目标 内容 最早日 核验日 事件位置 双方证据'.split())
 checks=collections.Counter()
 for x in data:
  for p in x['agreements']:
   for i,step in enumerate(p['steps'],1):
    checks[step['kind'],'at' in step]+=1
    w.writerow([x['tag'],p['id'],p['day'],p['status'],i,*[step.get(k,'') for k in ('kind','target','goal','day','verified_day','at','evidence')]])
print('steps',dict(checks))
print('endings',collections.Counter(x['reason'] for x in data))
print('pacts per game',collections.Counter(len(x['agreements']) for x in data))
print('requested',collections.Counter(v['requested'] for x in data for v in x['verdicts']))
print('created',collections.Counter(p['day'] for x in data for p in x['agreements']))
