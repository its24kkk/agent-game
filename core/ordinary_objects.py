"""Bounded ordinary world objects, separate from authored evidence and escape gates.

The pool describes plausible furnishings/supplies of the demo house. Objects are
materialized only on a confirmed search, with stable IDs and normal inventory.
"""
from .schema import Item

# No key, police evidence, special escape mechanism or automatic defense effects.
POOL = {
    "kitchen": [
        ("knife", "菜刀", ("菜刀", "廚房刀", "厨房刀", "刀具", "找刀", "拿刀", "一把刀"), "一把普通廚房用刀"),
        ("bread", "麵包", ("麵包", "面包", "吐司", "土司"), "普通的麵包"),
        ("cup", "杯子", ("杯子", "水杯", "茶杯"), "普通的杯子"),
        ("plate", "盤子", ("盤子", "盘子", "餐盤"), "普通餐盤"),
        ("fork", "叉子", ("叉子","餐叉"), "普通餐叉"),
        ("spoon", "湯匙", ("湯匙","汤匙","勺子"), "普通湯匙"),
    ],
    "study": [
        ("book", "書", ("一本書", "一本书", "找書", "找书", "拿書", "拿书", "書籍", "书籍"), "一本普通的書，並非案件檔案"),
        ("pen", "筆", ("一支筆", "一支笔", "原子筆", "鋼筆", "鉛筆"), "普通書寫用筆"),
        ("paper", "紙張", ("紙張", "纸张", "一張紙", "一张纸", "白紙", "白纸"), "普通紙張"),
    ],
    "cell": [("cup", "杯子", ("杯子", "水杯"), "普通的水杯")],
}

def all_items(state, case):
    return [*case.items, *state.dynamic_items.values()]

def ordinary_candidate(room, text):
    if not text:
        return None
    for key, name, aliases, description in POOL.get(room, []):
        identity = f"D_{room}_{key}"
        if text == identity or text == name or any((text.endswith(a) if a in {"找刀","拿刀","找書","找书","拿書","拿书"} else a in text) for a in aliases):
            return Item(id=identity, name=name, room=room, description=description, discovery_dc=1)
    return None


def proposed_item(room, target, case, state, description=""):
    """Resolve a proposed mundane object to a stable identity; no new case resources."""
    import hashlib
    import re
    if not target or not target.startswith("ordinary:"): return None
    name=target.removeprefix("ordinary:").strip()
    pooled=ordinary_candidate(room,name)
    if pooled and pooled.name==name: return pooled
    if not re.fullmatch(r"[\w\- ]{1,24}",name) or any(x in name.casefold() for x in ("鑰匙","钥匙","警徽","證據","证据","線索","线索","密碼","密码","手機","手机","電話","电话","武器","鑰","钥","key","evidence","phone","gun")):
        return None
    if any(name in x.name or x.name in name for x in case.items) or any(name in x.name or name in x.aliases for x in [*case.investigation_targets,*case.interactables]):
        return None
    identity="D_"+room+"_"+hashlib.sha256(name.encode()).hexdigest()[:12]
    return state.dynamic_items.get(identity) or Item(id=identity,name=name,room=room,description=description or f"普通的{name}",discovery_dc=1)

# Grounded offline defaults. The model may propose additional mundane entities
# for any room; this table is not an allow-list in online mode.
FIXTURE_DEFAULTS = {
    "kitchen": {"煤氣灶": "device", "瓦斯爐": "device", "燃氣灶": "device", "烤麵包機": "device", "水槽": "fixture", "冰箱": "device"},
    "study": {"書桌": "fixture", "檯燈": "device", "台燈": "device", "椅子": "fixture"},
    "cell": {"電燈": "device", "椅子": "fixture"},
    "hall": {"電燈": "device", "椅子": "fixture"},
    "basement": {"電燈": "device", "工作桌": "fixture"},
}
def default_fixture(room, name):
    name = {"瓦斯爐":"煤氣灶","燃氣灶":"煤氣灶","煤气灶":"煤氣灶","燃气灶":"煤氣灶","檯燈":"台燈","台灯":"台燈","电灯":"電燈"}.get(name,name)
    return name, FIXTURE_DEFAULTS.get(room,{}).get(name)

def proposed_fixture(room, target, case, state, kind=None):
    from .schema import WorldFixture
    from .world import fixture_for
    name = target.removeprefix("ordinary:").strip()
    name, default = default_fixture(room,name)
    if not proposed_item(room,"ordinary:"+name,case,state) or fixture_for(case,room,name,state=state):
        return None
    kind = default or kind
    if kind not in {"device","fixture"}: return None
    item = proposed_item(room,"ordinary:"+name,case,state)
    return WorldFixture(id=item.id,name=name,room=room,kind=kind,description=f"普通的{name}")
