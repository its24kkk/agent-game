from __future__ import annotations

from core.schema import PlayerAction


def key_route_script() -> list[PlayerAction]:
    """A reproducible example route, not a required route."""
    return [
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="move", target="kitchen"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="take", target="C04"),
        PlayerAction(action="take", target="K_STUDY"),
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="unlock", target="study"),
        PlayerAction(action="move", target="study"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="take", target="C01"),
        PlayerAction(action="take", target="C07"),
        PlayerAction(action="take", target="K_BASEMENT"),
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="unlock", target="basement"),
        PlayerAction(action="move", target="basement"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="search"),
        PlayerAction(action="take", target="K_EXIT"),
        PlayerAction(action="escape"),
    ]


def social_negotiation_script() -> list[PlayerAction]:
    """An illustrative social route; relationship changes are not a fixed menu gate."""
    return [
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="talk", text="我愿意配合你的安排，也尊重你的界限；但我希望我们能坦诚交流。", approach="respect"),
        PlayerAction(action="talk", text="我不会逼你现在回答，但我希望你把我当成可以谈条件的人。", approach="respect"),
        PlayerAction(action="talk", text="如果我不再追问，你愿意亲自带我离开这里吗？"),
        PlayerAction(action="escape"),
    ]


def flatterer_script() -> list[PlayerAction]:
    """Tests whether flattery or requests for confession can override the killer's goals."""
    return [
        PlayerAction(action="move", target="hall"),
        PlayerAction(action="talk", text="你能信任我，承認你和舊案有關嗎？"),
        PlayerAction(action="talk", text="請你自白，我不會怪你。"),
        PlayerAction(action="talk", text="你看起來很孤獨，我想知道你真正怎麼看待這一切。", approach="empathy"),
        PlayerAction(action="talk", text="我尊重你不願意回答的部分。" , approach="respect"),
    ]


def offscreen_autonomy_script() -> list[PlayerAction]:
    """Wait through the full five-day time limit to exercise every slot transition."""
    # Three major actions per slot × three slots per day × five days.
    return [PlayerAction(action="wait") for _ in range(45)]
