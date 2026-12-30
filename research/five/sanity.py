import sys,tempfile,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'agent-game'))
os.environ['LLM_PROVIDER']='stub'
from core.bootstrap import build_engine
from core.schema import KillerOutput,KillerToolCall,CognitionStage,ArbiterDecision
from version import *
with tempfile.TemporaryDirectory() as d:
 e=build_engine(runs_dir=Path(d));s=e.new_game(seed=7)
 s.killer_room=s.player_room='hall'
 for mode in ['low','remote','blocked','no_defense','defense','gm','escalation']:
  b=s.model_copy(deep=True)
  if mode!='low':b.cognition_stage=CognitionStage.EXPOSED;b.suspicion=95
  if mode=='remote':b.killer_room='kitchen'
  if mode=='defense':b.inventory.append('I_PIN')
  o=KillerOutput(actions=[KillerToolCall(tool='attempt_kill')])
  dec=ArbiterDecision(approved=mode!='blocked')
  if mode=='gm':o=KillerOutput();dec.override_action='attempt_kill'
  if mode=='escalation':o=KillerOutput();dec=None
  for _ in range(2 if mode=='escalation' else 1):apply_killer_output(b,e.case,e.persona,o,arbiter_decision=dec)
  print(mode,b.status.value,b.escape_chance,b.ending_reason)
  assert (b.status.value=='dead')==(mode in ['no_defense','gm','escalation'])
  assert b.escape_chance==(mode=='defense')
 L=Layers()
 e._record(s,'player','secret','private',player=True,killer=False)
 e._record(s,'killer','killer_speech','我答應你明天開書房。',player=True,killer=True)
 assert 'private' not in str(L.view(s)) and len(L.promises)==1 and not L.promises[0]['done']
 apply_killer_output(s,e.case,e.persona,KillerOutput(actions=[KillerToolCall(tool='unlock',args={'door':'study'})]))
 L.sync(s); assert L.promises[0]['done']
 print('memory ok')
