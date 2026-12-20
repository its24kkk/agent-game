"""Read-only, authenticated local developer console. Never mounted in player UI."""
from __future__ import annotations

import json
import os
import secrets
from collections import deque
from pathlib import Path
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"}
security = HTTPBasic(auto_error=False)


def install_developer_routes(app: FastAPI, store, *, provider: str = "", model: str = "") -> None:
    def authorize(credentials: HTTPBasicCredentials | None = Depends(security)):
        username = os.getenv("DEVELOPER_USERNAME", "Developer")
        password = os.getenv("DEVELOPER_PASSWORD", "")
        if not password:
            raise HTTPException(503, "Developer access not configured", headers=HEADERS)
        if not credentials or not (secrets.compare_digest(credentials.username.encode(), username.encode()) &
                                   secrets.compare_digest(credentials.password.encode(), password.encode())):
            raise HTTPException(401, "Authentication required", headers={**HEADERS, "WWW-Authenticate": 'Basic realm="Game Developer"'})

    def run_path(run_id: str) -> Path:
        root = store.root.resolve()
        try:
            if str(UUID(run_id)) != run_id:
                raise ValueError()
        except ValueError:
            raise HTTPException(404, "Run not found")
        path = root / run_id
        if not path.is_dir() or path.is_symlink() or path.resolve().parent != root:
            raise HTTPException(404, "Run not found")
        return path

    def records(path: Path, cap: int = 500) -> list:
        if not path.is_file() or path.is_symlink():
            return []
        rows = []
        with path.open(encoding="utf-8") as f:
            for line in deque(f, maxlen=cap):
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return rows

    def scrub(value):
        # Do not expose configured secrets even if a provider error echoed one.
        if isinstance(value, dict):
            return {k: ("[redacted]" if k.lower() in {"api_key", "authorization", "password", "token"} else scrub(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [scrub(v) for v in value]
        if isinstance(value, str):
            for key in ("DEVELOPER_PASSWORD", "LLM_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"):
                secret = os.getenv(key)
                if secret:
                    value = value.replace(secret, "[redacted]")
        return value

    @app.get("/developer", dependencies=[Depends(authorize)], include_in_schema=False)
    def page():
        return HTMLResponse(PAGE, headers=HEADERS)

    @app.get("/developer/api/runs", dependencies=[Depends(authorize)], include_in_schema=False)
    def runs():
        ids = []
        for entry in store.root.iterdir():
            try:
                p = run_path(entry.name)
                ids.append((p.stat().st_mtime, entry.name))
            except HTTPException:
                continue
        return JSONResponse({"runs": [name for _, name in sorted(ids, reverse=True)], "provider": provider, "model": model}, headers=HEADERS)

    @app.get("/developer/api/runs/{run_id}", dependencies=[Depends(authorize)], include_in_schema=False)
    def run(run_id: str):
        path = run_path(run_id)
        snap_dir = path / "snapshots"
        snapshots = sorted((p for p in snap_dir.glob("*.json") if p.is_file() and not p.is_symlink()), key=lambda p: p.stat().st_mtime_ns, reverse=True) if not snap_dir.is_symlink() else []
        state = {}
        for snapshot in snapshots:
            try:
                state = json.loads(snapshot.read_text(encoding="utf-8"))
                break
            except (OSError, json.JSONDecodeError):
                continue
        return JSONResponse(scrub({"state": state, "agents": records(path / "llm_calls.jsonl"), "events": records(path / "events.jsonl"), "audit": records(path / "intent_audit.jsonl")}), headers=HEADERS)


PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>灰牆之後｜開發者控制台</title><style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#101419;color:#e0e5eb;font:15px system-ui,sans-serif}header{padding:22px 28px;background:#191f27;border-bottom:1px solid #343f4d}h1{font-size:24px;margin:0 0 12px}p{margin:8px 0;color:#aeb9c6}main{padding:23px 28px;max-width:1600px;margin:auto}.controls{display:flex;gap:12px;align-items:center;flex-wrap:wrap}button,select{background:#252d37;color:inherit;border:1px solid #526477;border-radius:5px;padding:9px}button{cursor:pointer}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,450px),1fr));gap:16px}.card{padding:16px;background:#191f27;border:1px solid #364251;border-radius:8px;min-width:0}h2{font-size:17px;margin:0 0 12px;color:#a4d2e9}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:520px;overflow:auto;margin:0;font:13px/1.6 ui-monospace,monospace}details{padding:9px;border-top:1px solid #364251}summary{cursor:pointer;color:#e0e5eb}#status{color:#e8b976}
</style><header><h1>灰牆之後 · 開發者控制台</h1><p>唯讀｜包含未公開劇情與代理輸出，請勿提供玩家。</p><div class="controls"><label for="run">遊戲紀錄</label><select id="run"></select><button id="refresh">重新整理</button><label><input type="checkbox" id="auto" checked> 自動更新（3 秒）</label><span id="status"></span></div></header>
<main><p id="provider"></p><div class="grid"><section class="card"><h2>遊戲狀態 / 兇手計畫</h2><pre id="world"></pre></section><section class="card"><h2>旁白 · 行動理解與結果</h2><div id="gm"></div></section><section class="card"><h2>兇手 · 行動、計畫、記憶</h2><div id="killer"></div></section><section class="card"><h2>規則裁決 · 玩家確認</h2><div id="audit"></div></section><section class="card"><h2>Reasoning · 代理判斷紀錄</h2><div id="reasoning"></div></section><section class="card"><h2>事件時間線（含可見性）</h2><div id="events"></div></section><section class="card"><h2>完整後端狀態</h2><pre id="full"></pre></section></div></main>
<script>
const $=id=>document.getElementById(id), pretty=x=>JSON.stringify(x,null,2);
let busy=false, last='';
function list(id, rows, label){
 const key=pretty(rows); const box=$(id); if(box.dataset.content===key)return;
 box.dataset.content=key;box.replaceChildren();
 if(!rows.length){box.textContent='尚無紀錄';return;}
 rows.slice().reverse().forEach((r,i)=>{const d=document.createElement('details'),s=document.createElement('summary'),p=document.createElement('pre');s.textContent=label(r);p.textContent=pretty(r);d.open=i===0;d.append(s,p);box.append(d);});
}
async function refresh(){if(busy)return;busy=true;
try{const r=await fetch('/developer/api/runs',{cache:'no-store'});if(!r.ok)throw Error('登入或讀取失敗：'+r.status);const info=await r.json();
$('provider').textContent='設定中的模型：'+info.provider+' / '+info.model+'（實際使用／fallback 見每筆代理紀錄）';
const select=$('run'),previous=select.value;
if(pretty(info.runs)!==last){last=pretty(info.runs);select.replaceChildren();info.runs.forEach(id=>{const o=document.createElement('option');o.value=id;o.textContent=id;select.append(o);});if(info.runs.includes(previous))select.value=previous;}
if(!select.value){$('status').textContent='請先開始一局遊戲';return;}
const response=await fetch('/developer/api/runs/'+encodeURIComponent(select.value),{cache:'no-store'});if(!response.ok)throw Error('讀取失敗：'+response.status);const data=await response.json(),s=data.state;
$('world').textContent=pretty({day:s.day,slot:s.slot,actions_in_slot:s.actions_in_slot,total_actions:s.total_actions,player_room:s.player_room,killer_room:s.killer_room,player_profile:s.player_profile,player_skills:s.player_skills,npc_mood:s.npc_mood,npc_attention:s.npc_attention,relationship:{affection:s.affection,trust:s.trust,respect:s.respect,fear:s.fear,vigilance:s.vigilance,suspicion:s.suspicion},deferred_actions:s.deferred_actions,daily_plan:s.daily_plan,plan_history:s.plan_history,memory_summaries:s.memory_summaries,discovered_clues:s.discovered_clues,status:s.status});
$('full').textContent=pretty(s);
const label=a=>a.call_type+' ｜ '+(a.metadata?.provider||'')+(a.metadata?.fallback?' / fallback':'')+' ｜ '+(a.duration_ms??0)+' ms';
list('gm',data.agents.filter(a=>a.call_type.startsWith('narrator')||['gm_adjudicate','case_review','outside_response'].includes(a.call_type)),label);
list('killer',data.agents.filter(a=>a.call_type.startsWith('killer')),label);
list('reasoning',[...data.agents.filter(a=>a.call_type.startsWith('killer')||a.call_type.startsWith('narrator')||a.call_type==='gm_adjudicate'),...data.audit.filter(a=>a.type==='preview')],a=>a.call_type?label(a):'行動理解（含私人意圖）');
list('audit',data.audit,a=>a.type+' ｜ '+(a.timestamp||''));
list('events',data.events,a=>'#'+(a.sequence||'舊紀錄')+' · '+(a.game_minute??'—')+' min · D'+a.day+' '+a.slot+' ｜ '+a.actor+' ｜ '+a.event_type+' ｜ P:'+a.visible_to_player+' K:'+a.visible_to_killer);
$('status').textContent='已更新 '+new Date().toLocaleTimeString();
}catch(e){$('status').textContent=e.message;}finally{busy=false;}}
$('refresh').onclick=refresh;$('run').onchange=refresh;setInterval(()=>{if($('auto').checked)refresh()},3000);refresh();
</script></html>"""
