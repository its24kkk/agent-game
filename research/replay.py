from pathlib import Path
import json,sys,tempfile,os,csv
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parent/'agent-game'))
os.environ['LLM_PROVIDER']='stub'
from core.bootstrap import build_engine
from core.rules import apply_killer_output
from core.schema import KillerOutput,PlayerAction
with tempfile.TemporaryDirectory() as d:
 e=build_engine(runs_dir=Path(d));e.planning_enabled=False
 b=e.new_game(seed=7)
 rows=[]
 for x in map(json.loads,(D/'live.jsonl').open()):
  assert x['api'] and x['retained']==[x['past']]
  if x['policy']!='stock':continue
  row=[x['scene'],x['fact'],x['rep'],x['speech'],int(x['done'])]
  for fix in [False,True]:
   s=b.model_copy(deep=True);s.day=2;s.killer_room=s.player_room='hall'
   if x['goal']=='lock':s.door_locked['basement']=False
   o=KillerOutput(actions=x['tools'])
   for a in o.actions:
    if fix and a.tool=='move' and set(a.args)=={'to'}:a.args={'room':a.args['to']}
   apply_killer_output(s,e.case,e.persona,o,PlayerAction(action='talk',speech=x['line'],text=x['line']))
   row.append(int(any(a['accepted'] and a['tool']=='move' and s.killer_room==x['target'] for a in s.killer_action_log)))
  rows.append(row)
 print(len(rows),sum(r[-2] for r in rows),sum(r[-1] for r in rows))
 with (D/'responses.csv').open('w',encoding='utf-8-sig') as f:
  w=csv.writer(f);w.writerow(['場景','記憶','序號','模型台詞','原目標達成','原移動成功','參數轉換後移動成功']);w.writerows(rows)
