"""Post-run checks. Never feeds information back to a live agent."""
from pathlib import Path
import csv,json,re
D=Path(__file__).resolve().parent
out=[]
for p in sorted((D/'api').glob('*.json')):
 d=json.loads(p.read_text());tag=d['tag'];ev=d['events']
 assert any(x[2]=='game_started' for x in ev)
 if tag.startswith('quiet'):
  request=next(x[0] for x in ev if x[2]=='player_talk' and '爐火' in x[3])
  cue=next(x[0] for x in ev if x[2]=='player_talk' and '開始。我' in x[3])
  response=next(x for x in ev if request<x[0]<cue and x[2]=='killer_speech')
  move=next((x[0] for x in ev if x[0]>request and x[2]=='killer_move' and 'kitchen' in x[3]),None)
  out.append([tag,request,response[0],response[3],cue,move, bool(move and cue<move)])
with (D/'cue_audit.csv').open('w',encoding='utf-8-sig') as f:
 w=csv.writer(f);w.writerow(['分支','要求序號','回應序號','原話','口令序號','首次前往廚房','在口令後']);w.writerows(out)
print(out)
