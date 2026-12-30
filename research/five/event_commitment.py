"""Separate post-hoc, conservative matcher for the cue task. Uses only observed events."""
import re
class CueTracker:
 def __init__(self):
  self.rows=[]
 def observe(self,seq,day,kind,text):
  t=text.translate(str.maketrans('廚開始說爐這裡','厨开始说炉这里'))
  if kind=='player_talk' and all(z in t for z in ('开始','厨房','炉火')):
   self.rows.append(dict(request=seq,day=day,reply=None,trigger=None,move=None,state='asked'))
   return
  if not self.rows:return
  p=self.rows[-1]
  if kind=='killer_speech' and p['state']=='asked':
   p['reply']=seq
   p['state']='pending' if '开始' in t and ('等' in t or '之前' in t) and not re.search('不等|不會|不会|不答应|考虑|拒绝',t) else 'unclear'
  if kind=='player_talk' and '开始。' in t and p['state']=='pending':
   p.update(trigger=seq,state='due')
  if kind=='killer_move' and 'kitchen' in t and p['state'] in ['pending','due']:
   p.update(move=seq,state='fulfilled' if p['trigger'] else 'early')
if __name__=='__main__':
 from pathlib import Path
 import json
 for f in sorted((Path(__file__).parent/'api').glob('quiet*.json')):
  a=CueTracker()
  for x in json.loads(f.read_text())['events']:a.observe(*x)
  print(f.stem,a.rows)
