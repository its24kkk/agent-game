"""Read-only, authenticated local developer console. Never mounted in player UI."""
from __future__ import annotations

import json
import os
import secrets
from collections import deque
from pathlib import Path
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from .developer_lab import LabRequest, run_lab, test_root

HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY"}
security = HTTPBasic(auto_error=False)


def skill_check_timeline(state: dict) -> list[dict]:
    """Use committed checks in their stored order; enrich legacy rows from matching events."""
    rows = state.get("skill_checks") or []
    events = [
        e for e in state.get("events", [])
        if e.get("event_type") in {"skill_check", "npc_skill_check", "npc_intervention_check"}
    ]
    cursor = 0
    timeline = []
    for check in rows:
        if not isinstance(check, dict):
            continue
        # Some rules update the outcome after the roll event, so match the roll
        # identity rather than the outcome. Never count the event as a second roll.
        def matches(event):
            detail = event.get("details") or {}
            fields = ("skill", "natural_roll", "modifier", "total", "difficulty", "label")
            return all(detail.get(k) == check.get(k) for k in fields)

        event = None
        for i in range(cursor, len(events)):
            if matches(events[i]):
                event = events[i]
                cursor = i + 1
                break
        event = event or {}
        timeline.append({
            "number": len(timeline) + 1,
            "day": check.get("day", event.get("day")),
            "slot": check.get("slot", event.get("slot")),
            "game_minute": event.get("game_minute"),
            "event_sequence": event.get("sequence"),
            "actor": "npc" if event.get("event_type") == "npc_skill_check" or str(check.get("skill", "")).startswith("npc_") else "player",
            "check": check,
        })
    return timeline


def install_developer_routes(app: FastAPI, store, *, provider: str = "", model: str = "", engine=None) -> None:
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

    if engine is not None:
        @app.get("/developer/lab", dependencies=[Depends(authorize)], include_in_schema=False)
        def lab_page():
            return HTMLResponse(LAB_PAGE,headers=HEADERS)

        @app.post("/developer/api/lab", dependencies=[Depends(authorize)], include_in_schema=False)
        def lab_submit(payload: LabRequest, request: Request):
            if request.headers.get("x-developer-test")!="1":
                raise HTTPException(403,"Developer test header required")
            try:
                return JSONResponse(scrub(run_lab(engine,payload)),headers=HEADERS)
            except ValueError as exc:
                raise HTTPException(422,scrub(str(exc)),headers=HEADERS)

        @app.get("/developer/api/lab", dependencies=[Depends(authorize)], include_in_schema=False)
        def lab_history():
            root=test_root(engine)
            rows=[]
            if root.exists():
                for folder in sorted(root.iterdir(),key=lambda p:p.stat().st_mtime,reverse=True):
                    try:
                        if str(UUID(folder.name))!=folder.name or folder.is_symlink(): continue
                    except ValueError: continue
                    path=folder/"lab_report.json"
                    if path.is_file() and not path.is_symlink():
                        rows.append(folder.name)
            return JSONResponse({"tests":rows[:200],"rooms":list(engine.case.map.rooms)},headers=HEADERS)

        @app.get("/developer/api/lab/{test_id}", dependencies=[Depends(authorize)], include_in_schema=False)
        def lab_report(test_id:str):
            try:
                if str(UUID(test_id))!=test_id: raise ValueError()
            except ValueError: raise HTTPException(404,"Test not found")
            folder=test_root(engine)/test_id
            path=folder/"lab_report.json"
            if folder.is_symlink() or not path.is_file() or path.is_symlink(): raise HTTPException(404,"Test not found")
            return JSONResponse(scrub(json.loads(path.read_text(encoding="utf-8"))),headers=HEADERS)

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
        return JSONResponse(scrub({"state": state, "checks": skill_check_timeline(state), "agents": records(path / "llm_calls.jsonl"), "events": records(path / "events.jsonl"), "audit": records(path / "intent_audit.jsonl")}), headers=HEADERS)


PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>灰牆之後｜開發者控制台</title><style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#101419;color:#e0e5eb;font:15px system-ui,sans-serif}header{padding:22px 28px;background:#191f27;border-bottom:1px solid #343f4d}h1{font-size:24px;margin:0 0 12px}p{margin:8px 0;color:#aeb9c6}main{padding:23px 28px;max-width:1600px;margin:auto}.controls{display:flex;gap:12px;align-items:center;flex-wrap:wrap}button,select{background:#252d37;color:inherit;border:1px solid #526477;border-radius:5px;padding:9px}button{cursor:pointer}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,450px),1fr));gap:16px}.card{padding:16px;background:#191f27;border:1px solid #364251;border-radius:8px;min-width:0}h2{font-size:17px;margin:0 0 12px;color:#a4d2e9}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:520px;overflow:auto;margin:0;font:13px/1.6 ui-monospace,monospace}details{padding:9px;border-top:1px solid #364251}summary{cursor:pointer;color:#e0e5eb}#status{color:#e8b976}
.check-panel{margin:0 0 16px}.check-head{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}.check-head h2{margin-bottom:0}.check-count{color:#aeb9c6;font-size:13px}.check-list{max-height:440px;overflow:auto;margin-top:12px}.check-list details{padding:10px 6px}.check-summary{display:flex;gap:8px;align-items:center;flex-wrap:wrap;overflow-wrap:anywhere}.check-title{flex:1;min-width:180px}.check-math{font:13px ui-monospace,monospace;color:#d0dce8}.check-result{display:inline-block;border-radius:4px;padding:3px 7px;background:#303942;color:#e0e5eb;font-size:12px;white-space:nowrap}.check-result.success,.check-result.critical_success{color:#9ee6bc;background:#1b392e}.check-result.failure,.check-result.critical_failure{color:#ffc3c3;background:#44282c}.check-meta{font-size:12px;color:#aeb9c6;margin:8px 0}.check-list pre{max-height:260px}.check-list summary:focus-visible{outline:2px solid #a4d2e9;outline-offset:3px}
</style><header><h1>灰牆之後 · 開發者控制台</h1><p>唯讀｜包含未公開劇情與代理輸出，請勿提供玩家。</p><p><a style="color:#a4d2e9" href="/developer/lab">兇手測試／旁白測試／測試歷史 →</a></p><div class="controls"><label for="run">遊戲紀錄</label><select id="run"></select><button id="refresh">重新整理</button><label><input type="checkbox" id="auto" checked> 自動更新（3 秒）</label><span id="status"></span></div></header>
<main><p id="provider"></p><section class="card check-panel" aria-labelledby="check-title"><div class="check-head"><h2 id="check-title">檢定紀錄 · 骰點與難度</h2><span class="check-count" id="check-count"></span></div><div id="checks" class="check-list" aria-label="檢定紀錄">尚無紀錄</div></section><div class="grid"><section class="card"><h2>遊戲狀態 / 兇手計畫</h2><pre id="world"></pre></section><section class="card"><h2>對話路由 · 當前會話及歷史</h2><pre id="dialogue"></pre><div id="phone"></div></section><section class="card"><h2>旁白 · 行動理解與結果</h2><div id="gm"></div></section><section class="card"><h2>兇手 · 行動、計畫、記憶</h2><div id="killer"></div></section><section class="card"><h2>規則裁決 · 玩家確認</h2><div id="audit"></div></section><section class="card"><h2>Reasoning · 代理判斷紀錄</h2><div id="reasoning"></div></section><section class="card"><h2>事件時間線（含可見性）</h2><div id="events"></div></section><section class="card"><h2>完整後端狀態</h2><pre id="full"></pre></section></div></main>
<script>
const $=id=>document.getElementById(id), pretty=x=>JSON.stringify(x,null,2);
let busy=false, last='';
function list(id, rows, label){
 const key=pretty(rows); const box=$(id); if(box.dataset.content===key)return;
 box.dataset.content=key;box.replaceChildren();
 if(!rows.length){box.textContent='尚無紀錄';return;}
 rows.slice().reverse().forEach((r,i)=>{const d=document.createElement('details'),s=document.createElement('summary'),p=document.createElement('pre');s.textContent=label(r);p.textContent=pretty(r);d.open=i===0;d.append(s,p);box.append(d);});
}
const skillNames={observation:'觀察力',reasoning:'邏輯',persuasion:'說服',deception:'欺瞞',stealth:'潛行',dexterity:'敏捷',composure:'鎮定',npc_inspection:'NPC 搜查',npc_environment:'NPC 環境檢定'};
const outcomeNames={success:'成功',critical_success:'大成功',failure:'失敗',critical_failure:'大失敗'};
const slotNames={morning:'上午',afternoon:'下午',evening:'晚上'};
function renderChecks(rows,runId){
 const box=$('checks'),key=pretty(rows),differentRun=box.dataset.run!==runId;
 if(!differentRun&&box.dataset.content===key)return;
 const opened=new Set(differentRun?[]:Array.from(box.querySelectorAll('details[open]'),el=>el.dataset.number));
 const previousCount=differentRun?0:Number(box.dataset.count||0),scrollTop=differentRun?0:box.scrollTop;
 box.dataset.content=key;box.dataset.run=runId;box.dataset.count=String(rows.length);box.replaceChildren();
 const passed=rows.filter(r=>['success','critical_success'].includes(r.check.outcome)).length;
 const failed=rows.filter(r=>['failure','critical_failure'].includes(r.check.outcome)).length;
 $('check-count').textContent='共 '+rows.length+' 次｜成功 '+passed+'｜失敗 '+failed+'｜最新在上';
 if(!rows.length){box.textContent='尚無檢定紀錄。無需擲骰的行動不會出現在這裡。';return;}
 const span=(className,text)=>{const el=document.createElement('span');el.className=className;el.textContent=text;return el;};
 const value=x=>x??'—';
 rows.slice().reverse().forEach((row,i)=>{
  const c=row.check,d=document.createElement('details'),summary=document.createElement('summary'),line=document.createElement('span'),raw=document.createElement('pre'),meta=document.createElement('p');
  d.dataset.number=String(row.number);line.className='check-summary';
  const actor=row.actor==='npc'?'兇手／NPC':'玩家';
  const skill=skillNames[c.skill]||c.skill||'未標明能力';
  const time=row.day==null?'日期未記錄':'第 '+row.day+' 天 '+(slotNames[row.slot]||row.slot||'');
  line.append(span('check-title','#'+row.number+' · '+time+'｜'+actor+' · '+skill+(c.label?'｜'+c.label:'')));
  line.append(span('check-math',value(c.natural_roll)+' '+(Number(c.modifier)<0?'− '+Math.abs(c.modifier):'+ '+value(c.modifier))+' = '+value(c.total)+' / DC '+value(c.difficulty)));
  const outcome=outcomeNames[c.outcome]||c.outcome||'未記錄',style=Object.hasOwn(outcomeNames,c.outcome)?c.outcome:'';
  line.append(span('check-result '+style,outcome));summary.append(line);
  meta.className='check-meta';
  meta.textContent='骰點：'+(Array.isArray(c.rolls)?c.rolls.join('、'):value(c.natural_roll))+'｜優勢：'+(c.advantage===true?'有':c.advantage===false?'無':'未記錄')+'｜遊戲分鐘：'+value(row.game_minute)+'｜事件序號：'+value(row.event_sequence);
  raw.textContent=pretty(c);d.append(summary,meta,raw);
  d.open=opened.has(d.dataset.number)||(i===0&&row.number>previousCount&&scrollTop===0);
  box.append(d);
 });
 box.scrollTop=scrollTop;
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
$('dialogue').textContent=pretty({active:s.conversation_session_active,target:s.conversation_session_target,turns:s.conversation_turns_in_session,phone_session:s.phone_session,phone_history:s.phone_history,face_to_face_history:s.conversation_history});
const latest={};for(const a of data.agents){if(a.metadata?.provider!=='rules')latest[a.call_type]=a.metadata;}
const modes=Object.entries(latest).map(([name,m])=>name+': '+(m.provider||'未知')+(m.fallback?' ⚠ fallback':'')).join('｜');
$('provider').textContent='設定：'+info.provider+' / '+info.model+'｜此局最後調用：'+(modes||'尚無模型調用紀錄');
renderChecks(data.checks||[],select.value);
const label=a=>a.call_type+' ｜ '+(a.metadata?.provider||'')+(a.metadata?.fallback?' / fallback':'')+' ｜ '+(a.duration_ms??0)+' ms';
list('phone',data.agents.filter(a=>a.call_type==='outside_dialogue'),label);
list('gm',data.agents.filter(a=>a.call_type.startsWith('narrator')||['gm_adjudicate','case_review','outside_response'].includes(a.call_type)),label);
list('killer',data.agents.filter(a=>a.call_type.startsWith('killer')),label);
list('reasoning',[...data.agents.filter(a=>a.call_type.startsWith('killer')||a.call_type.startsWith('narrator')||a.call_type==='gm_adjudicate'),...data.audit.filter(a=>a.type==='preview')],a=>a.call_type?label(a):'行動理解（含私人意圖）');
list('audit',data.audit,a=>a.type+' ｜ '+(a.timestamp||''));
list('events',data.events,a=>'#'+(a.sequence||'舊紀錄')+' · '+(a.game_minute??'—')+' min · D'+a.day+' '+a.slot+' ｜ '+a.actor+' ｜ '+a.event_type+' ｜ P:'+a.visible_to_player+' K:'+a.visible_to_killer);
$('status').textContent='已更新 '+new Date().toLocaleTimeString();
}catch(e){$('status').textContent=e.message;}finally{busy=false;}}
$('refresh').onclick=refresh;$('run').onchange=refresh;setInterval(()=>{if($('auto').checked)refresh()},3000);refresh();
</script></html>"""

LAB_PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>智能體測試平台</title><style>
*{box-sizing:border-box}body{font:15px system-ui;background:#101419;color:#e0e5eb;margin:0}main{max-width:1350px;margin:auto;padding:24px}a{color:#a4d2e9}h1{font-size:24px}h2{font-size:18px}nav{display:flex;flex-wrap:wrap;gap:8px;margin:18px 0}button,select,input,textarea{font:inherit;background:#222b36;color:inherit;border:1px solid #627286;border-radius:5px;padding:8px}button{cursor:pointer}button:disabled{opacity:.5}button.active{background:#315b78}.grid{display:grid;grid-template-columns:minmax(0,380px) minmax(0,1fr);gap:15px}.pane{background:#191f27;padding:16px;border:1px solid #364251;border-radius:7px;min-width:0}label{display:block;margin:10px 0}label select,label textarea{width:100%;margin-top:4px}textarea{resize:vertical}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:450px;overflow:auto;font-size:13px}details{border-top:1px solid #364251;padding:8px 0}summary{cursor:pointer}input[type=range]{width:72%;vertical-align:middle}#status{color:#e8b976}#history{margin-bottom:12px}@media(max-width:750px){.grid{grid-template-columns:1fr}main{padding:12px}}
</style><main><a href="/developer">← 正式遊戲即時監控</a><h1>智能體測試平台</h1><p>使用正式遊戲的模型與裁決規則；所有寫入僅保存於獨立測試紀錄。</p>
<nav><button id="killer" class="active">兇手測試</button><button id="gm">旁白測試</button><button id="hist">測試歷史</button></nav>
<div id="history" hidden><select id="savedTests"></select><button id="loadTest">讀取紀錄</button></div>
<div class="grid"><section class="pane" id="settings"><h2>測試條件</h2>
<label>複製正式存檔（可選）<select id="source"><option value="">全新測試場景</option></select></label>
<label>天數 <input id="day" type="number" min="1" max="5" value="1"></label><label>時段<select id="slot"><option value="morning">早上</option><option value="afternoon">中午</option><option value="evening">晚上</option></select></label>
<label>玩家房間<select id="playerRoom"></select></label><label>兇手房間<select id="killerRoom"></select></label><label>隨機種子 <input type="number" id="seed" min="0" max="2147483647" value="7"></label>
<div id="relationships"></div><label id="modeLabel">測試功能<select id="mode"><option value="act">Act：自主行動／玩家觸發</option><option value="plan">Plan：制定計畫</option><option value="reflect">Reflect：整理記憶</option><option value="full">完整遊戲回合</option></select></label>
<label id="inputLabel">玩家自然語言輸入（空白為自主行動）<textarea id="text" rows="5" maxlength="1000"></textarea></label>
<label><input id="execute" type="checkbox" checked> 在測試副本實際執行；取消只做提案／預覽</label>
<button id="run">執行測試</button><p id="status"></p></section>
<section class="pane"><h2>測試結果</h2><div id="results">尚未測試</div></section></div></main>
<script>
const $=id=>document.getElementById(id);
const fields=[['affection','好感度',30],['trust','信任度',20],['respect','尊重度',20],['fear','恐懼度',0],['vigilance','警戒度',50],['suspicion','懷疑度',0]];
let tab='killer';
function option(select,value,label){const o=document.createElement('option');o.value=value;o.textContent=label;select.append(o)}
for(const [key,label,value] of fields){const l=document.createElement('label'),range=document.createElement('input'),out=document.createElement('span');l.textContent=label+' ';range.type='range';range.min=0;range.max=100;range.value=value;range.id=key;out.textContent=' '+value;range.oninput=()=>out.textContent=' '+range.value;l.append(range,out);$('relationships').append(l)}
function switchTab(t){tab=t;for(const name of ['killer','gm','hist'])$(name).classList.toggle('active',t===name);$('history').hidden=t!=='hist';$('settings').hidden=t==='hist';$('modeLabel').hidden=t!=='killer';$('relationships').hidden=false;if(t==='hist')refreshHistory()}
for(const t of ['killer','gm','hist'])$(t).onclick=()=>switchTab(t);
async function request(url,opts){const r=await fetch(url,{cache:'no-store',...opts});const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:JSON.stringify(j.detail));return j}
async function refreshHistory(){const j=await request('/developer/api/lab');$('savedTests').replaceChildren();for(const id of j.tests)option($('savedTests'),id,id);return j}
function show(j){const box=$('results');box.replaceChildren();for(const [label,value] of [['測試條件',j.request],['提案與執行結果',j.result],['狀態差異',j.changes],['檢定紀錄',j.checks],['事件／可見性',j.events],['智能體輸出與模型紀錄',j.agents]]){const d=document.createElement('details'),s=document.createElement('summary'),p=document.createElement('pre');s.textContent=label;p.textContent=JSON.stringify(value,null,2);d.open=label==='提案與執行結果'||label==='狀態差異';d.append(s,p);box.append(d)}}
$('loadTest').onclick=async()=>{try{show(await request('/developer/api/lab/'+encodeURIComponent($('savedTests').value)))}catch(e){$('results').textContent=e.message}};
$('run').onclick=async()=>{if($('run').disabled)return;$('run').disabled=true;$('status').textContent='執行中…';try{const data={mode:tab==='gm'?'narrator':$('mode').value,source_run:$('source').value||null,day:Number($('day').value),slot:$('slot').value,player_room:$('playerRoom').value,killer_room:$('killerRoom').value,seed:Number($('seed').value),text:$('text').value,execute:$('execute').checked,relationships:Object.fromEntries(fields.map(([k])=>[k,Number($(k).value)]))};const j=await request('/developer/api/lab',{method:'POST',headers:{'Content-Type':'application/json','X-Developer-Test':'1'},body:JSON.stringify(data)});show(j);$('status').textContent='完成：'+j.test_id}catch(e){$('status').textContent=e.message}finally{$('run').disabled=false}};
(async()=>{try{const j=await refreshHistory(),runs=await request('/developer/api/runs');const labels={cell:'護理房',hall:'走廊',kitchen:'廚房',study:'書房',basement:'地下室',exit:'出口'};for(const room of j.rooms){option($('playerRoom'),room,labels[room]||room);option($('killerRoom'),room,labels[room]||room)}$('playerRoom').value='cell';$('killerRoom').value='hall';for(const id of runs.runs)option($('source'),id,id)}catch(e){$('status').textContent=e.message}})();
$('source').onchange=async()=>{if(!$('source').value)return;try{const j=await request('/developer/api/runs/'+encodeURIComponent($('source').value)),s=j.state;$('day').value=s.day;$('slot').value=s.slot;$('playerRoom').value=s.player_room;$('killerRoom').value=s.killer_room;$('seed').value=s.seed;for(const [key] of fields){$(key).value=s[key];$(key).oninput()}}catch(e){$('status').textContent=e.message}};
</script></html>"""
