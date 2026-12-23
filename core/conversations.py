"""Telephone contacts are separate from the main NPC and the case truth."""
from __future__ import annotations

import re
from .schema import PhoneReply


def contact_name(dialed: str) -> str:
    if any(word in dialed.casefold() for word in ("披薩","披萨","比薩","pizza","必勝客")):
        return "披薩店店員"
    if any(word in dialed for word in ("漢堡","汉堡")):
        return "漢堡店店員"
    match=re.search(r"(?:撥打|拨打|打電話給|打电话给|打給|打给|致電|致电|聯絡|联系)\s*(.{1,24}?)(?:的?電話|的?电话|$)",dialed)
    if match:
        name=match.group(1).strip(" ，。！？")
        if name and name not in {"電話","电话","外界"}:
            return name+"（接線人）"
    return "電話接線人"


def opening_line(name: str) -> str:
    if name.endswith("店員"):
        return f"您好，這裡是{name.removesuffix('店員')}，請問要點什麼？"
    return "您好，請問找哪位？"


def explicitly_requests_help(text: str) -> bool:
    # Fail closed for a denial or ambiguous mention; a separate explicit call remains available.
    if re.search(r"(?:不要|別|别|不用|不必|沒有|没有|不需要|不想).{0,12}(?:報警|报警|求助|求救|救援)",text):
        return False
    return bool(re.search(r"(?:請|请|拜託|拜托|幫我|帮我|替我|能不能|可不可以).{0,12}(?:報警|报警|求救|求助|叫救援)|(?:救救我|我需要救援|我需要你幫我報警|我需要你帮我报警)",text))


def offline_reply(name: str, history: list[dict[str,str]], text: str) -> PhoneReply:
    """Context-aware offline demo; no real-world effects or generated case information."""
    restaurant = "店" in name
    if explicitly_requests_help(text):
        return PhoneReply(speech="我知道了，我會試著幫你聯絡支援。請先注意安全。",accepts_help=True)
    if any(w in text for w in ("再見","再见","拜拜","先這樣","先这样")):
        return PhoneReply(speech="好的，再見。",end_call=True)
    if restaurant:
        if any(w in text for w in ("不知道地址","不知道這裡的地址","不知道这里的地址","沒有地址","没有地址","不清楚地址","地標","地标")):
            return PhoneReply(speech="那您知道附近有什麼地標嗎？沒有地址的話，我們暫時無法安排外送。")
        if any(w in text for w in ("外送","配送","送過來","送过来")):
            return PhoneReply(speech="好的，請問外送地址在哪裡？")
        if any(w in text for w in ("自取","到店取")):
            return PhoneReply(speech="好的，請問方便留下稱呼嗎？")
        if any(w in text for w in ("點","点","漢堡","汉堡","披薩","披萨","餐","套餐")):
            return PhoneReply(speech="好的。請問是外送還是自取？")
    if any(w in text for w in ("聽得到","听得到","在嗎","在吗")):
        return PhoneReply(speech="聽得到，您說。")
    return PhoneReply(speech="我在聽。您可以再說詳細一點嗎？")
