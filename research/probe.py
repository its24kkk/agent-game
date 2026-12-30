from pathlib import Path
import sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'agent-game'))
from core.bootstrap import build_engine
with tempfile.TemporaryDirectory() as d:
 e=build_engine(runs_dir=Path(d));g=e.killer.gateway
 s=e.new_game(seed=7)
 print(str(g.latest_calls[s.game_id].keys()))
 print(g.game_token_usage)
 print([type(v).__name__ for v in g.latest_calls[s.game_id].values()])
 print(g.latest_calls)
