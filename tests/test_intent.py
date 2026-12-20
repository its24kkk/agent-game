from __future__ import annotations

import json

from core.bootstrap import build_engine
from core.intent import IntentDraft, IntentStep, digest, execute_intent, intent_view, preview_intent
from core.schema import PlayerAction


def game(tmp_path):
    engine = build_engine(runs_dir=tmp_path)
    return engine, engine.new_game(seed=7)


def test_preview_does_not_change_state_or_call_killer(tmp_path):
    engine, state = game(tmp_path)
    before = digest(state)
    snapshots = list((tmp_path / state.game_id / 'snapshots').glob('*.json'))
    events = (tmp_path / state.game_id / 'events.jsonl').read_text()
    plan = preview_intent(engine, state, '我想走到走廊，然後觀察周圍')
    assert plan.draft.status == 'ready'
    assert [step.action for step in plan.draft.steps] == ['move', 'observe']
    assert digest(state) == before
    assert list((tmp_path / state.game_id / 'snapshots').glob('*.json')) == snapshots
    assert (tmp_path / state.game_id / 'events.jsonl').read_text() == events
    logs = [json.loads(line) for line in (tmp_path / state.game_id / 'llm_calls.jsonl').read_text().splitlines()]
    assert [r['call_type'] for r in logs] == ['killer_plan', 'narrator_intent']


def test_partial_selection_only_executes_selected_step(tmp_path):
    engine, state = game(tmp_path)
    plan = preview_intent(engine, state, '我想走到走廊，然後觀察周圍')
    execution = execute_intent(engine, state, plan, [0])
    assert execution.state.player_room == 'hall'
    assert execution.state.total_actions == 0
    assert execution.state.skill_checks == []
    assert state.player_room == 'cell' and state.total_actions == 0
    assert len(execution.results) == 1


def test_stale_confirmation_rejected(tmp_path):
    engine, state = game(tmp_path)
    plan = preview_intent(engine, state, '我想走到走廊')
    result = engine.submit_action(state, PlayerAction(action='wait'))
    outcome = execute_intent(engine, result.state, plan, [0])
    assert not outcome.results
    assert outcome.state.player_room == 'cell'
    assert '狀態已改變' in outcome.message


def test_invalid_selection_and_cancel_spend_nothing(tmp_path):
    engine, state = game(tmp_path)
    plan = preview_intent(engine, state, '我想走到走廊')
    for selected in ([], [1], [0, 0], [-1]):
        execution = execute_intent(engine, state, plan, selected)
        assert digest(execution.state) == digest(state)
        assert not execution.results


def test_negation_and_result_claim_not_executed(tmp_path):
    engine, state = game(tmp_path)
    for text in ('我不要走到走廊', '我已經找到了所有證據', '我成功逃出'):
        plan = preview_intent(engine, state, text)
        assert plan.draft.status != 'ready'
        assert not plan.draft.steps
        assert execute_intent(engine, state, plan, [0]).state.total_actions == 0


def test_spoken_lie_does_not_become_evidence(tmp_path):
    engine, state = game(tmp_path)
    state.player_room = state.killer_room = 'hall'
    plan = preview_intent(engine, state, '我說謊，告訴他我已經找到了所有證據')
    assert plan.draft.status == 'ready'
    assert plan.draft.steps[0].action == 'talk'
    assert plan.draft.steps[0].text == '我已經找到了所有證據'
    execution = execute_intent(engine, state, plan, [0])
    assert execution.state.total_actions == 1
    assert execution.state.discovered_clues == []
    assert '我已經找到了所有證據' in [item['text'] for item in execution.state.conversation_history]


def test_unresolved_intent_and_wait(tmp_path):
    engine, state = game(tmp_path)
    assert preview_intent(engine, state, '我整理一下衣領').draft.status == 'clarify'
    plan = preview_intent(engine, state, '我先等待一段時間')
    assert plan.draft.steps[0].action == 'wait'
    outcome = execute_intent(engine, state, plan, [0])
    assert (outcome.state.elapsed_minutes, outcome.state.total_actions) == (30, 1)


def test_legacy_unresolved_does_not_consume_major_action(tmp_path):
    engine, state = game(tmp_path)
    result = engine.submit_action(state, PlayerAction(action='freeform', text='我把椅子搬到門邊，想用它墊高自己'))
    assert result.outcome == 'clarify'
    assert result.state.total_actions == result.state.elapsed_minutes == 0
    assert all(not e.visible_to_killer for e in result.state.events if e.event_type == 'open_intent_unresolved')


def test_preview_view_contains_no_truth_or_undiscovered_items(tmp_path):
    engine, state = game(tmp_path)
    view = intent_view(state, engine)
    assert 'truth' not in view and 'private_motives' not in view
    assert view['clues'] == [] and view['items'] == []
    assert view['actor'] is None


def test_malformed_model_source_rejected(tmp_path, monkeypatch):
    engine, state = game(tmp_path)
    monkeypatch.setattr(engine.narrator, 'interpret', lambda *args: IntentDraft(status='ready', steps=[IntentStep(action='move', target='hall', source='捏造的原文', label='移動')]))
    plan = preview_intent(engine, state, '我想等待')
    assert plan.draft.status == 'clarify' and not plan.draft.steps


def test_model_private_intent_not_sent_to_killer(tmp_path, monkeypatch):
    engine, state = game(tmp_path)
    state.player_room = state.killer_room = 'hall'
    secret = '私下調查身份'
    captured = []
    initial = engine.killer.act
    def capture(*args, **kwargs):
        captured.append(str(args[3:]))
        return initial(*args, **kwargs)
    monkeypatch.setattr(engine.killer, 'act', capture)
    monkeypatch.setattr(engine.narrator, 'interpret', lambda *args: IntentDraft(status='ready', private_intent=secret, steps=[IntentStep(action='talk', source='我說你好', label='打招呼', text='你好')]))
    plan = preview_intent(engine, state, f'{secret}；我說你好')
    execution = execute_intent(engine, state, plan, [0])
    assert execution.state.total_actions == 1
    assert captured and all(secret not in item for item in captured)


def test_precondition_revalidated_before_later_steps(tmp_path):
    engine, state = game(tmp_path)
    plan = preview_intent(engine, state, '我想走到地下室，然後等待')
    outcome = execute_intent(engine, state, plan, [0, 1])
    assert len(outcome.results) == 1
    assert outcome.results[0].outcome == 'rejected'
    assert outcome.state.total_actions == 0 and outcome.state.player_room == 'cell'


def test_game_web_preview_and_confirm_show_narrator_and_results(tmp_path, monkeypatch):
    import app
    engine, state = game(tmp_path)
    monkeypatch.setattr(app, 'engine', engine)
    data = state.model_dump(mode='json')
    pending, text, selected, confirm = app.preview_action(data, '我想走到走廊，然後觀察周圍')
    assert '全選預計消耗 **0**' in text and selected['value'] == ['0', '1'] and confirm['interactive']
    result = app.confirm_action(data, pending, ['0'])
    assert result[0]['player_room'] == 'hall' and result[0]['total_actions'] == 0
    assert '旁白' in result[3]
    assert result[1] is None and not result[6]['interactive']
    assert '走廊' in result[3]
