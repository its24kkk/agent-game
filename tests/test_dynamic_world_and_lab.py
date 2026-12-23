from fastapi import FastAPI
from fastapi.testclient import TestClient
from core.bootstrap import build_engine
from core.intent import preview_intent, execute_intent, digest, IntentDraft, IntentStep
from core.schema import PlayerAction, OrdinaryObjectProposal, GameState
from core.world import current
from core.developer import install_developer_routes

def game(tmp_path,room="kitchen",seed=7):
    e=build_engine(runs_dir=tmp_path/"runs")
    s=e.new_game(seed);s.player_room=room;s.killer_room="study"
    return e,s

def play(e,s,text):
    p=preview_intent(e,s,text)
    assert p.draft.status=="ready",(text,p.draft.message)
    return execute_intent(e,s,p,list(range(len(p.draft.steps))))

def test_fork_and_knife_visible_search_no_dice(tmp_path):
    e,s=game(tmp_path,seed=3)
    out=play(e,s,"拿叉子")
    assert "D_kitchen_fork" in out.state.inventory
    assert not out.state.skill_checks
    out=play(e,out.state,"拿菜刀")
    assert "D_kitchen_knife" in out.state.inventory
    assert not out.state.skill_checks

def test_stove_persistent_switch_and_alias(tmp_path):
    e,s=game(tmp_path)
    out=play(e,s,"打開煤氣灶")
    assert out.results[0].outcome=="executed",out.results[0].player_message
    target=next(iter(out.state.dynamic_fixtures))
    assert current(out.state,target).powered
    restored=GameState.model_validate_json(out.state.model_dump_json())
    out=play(e,restored,"關掉煤氣灶")
    assert out.results[0].outcome=="executed",out.results[0].player_message
    assert not current(out.state,target).powered
    assert len(out.state.dynamic_fixtures)==1

def test_phone_destruction_not_dial_and_cannot_reuse(tmp_path):
    e,s=game(tmp_path,"hall")
    for seed in range(1,35):
        s.seed=seed
        out=play(e,s,"砸毀座機")
        if not current(out.state,"landline").enabled: break
    assert current(out.state,"landline").integrity=="destroyed"
    assert not out.state.world_flags.get("phone_connected")
    assert "毀壞" in out.results[-1].player_message
    assert not out.state.world_values.get("ordinary_calls")
    assert e.submit_action(out.state,PlayerAction(action="interact",target="landline",text="撥打披薩店電話")).outcome=="rejected"

def test_unlisted_device_in_other_room_via_model_proposal(tmp_path,monkeypatch):
    e,s=game(tmp_path,"study");s.killer_room="hall"
    monkeypatch.setattr(e.narrator,"interpret",lambda *a:IntentDraft(status="ready",steps=[IntentStep(action="interact",target="電風扇",source="打開電風扇",text="打開電風扇",label="開電風扇")]))
    monkeypatch.setattr(e.narrator,"ordinary_object",lambda *a:OrdinaryObjectProposal(plausible=True,kind="device"))
    out=play(e,s,"打開電風扇")
    assert len(out.state.dynamic_fixtures)==1
    assert current(out.state,next(iter(out.state.dynamic_fixtures))).powered
    assert not out.state.discovered_clues

def test_lab_isolated_authenticated_and_reports(tmp_path,monkeypatch):
    monkeypatch.setenv("DEVELOPER_PASSWORD","lab-test")
    e,s=game(tmp_path)
    baseline=e.store.load_latest(s.game_id)
    before=digest(baseline)
    web=FastAPI();install_developer_routes(web,e.store,engine=e)
    client=TestClient(web);auth=("Developer","lab-test")
    data={"mode":"narrator","source_run":s.game_id,"day":3,"slot":"afternoon","player_room":"kitchen","killer_room":"study","seed":7,"relationships":{"suspicion":90},"text":"拿叉子"}
    assert client.get("/developer/lab").status_code==401
    assert client.get("/developer/lab",auth=auth).status_code==200
    assert client.post("/developer/api/lab",json=data,auth=auth).status_code==403
    r=client.post("/developer/api/lab",json=data,auth=auth,headers={"X-Developer-Test":"1"})
    assert r.status_code==200,r.text
    lab=r.json();assert lab["request"]["day"]==3
    assert lab["result"]["proposal"]["draft"]["status"]=="ready"
    assert lab["changes"]["inventory"]["after"]==["D_kitchen_fork"]
    assert digest(e.store.load_latest(s.game_id))==before
    assert client.get("/developer/api/lab/"+lab["test_id"],auth=auth).status_code==200
    assert client.get("/developer/api/runs/"+lab["test_id"],auth=auth).status_code==404
    assert len(list(e.store.root.iterdir()))==1
    for mode in ("act","plan","reflect"):
        r=client.post("/developer/api/lab",json={**data,"mode":mode,"text":""},auth=auth,headers={"X-Developer-Test":"1"})
        assert r.status_code==200,r.text
        assert "agent_output" in r.json()["result"]
