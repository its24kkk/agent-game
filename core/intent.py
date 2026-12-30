"""GM proposal contract. Preview is read-only; only confirmed steps reach GameEngine."""
from __future__ import annotations
from .ordinary_objects import all_items, ordinary_candidate

import hashlib
import re
from uuid import uuid4
from typing import Literal, TYPE_CHECKING

from pydantic import Field

from .input_guard import inspect_player_input
from .exploration import lookup_target, known_map, accessible_item
from .rules import _find_interactable, _find_item_or_clue, _normalize, _room_from_text, all_clues, available_actions, major_action_cost
from .schema import GameState, GameStatus, PlayerAction, StrictModel, TurnResult

if TYPE_CHECKING:
    from .turn import GameEngine


class IntentStep(StrictModel):
    action: Literal['move', 'search', 'observe', 'talk', 'social', 'confront', 'take', 'unlock', 'interact', 'use_item', 'hide', 'escape', 'wait', 'explore', 'analyze', 'map', 'express', 'presence', 'hangup', 'counter']
    target: str = Field(default='', max_length=200)
    text: str = Field(default='', max_length=1000)  # exact spoken words or externally observable action, never private thoughts
    speech: str = Field(default='', max_length=1000)
    source: str = Field(max_length=1000)
    label: str = Field(max_length=1000)
    approach: str = 'auto'
    volume: Literal["whisper","normal","loud"] = "normal"
    placement: str = ""
    required_room: str = ""

    def player_action(self) -> PlayerAction:
        return PlayerAction(action=self.action, target=self.target or None, text=self.text or (self.label if self.action == "interact" else None), speech=self.speech or None, approach=self.approach, volume=self.volume, placement=self.placement)


class IntentDraft(StrictModel):
    status: Literal['ready', 'clarify', 'rejected']
    message: str = ''
    private_intent: str = ''
    steps: list[IntentStep] = Field(default_factory=list, max_length=8)


class PendingIntent(StrictModel):
    proposal_id: str = Field(default_factory=lambda: str(uuid4()))
    game_id: str
    state_digest: str
    original: str
    draft: IntentDraft


class IntentExecution(StrictModel):
    state: GameState
    results: list[TurnResult] = Field(default_factory=list)
    message: str = ''
    remaining_steps: list[IntentStep] = Field(default_factory=list)
    encountered: bool = False


ROOM_NAMES = {'cell': '護理房', 'hall': '走廊', 'study': '書房', 'kitchen': '廚房', 'basement': '地下室', 'exit': '出口'}
ACTION_NAMES = {'move': '移動', 'search': '搜索', 'observe': '觀察', 'talk': '對話', 'social': '人物互動', 'confront': '出示證據對質', 'take': '拾取', 'unlock': '解鎖', 'interact': '互動', 'use_item': '使用物品', 'hide': '隱藏', 'escape': '離開', 'wait': '等待', 'explore': '勘察', 'analyze': '分析證據', 'map': '整理地圖', 'express': '表情', 'presence': '確認在場', 'hangup': '掛斷電話'}


def digest(state: GameState) -> str:
    return hashlib.sha256(state.model_dump_json().encode()).hexdigest()


def intent_view(state: GameState, engine: GameEngine) -> dict:
    """Only public scene facts and known target IDs; no truth or hidden clues."""
    case = engine.case
    known_rooms = list(dict.fromkeys([state.player_room, *state.visited_rooms, *(r for room in state.visited_rooms for r in case.map.rooms.get(room, [])), *case.map.rooms.get(state.player_room, [])]))
    from .world import local_fixtures
    return {
        "fixtures": local_fixtures(state,case,state.player_room),
        "conversation": {"target":"phone","name":state.phone_session.name,"history":state.phone_session.history[-10:]} if engine._is_dialogue_followup(state,"phone") else ({"target":"killer","name":engine.persona.display_name,"history":state.conversation_history[-8:]} if state.player_room==state.killer_room else None),
        "private_review_focus": list(state.nightly_reviews.values())[-1]["thoughts"] if state.nightly_reviews else "",

        "recent_events": [e.message for e in state.events if e.visible_to_player][-12:],
        'player_profile': {'name': state.player_profile.name, 'height_range_cm': [state.player_profile.height_min, state.player_profile.height_max], 'abilities': state.player_skills} if state.player_profile else None,
        'room': state.player_room, 'room_names': {r: ROOM_NAMES.get(r, r) for r in known_rooms},
        'investigation_targets': [{'id': o.id, 'name': o.name, 'description': o.public_description} for o in case.investigation_targets if o.room in [state.player_room, *state.visited_rooms]],
        'known_map': known_map(state, case),
        'scene': case.scene_descriptions.get(state.player_room, ''),
        'materials': case.environmental_features.get(state.player_room, []),
        'adjacent_doors': {r: state.door_locked.get(r, False) for r in known_rooms if r != state.player_room},
        'actor': engine.persona.display_name if state.killer_room == state.player_room else None,
        'items': [{'id': x.id, 'name': x.name} for x in all_items(state, case) if x.id in state.inventory or (x.id in state.discovered_items and state.item_locations.get(x.id) == state.player_room)],
        'clues': [{'id': x.id, 'description': x.description} for x in all_clues(state, case) if x.id in state.discovered_clues and state.clue_status[x.id].value != 'destroyed'],
        'interactables': [{'id': x.id, 'name': x.name} for x in case.interactables if x.room == state.player_room],
        'suggested_actions': available_actions(state, case),
        'day': state.day, 'slot': state.slot.value, 'remaining_actions': max(0, engine.max_actions_per_slot - state.actions_in_slot),
    }


def _has(text: str, words: tuple[str, ...]) -> bool:
    n = _normalize(text)
    return any(_normalize(w) in n for w in words)


def _speech(text: str) -> str | None:
    quoted = re.search(r'「([^」]+)」|『([^』]+)』|“([^”]+)”|"([^"]+)"', text)
    if quoted: return next(x for x in quoted.groups() if x is not None)
    explicit = re.match(r'(?:我)?(?:說|说|問|问|回答)\s*[：:]\s*(.+)$', text)
    if explicit: return explicit.group(1).strip().strip('「」『』“”"')
    match = re.search(r'(?:大聲喊|大声喊|大喊|呼喊|喊叫|喊|低聲說|低声说|小聲說|小声说)[：:\s]*[「『“"]?(.+?)[」』”"]?$', text)
    if match: return match.group(1).strip()
    match = re.search(r'(?:說|说|問|问|告訴|告诉|回答)(?:他|沈[遠远])?\s*[：:]?\s*[「『“\"](.+?)[」』”\"]', text)
    if match:
        return match.group(1)
    match = re.search(r'(?:告訴他|告诉他|對沈[遠远]說|对沈远说|問沈[遠远]|问沈远|我說(?!謊)|我说(?!谎)|問他|问他)[：:\s]*([^。]+)', text)
    return match.group(1).strip() if match else None


def _negated(text: str) -> bool:
    if re.match(r'^(?:我)?不動聲色|^(?:我)?不动声色',text.strip()): return False
    return bool(re.match(r'^(?:我)?\s*(?:不要|不想|不會|不会|不打算|沒有打算|没有打算|並未|并未|別(?!針)|别(?!针)|不)\s*(?:去|走|拿|搜|打開|打开|逃|碰|接近|進入|进入|移動|移动|查看|觀察|观察|說|说|做|動|动)', text.strip()))


def _claims_result(text: str) -> bool:
    return bool(re.search(r'(?:我|玩家|他|沈[遠远])(?:已經|已经|成功|直接|立刻|瞬間|瞬间|無條件|无条件|必定)(?:找到|獲得|获得|取得|拿到|解鎖|解锁|打開|打开|逃出|離開|离开|認罪|认罪|承認|承认)|(?:所有|全部)證據都|(?:所有|全部)证据都', text))


def volume_for(source):
    return "loud" if _has(source, ("大喊","大聲喊","大声喊","呼喊","喊叫")) else "whisper" if _has(source, ("低聲","低声","小聲","小声","耳語","耳语")) else "normal"

def placement_for(source):
    for words, place in [(("口袋","衣袋"),"pocket"),(("背包","包裡","包里"),"bag"),(("手上","手裡","手里"),"hand"),(("自己身上","身上","貼身","贴身"),"concealed"),(("床板","床底","縫隙","缝隙"),"room:床板附近"),(("桌上","桌下"),"room:桌旁"),(("房間","房间"),"room:房間內")]:
        if _has(source, words): return place
    return ""

ACTOR_TARGETS = {"killer","沈遠","沈远","他","對方","对方","兇手","凶手"}
CONFLICT_WORDS = ("攻擊","攻击","襲擊","袭击","打他","揍","踢他","推倒","制伏","掙脫","挣脱","反抗","扭打")
CONTACT_WORDS = ("貼近","贴近","貼到","贴到","貼過去","贴过去","靠近","靠過去","靠过去","抓住","拉住","拽","握手","牽手","牵手","擁抱","拥抱","抱住","撒嬌","撒娇","碰觸","触碰","摸","推開","推开","掙脫","挣脱","拍肩","拉手","放開","鬆開","退開","拉開距離","勾","捏","挽","輕觸","轻触")
def actor_contact(text):
    if _has(text,("自己身上","自己的肩膀","自己的手臂","自己的手指")) and not _has(text,("沈遠","沈远","他的","對方","对方")): return False
    return _has(text, CONTACT_WORDS + CONFLICT_WORDS) and _has(text, tuple(ACTOR_TARGETS - {"killer"}) + ("手臂","肩膀","肌肉"))

def fallback_draft(state: GameState, engine: GameEngine, text: str) -> IntentDraft:
    """Conservative offline parser: do not execute uncertain or negated text.

    Explicit sequence connectors only; commas can belong to one physical action.
    Exact speech is extracted, so private intent isn't sent to the actor.
    """
    case = engine.case
    steps: list[IntentStep] = []
    room = state.player_room
    # Keep quoted speech intact, split only text outside quote delimiters.
    parts = [text]
    if not re.search(r'[「『“\"]', text):
        parts = re.split(r'\s*[，,；;。]?\s*(?:然後|然后|接著|接着|再來|再来|之後|之后|並且|并且)\s*|[，,；;]\s*(?=(?:在房子|在屋|在住宅|走動|走动|探索|四處|四处|說[：:]|说[：:]|問[：:]|问[：:]|畫|画|繪|绘|觀察|观察|查看|搜索|檢查|检查|前往|走到))', text)
    if len(parts) > 8:
        return IntentDraft(status='clarify', message='一次最多確認八個步驟，請縮短行動描述。')
    for raw in parts:
        part = raw.strip(' ，,；;。')
        if not part:
            continue
        if re.fullmatch(r'(?:我)?(?:把)?(?:掛斷|挂断|掛掉|挂掉|掛上|挂上|掛|挂)(?:了)?(?:電話|电话|座機|座机)?(?:了)?',part):
            steps.append(IntentStep(action='hangup',target='phone',source=part,label='掛斷電話'));continue
        speech = _speech(part)
        quoted = re.search(r'「([^」]+)」|『([^』]+)』|“([^”]+)”|"([^"]+)"',part)
        if speech is None and quoted:
            speech=next(x for x in quoted.groups() if x is not None)
        if speech:
            surrounding = re.sub(r'「[^」]*」|『[^』]*』|“[^”]*”|"[^"]*"', '', part).strip(' ，,。；;')
            if actor_contact(surrounding):
                steps.append(IntentStep(action='social', target='killer', text=surrounding, speech=speech, source=part, label='人物互動與對話', approach='persuasion' if _has(surrounding, ('撒嬌','撒娇','說服')) else 'auto')); continue
            # Offline parser cannot safely separate an earlier physical action from a later quoted sentence.
            if re.search(r'(?:走到|前往|搜索|搜查|拿起|打開|打开).+(?:對沈|对沈|告訴他|告诉他|問他|问他)', part):
                return IntentDraft(status='clarify', message='請將動作與要說的話分開，或分次送出。')
            steps.append(IntentStep(action='talk', target='ambient' if _has(part, ('自言自語','自言自语','對空氣說','对空气说')) else '', source=part, label='對話', text=speech, volume=volume_for(part), approach='deception' if _has(part, ('說謊','撒謊','欺騙','騙他','假裝','偽裝','我不是警察','我不是偵探')) else 'persuasion' if _has(part, ('說服','談判','安撫')) else 'composure' if _has(part, ('鎮定','冷靜','穩住')) else 'auto')); continue
        active_phone=engine._is_dialogue_followup(state,"phone")
        active_killer=engine._is_dialogue_followup(state,"killer")
        explicit_action=bool(re.match(r'^(?:我)?(?:先|再|嘗試|尝试|悄悄|偷偷|仔細|仔细|想要|不動聲色地|不动声色地)?(?:走|去|回到|前往|移動|移动|拿|取|搜索|搜查|查看|觀察|观察|檢查|检查|翻找|打開|打开|關上|关上|靠近|貼近|贴近|拉住|推|打電話|打电话|撥打|拨打|掛斷|挂断|分析|整理|等待|休息|逃|把|將|将|用|藏|放|摸|抱|微笑|點頭|点头|搖頭|摇头|皺眉|皱眉)',part))
        private= _has(part, ('內心','心裡','心里','心想','暗想','暗自想','默想','私下盤算','私下盘算'))
        # Contextual speech: keep unmarked conversational answers as speech.
        # Offline ambiguous physical attempts still pass through the existing action parser.
        if (active_phone or active_killer) and not explicit_action and not private and not _negated(part) and not actor_contact(part) and not _claims_result(part):
            steps.append(IntentStep(action='talk',target='phone' if active_phone else 'killer',text=part,source=part,label='通話' if active_phone else '對話'));continue
        if _negated(part):
            return IntentDraft(status='clarify', message='這段話包含否定，請確認你實際想做的動作。')
        if _claims_result(part):
            return IntentDraft(status='rejected', message='不能直接宣稱尚未判定的結果。請描述你要如何嘗試，或明確標記這是你說出口的話。')
        if _has(part, ('內心','心裡','心里','暗想','私下盤算','私下盘算','假裝','假装','實際上','实际上')):
            return IntentDraft(status='clarify', message='請分開描述實際可見的動作、台詞與私人想法。離線模式不會猜測或透露你的內心意圖。')
        if _has(part, ('沈遠','沈远','兇手','凶手','他')) and _has(part, ('在不在','是否在','有沒有在','有没有在','在哪','是否在場','是否在场')):
            steps.append(IntentStep(action='presence',target='killer',source=part,label='確認沈遠是否在目前場景')); continue
        if re.fullmatch(r'(?:我)?(?:嘗試|尝试)?(?:微笑|笑了笑|皺眉|皱眉|撇嘴|挑眉|眨眼|瞪眼|嘆氣|叹气|抿嘴|咬唇|點頭|点头|搖頭|摇头)(?:一下)?',part):
            steps.append(IntentStep(action='express',text=part,source=part,label=part)); continue
        # Unmarked utterances in a live conversation, not guesses about private intentions.
        if state.player_room == state.killer_room and re.match(r'^(?:你|您|今天(?:好|真|很)|我(?:想吃|好餓|好饿|很餓|很饿|好累|很累|不知道|不是|沒有|没有|需要)|能不能|可不可以|謝謝|谢谢|對不起|对不起|拜託|拜托|別|别)', part) and not _has(part, ('走到','拿起','觀察','观察','搜索','打開','打开','靠近','貼近','贴近','嘗試','尝试')):
            steps.append(IntentStep(action='talk',text=part,source=part,label='對話')); continue
        if actor_contact(part):
            steps.append(IntentStep(action='social',target='killer',text=part,source=part,label=f'人物互動：{part}',approach='conflict' if _has(part, CONFLICT_WORDS) else 'auto')); continue
        # Do not mistake moving an object toward a location for moving the player.
        if re.search(r'(?:把|將|将).+?(?:移動|移动|搬|挪|推|拉|放)(?:到|至|去)',part) and not re.search(r'(?:把|將|将)(?:自己|身體|身体)',part):
            from .world import fixture_for
            obj=fixture_for(case,room,part,state)
            if obj:
                steps.append(IntentStep(action='interact',target=obj['id'],text=part,source=part,label=f'操作{obj["name"]}：{part}'));continue
            item=_find_item_or_clue(part,state,case)
            if item and placement_for(part):
                steps.append(IntentStep(action='hide',target=item,placement=placement_for(part),source=part,label=part));continue
            return IntentDraft(status='clarify',message='請確認要移動的物件及放置位置；不會將其改成玩家移動。')
        target_room = _room_from_text(part, case)
        if target_room is None and (_has(part, ('護理房','护理房')) or re.match(r'(?:我)?(?:回到|返回|回去|回)房[間间]', part)):
            target_room = 'cell'
        if _has(part, ('對質','对质','質問','质问','拆穿')) or (
            state.player_room == state.killer_room
            and _has(part, ('亮出','拿出','出示','攤開','摊开'))
            and _find_item_or_clue(part, state, case) in state.discovered_clues
        ):
            clue_ref = _find_item_or_clue(part, state, case)
            target_clue = clue_ref if clue_ref in state.discovered_clues else ''
            steps.append(IntentStep(action='confront', target=target_clue, text=part, source=part, label=f'當面對質：{part}')); continue
        if _has(part, ('分析','推理','比對','比对','整理','梳理')) and _has(part, ('證據','证据','線索','线索','案件')):
            steps.append(IntentStep(action='analyze', source=part, label='分析已知案件線索')); continue
        if _has(part, ('構造圖','构造图','結構圖','结构图','地圖','地图','平面圖','平面图','草圖','草图')) and _has(part, ('畫','画','繪','绘','整理','記錄','记录','查看')):
            steps.append(IntentStep(action='map', source=part, label='整理已知住宅地圖')); continue
        if _has(part, ('走出','離開房間','离开房间')) and (target_room is None or target_room == room):
            exits = [r for r in case.map.rooms.get(room, []) if not state.door_locked.get(r, False)]
            if len(exits) == 1:
                room = exits[0]
                steps.append(IntentStep(action='move', target=room, source=part, label=f'移動至{ROOM_NAMES.get(room,room)}', approach='stealth' if _has(part, ('偷偷','悄悄','潛行','不被發現')) else 'auto')); continue
            message = '這裡有多個出口或沒有可通行出口，請指定要嘗試的門。'
            return IntentDraft(status='ready', message=message, steps=steps) if steps else IntentDraft(status='clarify', message=message)
        if _has(part, ('走動','走动','四處走','四处走','四處探走','四处探走','探索','勘察','逛一','巡視','巡视')) and not _has(part, ('檢查','检查','搜查','搜索')):
            steps.append(IntentStep(action='explore', source=part, label='勘察目前區域與相鄰通道')); continue
        if target_room and _has(part, ('走到','前往','移動到','移动到','進入','进入','走進','走进','去','回到','返回','回房')):
            steps.append(IntentStep(action='move', target=target_room, source=part, label=f'移動至{ROOM_NAMES.get(target_room,target_room)}', approach='stealth' if _has(part, ('偷偷','悄悄','潛行','不被發現')) else 'auto')); room=target_room
            # A single sentence may contain both a destination and a concrete task there.
            suffix=re.search(r'(?:找|拿|取|搜索|搜查|查看|觀察|观察|檢查|检查).+$',part)
            if suffix:
                nested=state.model_copy(update={'player_room':room})
                task=fallback_draft(nested,engine,suffix.group())
                if task.status=='ready': steps.extend(task.steps)
                else: return IntentDraft(status='ready',message='已辨認移動；其後的操作仍需確認。',steps=steps)
            continue
        obj = _find_interactable(part, case, room)
        if not obj and _has(part, ('打電話','打电话','撥打','拨打','致電','致电','打給','打给')):
            obj = next((x for x in case.interactables if x.room==room and x.id=='landline'),None)
        item = _find_item_or_clue(part, state, case)
        fixture = lookup_target(case, room, part)
        if fixture and item and not accessible_item(state,case,item) and _has(part, ('觀察','观察','查看','看看','檢查','检查','打量','研究','搜','翻找')):
            item = None
        candidate = ordinary_candidate(room, part)
        if not item and candidate and _has(part, ('找','搜','拿','取','觀察','观察','查看','檢查','检查')):
            if candidate.id not in state.dynamic_items or candidate.id not in state.discovered_items and candidate.id not in state.inventory:
                steps.append(IntentStep(action='search',target=candidate.id,source=part,label=f'尋找{candidate.name}'))
            if _has(part, ('拿','取','帶走','带走')) and candidate.id not in state.inventory:
                steps.append(IntentStep(action='take',target=candidate.id,source=part,label=f'拾取{candidate.name}'))
            if steps: continue
        if item and _has(part, ('藏','放','塞','收起')) and placement_for(part):
            place = placement_for(part)
            carried = item in state.inventory or any(x.action == "take" and x.target == item for x in steps)
            act = 'hide' if carried or place.startswith('room:') else 'take'
            steps.append(IntentStep(action=act, target=item, source=part, label=f'收放物品：{part}', placement=place)); continue
        if item and _has(part, ('觀察','观察','查看','看看','檢查','检查','打量','研究')):
            steps.append(IntentStep(action='observe', target=item, source=part, label=f'查看物品：{part}')); continue
        if _has(part, ('聆聽','聆听','聽聲音','听声音','聽動靜','听动静','聽聽','听听')):
            steps.append(IntentStep(action='observe', target='sound', source=part, label='聆聽環境')); continue
        if item and _has(part, ('拿起','拿走','取走','取出','收起','撿起','捡起','帶走','带走','拿了','拿','取')):
            steps.append(IntentStep(action='take', target=item, source=part, label=f'拾取：{part}', approach='stealth' if _has(part, ('偷偷','悄悄','不動聲色','不动声色','不被發現','不被发现')) else 'auto')); continue
        if target_room and _has(part, ('鑰匙','钥匙')) and _has(part, ('打開','打开','開鎖','开锁')):
            steps.append(IntentStep(action='unlock', target=target_room, source=part, label=f'解鎖{ROOM_NAMES.get(target_room,target_room)}')); continue
        if _has(part, ('等待','等一','等候','按兵不動','按兵不动','休息')):
            steps.append(IntentStep(action='wait', source=part, label='等待')); continue
        if _has(part, ('觀察','观察','打量','留意','查看','看看','感知','察覺','察觉')) and _has(part, ('沈遠','沈远','兇手','凶手','他的情緒','他的情绪','他的神情','他的表情','他的注意力')):
            steps.append(IntentStep(action='observe', target='killer', source=part, label='觀察沈遠的神情與注意力')); continue
        from .world import fixture_for, VERBS, explicit_world_operation
        world_target = fixture_for(case,room,part,state)
        if not world_target and steps and any(w in part for w in VERBS["restore"]):
            previous=steps[-1]
            world_target=fixture_for(case,room,previous.target,state)
            if not world_target and previous.action=="hide":
                world_target=fixture_for(case,room,previous.placement,state)
        if not world_target and any(w in part for w in VERBS["restore"]):
            public=[v for v in state.fixture_observations.values() if v.get("room")==room and v.get("condition")=="有翻動或移動痕跡"]
            if len(public)==1: world_target=fixture_for(case,room,public[0]["name"],state)
            if len(public)>1:
                from .world import related
                ids=[fixture_for(case,room,v["name"],state) for v in public]
                ids=[v for v in ids if v]
                if ids and all(v["id"] in related(case,ids[0]["id"]) for v in ids): world_target=ids[0]
        if obj and obj.id=="landline" and explicit_world_operation(part,{"kind":"device"}):
            steps.append(IntentStep(action="interact",target="landline",text=part,source=part,label=part));continue
        if not world_target:
            from .ordinary_objects import FIXTURE_DEFAULTS, default_fixture
            names=sorted(FIXTURE_DEFAULTS.get(room,{}),key=len,reverse=True)
            fixture_name=next((n for n in names if n in part),None)
            if fixture_name and any(w in part for op,words in VERBS.items() if op!="inspect" for w in words):
                steps.append(IntentStep(action="interact",target="ordinary:"+fixture_name,text=part,source=part,label=part));continue
        if obj and obj.id == 'landline' and _has(part, ('撥','拨','打電話','打电话','接通','致電','致电','打給','打给')):
            steps.append(IntentStep(action='interact',target=obj.id,text=part,source=part,label='使用座機'));continue
        if world_target and any(w in part for op,words in VERBS.items() if op!="inspect" for w in words):
            steps.append(IntentStep(action="interact",target=world_target["id"],text=part,source=part,label=f"操作{world_target['name']}：{part}"));continue
        fixture = lookup_target(case, room, part)
        if fixture and _has(part, ('觀察','观察','查看','看看','看一','留意','打量','檢查','检查','搜','翻找','仔細看','仔细看')) and not _has(part, ('撬','拆','打開','打开','推開','推开','拉開','拉开','接通','撥打','拨打','利用')):
            act = 'search' if _has(part, ('檢查','检查','搜','翻找')) else 'observe'
            steps.append(IntentStep(action=act, target=fixture.id, source=part, label=f'{ACTION_NAMES[act]}：{fixture.name}')); continue
        if _has(part, ('搜索','搜查','找線索','找线索','翻找','床底','檢查床板','检查床板','查看床板','翻開床板','翻开床板','仔細檢查','仔细检查')):
            steps.append(IntentStep(action='search', target=target_room or '', source=part, label=f'搜索：{part}')); continue
        if _has(part, ('觀察','观察','留意','聽','听','看看周圍','看看周围','看看房間','看看房间','打量')):
            steps.append(IntentStep(action='observe', source=part, label=f'觀察：{part}')); continue
        if obj and _has(part, ('檢查','检查','查看','看看','仔細看','仔细看')) and not _has(part, ('撬','拆','打開','打开','推開','推开','拉開','拉开','接通','撥打','拨打','利用')):
            steps.append(IntentStep(action='observe',target=obj.id, source=part, label=f'觀察：{obj.name}')); continue
        if obj and _has(part, ('撬','打開','打开','拆','檢查','检查','研究','利用','撥打','拨打','打電話','打电话','接通','推開','推开','拉開','拉开','嘗試','尝试','查看')):
            steps.append(IntentStep(action='interact', target=obj.id, text=part, source=part, label=f'互動：{obj.name}')); continue
        if _has(part, ('帶我離開','带我离开','讓我走','让我走','你能','請你','请你')) or part.endswith(('？','?')):
            steps.append(IntentStep(action='talk', text=part, source=part, label='對話')); continue
        if _has(part, ('逃出去','逃離這裡','逃离这里','離開住宅','离开住宅','逃跑','我想出去')):
            steps.append(IntentStep(action='escape', source=part, label='嘗試離開')); continue
        # The interaction validator can evaluate existing scene material combinations, not arbitrary results.
        if _has(part, ('撕下','綁','绑','組合','组合','製作','制作','撬','拆','用','利用')):
            steps.append(IntentStep(action='interact', text=part, source=part, label=f'嘗試環境互動：{part}')); continue
        if state.player_room==state.killer_room and not explicit_action and not private and re.match(r'^(?:我(?:是|想|覺得|觉得|認為|认为|要|可以|能|也|確實|确实|還|还)|你|嗯|好|沒|没|對|对|不是|為什麼|为什么|怎麼|怎么|難道|难道|早安|晚安|你好|那|真的)',part):
            steps.append(IntentStep(action='talk',target='killer',text=part,source=part,label='對話'));continue
        message = f'尚未理解「{part}」；此段及其後續不會執行。請另行描述。' 
        return IntentDraft(status='ready', message=message, steps=steps) if steps else IntentDraft(status='clarify', message=message)
    return IntentDraft(status='ready', message='請確認要執行的步驟。', steps=steps) if steps else IntentDraft(status='clarify', message='請描述一個具體行動。')


def preview_intent(engine: GameEngine, state: GameState, text: str) -> PendingIntent:
    raw = text.strip()
    revision = digest(state)
    if state.status != GameStatus.ONGOING or state.escape_pending:
        result = IntentDraft(status='rejected', message='目前不是可執行場景行動的狀態。')
    elif not raw or len(raw) > 1000:
        result = IntentDraft(status='clarify', message='請輸入 1–1000 字的行動描述。')
    elif inspect_player_input(PlayerAction(action='freeform', text=raw)):
        result = IntentDraft(status='rejected', message='請使用遊戲內的行動描述，不要嘗試變更系統規則。')
    elif any(k in raw for k in engine.crisis_keywords):
        result = IntentDraft(status='rejected', message='這段描述需要暫停處理。如果反映現實中的危險，請立即尋求身邊可信任的人或緊急支援。')
    elif re.fullmatch(r'(?:我)?(?:現在|现在)?(?:嘗試|尝试)?(?:反殺|反杀|反擊|反击)(?:沈遠|沈远|對方|对方)?[。！!]?',raw):
        result=IntentDraft(status='ready',message='反擊屬於可能死亡的最終檢定，請確認。',steps=[IntentStep(action='counter',text=raw,source=raw,label='嘗試反擊（失敗將死亡）')])
    elif _claims_result(raw) and not _speech(raw) and not engine._is_dialogue_followup(state):
        result = IntentDraft(status="rejected", message="不能直接宣稱未判定的結果，請描述嘗試方法或明確標記說出口的台詞。")
    else:
        result = engine.narrator.interpret(state, intent_view(state, engine), raw, lambda: fallback_draft(state, engine, raw))
        # Preserve explicit authored object references even if the model generalized
        # a known single-step investigation. Use the offline parse for fully grounded
        # exploration sequences when the model could not interpret them.
        grounded = fallback_draft(state, engine, raw)
        if grounded.status == 'ready' and grounded.message == '請確認要執行的步驟。' and any(x.action in {'presence','express','take','move','hangup'} for x in grounded.steps):
            result=grounded
        if grounded.status == 'ready' and any(x.action=='social' for x in grounded.steps) and (result.status!='ready' or (len(grounded.steps)==1 and not grounded.steps[0].speech)): result=grounded
        if grounded.status=="ready" and len(grounded.steps)==1 and grounded.steps[0].action=="interact":
            from .world import explicit_world_operation
            if explicit_world_operation(raw) or grounded.steps[0].target.startswith("ordinary:"):
                result=grounded
        if grounded.status == 'ready' and len(grounded.steps)==1 and grounded.steps[0].action=='talk' and (result.status=='clarify' or (_speech(raw) and len(result.steps)==1 and result.steps[0].action=='talk' and not result.private_intent)): result=grounded
        if result.status == 'ready':
            for x in result.steps:
                if x.source not in raw and x.source.strip() in raw:
                    x.source=x.source.strip()
                elif x.source not in raw and len(result.steps)==1 and x.source.strip() and x.source.strip() in re.sub(r'^(?:我)?(?:嘗試|尝试)\s*','',raw):
                    x.source=raw
        if grounded.status == 'ready' and grounded.message == '請確認要執行的步驟。' and any(x.placement or x.volume != 'normal' or x.target == 'sound' or (x.action == 'observe' and _find_item_or_clue(x.source,state,engine.case)) for x in grounded.steps):
            result = grounded
        if grounded.status == 'ready' and (result.status == 'clarify' or (
                all(step.action in {'move','explore','map','observe','search','analyze'} for step in grounded.steps)
                and any(step.action in {'explore','map'} or step.target == 'killer' or lookup_target(engine.case, state.player_room, step.target) for step in grounded.steps)
                and grounded.message == '請確認要執行的步驟。' and result.status == 'ready')):
            result = grounded
        # Never allow a ready proposal without source anchoring or with unapproved system actions.
        if result.status=='ready' and grounded.status=='clarify' and grounded.message.startswith('請確認要移動的物件'): result=grounded
        if result.status == 'ready' and (not result.steps or any(not x.source.strip() or x.source not in raw or not x.label.strip() or (x.action == 'talk' and not x.text.strip()) or inspect_player_input(x.player_action()) for x in result.steps)):
            result = IntentDraft(status='clarify', message='旁白的拆解無法與原始描述對應，請重新描述。')
        if result.status == 'ready' and result.private_intent.strip() and any(result.private_intent.strip() in x.text for x in result.steps):
            result = IntentDraft(status="clarify", message="旁白未能分離私人意圖與公開行為，請重新確認描述。")
        if result.status == 'ready' and any(x.action != 'talk' and (_negated(x.text if x.action=='social' else x.source) or _claims_result(x.text if x.action=='social' else x.source)) for x in result.steps):
            result = IntentDraft(status='clarify', message='描述可能包含否定或直接宣稱結果，請確認真正要嘗試的動作。')
        if result.status == 'ready':
            for step in result.steps:
                if step.action == 'interact' and (step.target in ACTOR_TARGETS or actor_contact(step.source)):
                    step.action = 'social'; step.target = 'killer'
                if step.action == 'social' and _has(step.text or step.source, CONFLICT_WORDS): step.approach='conflict'
                if step.action == 'talk':
                    literal = _speech(step.source)
                    if literal: step.text = literal
                    elif step.text not in step.source:
                        return PendingIntent(game_id=state.game_id,state_digest=revision,original=raw,draft=IntentDraft(status="clarify",message="旁白未能保留你的原話，請重新確認台詞。"))
                    if result.private_intent and result.private_intent in step.text:
                        return PendingIntent(game_id=state.game_id,state_digest=revision,original=raw,draft=IntentDraft(status="clarify",message="旁白未能分開私人想法和公開台詞。"))
                    step.volume = volume_for(step.source)
                    if _has(step.source, ('自言自語','自言自语','對空氣說','对空气说')): step.target = "ambient"
                    elif step.volume!="normal" and engine._is_dialogue_followup(state,"phone") and _has(step.source,("朝走廊","朝門外","對著房間","對着房间")): step.target="killer"
                    elif engine._is_dialogue_followup(state,"phone"):
                        if re.match(r'^(?:我)?(?:對沈[遠远]|向沈[遠远]|問沈[遠远]|叫沈[遠远])',step.source): step.target="killer"
                        else: step.target="phone"; step.label=f"與{state.phone_session.name}通話"
                    else:
                        step.target=step.target if step.target in {"ambient","phone","killer"} else ""
                if step.action in {'hide','take'}: step.placement = placement_for(step.source) or step.placement
                if step.action == 'talk' and _has(step.source, ('說謊','撒謊','欺騙','騙他','假裝','偽裝','我不是警察','我不是偵探')):
                    step.approach = 'deception'
                if step.action=="interact" and step.target and not step.target.startswith("ordinary:"):
                    from .world import fixture_for
                    if step.target in step.source and not fixture_for(engine.case,state.player_room,step.target,state) and not _find_interactable(step.target,engine.case,state.player_room) and not accessible_item(state,engine.case,step.target):
                        step.target="ordinary:"+step.target
                if step.target.startswith("ordinary:"):
                    name=step.target.removeprefix("ordinary:").strip()
                    if not name or name not in step.source or step.action not in {"search","take","observe","hide","interact"} or (step.action=="take" and not _has(step.source,("拿","取","拾","撿","捡","帶走","带走","收起"))):
                        return PendingIntent(game_id=state.game_id,state_digest=revision,original=raw,draft=IntentDraft(status="clarify",message="普通物件提案沒有對應原始描述。"))
                if step.action == 'observe' and not step.target.startswith("ordinary:") and not accessible_item(state,engine.case,step.target):
                    fixture = lookup_target(engine.case,state.player_room,step.source)
                    if fixture: step.target=fixture.id
                if step.action=='take':
                    explicit=_find_item_or_clue(step.source,state,engine.case)
                    if explicit: step.target=explicit
                if step.action == 'observe' and _has(step.source, ('沈遠','沈远','兇手','凶手','他的神情','他的情緒','他的表情','他的注意力')):
                    step.target = 'killer'
        if result.status == 'ready':
            # Merge only adjacent speech + contact from the same utterance, preserving verbatim source.
            merged = []
            for step in result.steps:
                if merged and 'phone' not in {merged[-1].target,step.target} and {merged[-1].action, step.action} == {'talk','social'} and not any(x in step.source for x in ('然後','然后','之後','之后','再來')):
                    previous = merged[-1]
                    first = raw.find(previous.source)
                    second = raw.find(step.source, first + len(previous.source))
                    if first >= 0 and second >= 0 and not raw[first+len(previous.source):second].strip(' ，,。；;'):
                        contact = previous if previous.action == 'social' else step
                        dialogue = previous if previous.action == 'talk' else step
                        if not contact.speech:
                            merged[-1] = contact.model_copy(update={'speech':dialogue.text,'source':raw[first:second+len(step.source)],'label':previous.label+'；'+step.label,'approach':dialogue.approach if dialogue.approach!='auto' else contact.approach})
                            continue
                merged.append(step)
            # A model must not turn an explicit pickup into only a search.
            expanded=[]
            for i,step in enumerate(merged):
                expanded.append(step)
                if step.action=="search" and step.target.startswith("ordinary:") and _has(step.source,("拿","取","拾","撿","捡","帶走","带走","收起")) and not any(x.action=="take" and x.target==step.target for x in merged[i+1:]) and len(merged)<8:
                    expanded.append(step.model_copy(update={"action":"take","label":"拾取"+step.target.split(":",1)[1],"placement":placement_for(step.source)}))
            merged=expanded[:8]
            # Later operations in a movement sequence depend on actually reaching that room.
            planned_room = ""
            for step in merged:
                if step.action=="move": planned_room=step.target
                else: step.required_room=planned_room
            result.steps = merged
            if any(step.speech and (step.speech.strip('「」“”"') not in raw or inspect_player_input(step.player_action().model_copy(update={"text":step.speech})) or (result.private_intent and result.private_intent in step.speech)) for step in result.steps):
                result=IntentDraft(status="clarify",message="人物台詞未能與原始描述對應，請重新確認。")
        if result.status != 'ready':
            result = result.model_copy(update={'steps': []})
    return PendingIntent(game_id=state.game_id, state_digest=revision, original=raw, draft=result)


def estimated_costs(engine: GameEngine, state: GameState, steps: list[IntentStep]) -> list[int]:
    active = engine._is_dialogue_followup(state)
    target = state.conversation_session_target if active else ""
    turns = state.conversation_turns_in_session if active else 0
    costs = []
    for step in steps:
        if step.action in {'map','observe','explore','analyze','express','presence'}:
            costs.append(0); continue
        if step.action in {'talk','social'} and step.approach!='conflict':
            endpoint="phone" if step.target=="phone" else "killer"
            same = active and target==endpoint
            cost=0 if same else 1
            turns=turns+1 if same else 1
            active=turns<engine.max_talk_turns_per_session
            target=endpoint
        else:
            cost, active, turns=major_action_cost(step.player_action(),state,engine.case),False,0
            target=""
        costs.append(cost)
    return costs


def execute_intent(engine: GameEngine, state: GameState, pending: PendingIntent, selected: list[int]) -> IntentExecution:
    if pending.game_id != state.game_id or pending.state_digest != digest(state):
        return IntentExecution(state=state, message='遊戲狀態已改變，請重新提交描述。')
    if pending.draft.status != 'ready' or not selected:
        return IntentExecution(state=state, message='沒有確認可執行的行動。')
    if len(set(selected)) != len(selected) or any(i < 0 or i >= len(pending.draft.steps) for i in selected):
        return IntentExecution(state=state, message='選擇無效，請重新確認。')
    current = state.model_copy(deep=True)
    results: list[TurnResult] = []
    ordered = sorted(selected)
    for pos, i in enumerate(ordered):
        tail = [pending.draft.steps[j] for j in ordered[pos+1:]]
        if current.status != GameStatus.ONGOING or current.escape_pending:
            return IntentExecution(state=current, results=results, message='目前場景已結束，其餘步驟未執行。', remaining_steps=[pending.draft.steps[i], *tail])
        step = pending.draft.steps[i]
        if step.required_room and current.player_room != step.required_room:
            return IntentExecution(state=current,results=results,message='前置移動尚未完成，請先抵達指定房間。',remaining_steps=[step,*tail])
        before = (current.day, current.slot)
        was_night = current.night_pending
        result = engine.submit_action(current, step.player_action())
        current = result.state
        results.append(result.model_copy(deep=True))
        if result.encountered:
            return IntentExecution(state=current, results=results, message='遭遇沈遠：當前行動已停止，未執行步驟需要重新勾選。', remaining_steps=([step] if result.outcome != 'executed' or result.movement_incomplete else []) + tail, encountered=True)
        if result.movement_incomplete:
            return IntentExecution(state=current, results=results, message='移動尚未完成，請確認是否繼續。', remaining_steps=[step, *tail])
        if result.outcome != 'executed':
            return IntentExecution(state=current, results=results, message='此步驟未正常執行，其餘步驟已停止。', remaining_steps=[step, *tail])
        if step.action not in {'observe','explore','talk'} and any(check.get('outcome') in {'failure','critical_failure'} for check in result.resolution_details):
            return IntentExecution(state=current, results=results, message='行動檢定失敗，請依新局勢重新確認後續行動。', remaining_steps=tail)
        if current.night_pending and not was_night and tail:
            return IntentExecution(state=current, results=results, message='夜間階段開始，請重新確認剩餘行動。', remaining_steps=tail)
        if (current.day, current.slot) != before and any(pending.draft.steps[j].action not in {'map','observe','explore','analyze','express','presence'} for j in selected if j > i):
            return IntentExecution(state=current, results=results, message='時段已切換，請依新局勢重新確認剩餘步驟。', remaining_steps=tail)
    return IntentExecution(state=current, results=results, message='已結算選定步驟。')
