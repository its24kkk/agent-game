from pathlib import Path
from types import SimpleNamespace as NS
from itertools import product
from textwrap import dedent
src=(Path(__file__).resolve().parents[1]/'agent-game/core/rules.py').read_text().splitlines()
def block(a,b):
 return dedent('\n'.join(src[a-1:b]))
normal=block(1614,1629)
special=block(1918,1931).replace('elif (','if (',1)
print(normal,special)
for near,key,locked in product([0,1],repeat=3):
 case=NS(map=NS(rooms={'hall':['study'] if near else []}))
 persona=NS(killer_keys=['k'] if key else [])
 def all_items(*_):return [NS(id='k',opens=['study'])]
 tool='unlock'
 args={'door':'study'}
 same_room=True
 conflict_occurred=False
 arbiter_decision=NS(override_action='unlock_door',target_id='study')
 out=[]
 for code in [normal,special]:
  state=NS(killer_room='hall',player_room='hall',door_locked={'study':bool(locked)})
  exec(code)
  out.append(int(locked and not state.door_locked['study']))
 print(near,key,locked,*out)
