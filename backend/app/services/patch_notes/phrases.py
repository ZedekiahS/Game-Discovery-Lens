"""Every sentence exists in Chinese and English, so switching the page language needs no request."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Text:
    zh: str = ""
    en: str = ""

    def __add__(self, other: "Text") -> "Text":
        return Text(self.zh + other.zh, self.en + other.en)

    def __bool__(self) -> bool:
        return bool(self.zh or self.en)


def listed(texts: Iterable[Text]) -> Text:
    texts = list(texts)
    return Text("、".join(t.zh for t in texts), ", ".join(t.en for t in texts))


def counted(number: int, noun: str) -> str:
    """ "1 fix", "2 fixes", "3 recorded damage buffs"."""
    plural = "es" if noun.endswith(("x", "s", "ch")) else "s"
    return f"{number} {noun}{'' if number == 1 else plural}"


KINDS = {
    "buff": Text("增强", "buff"), "nerf": Text("削弱", "nerf"), "rework": Text("重做", "rework"),
    "change": Text("调整", "change"), "add": Text("新增", "addition"), "remove": Text("移除", "removal"),
    "revert": Text("回退", "revert"), "fix": Text("修复", "fix"), "note": Text("开发者说明", "developer note"),
}
VERBS = {
    "buff": Text("得到增强", "buffed"), "nerf": Text("被削弱", "nerfed"), "rework": Text("重做", "reworked"),
    "add": Text("加入", "added"), "remove": Text("移除", "removed"), "fix": Text("修复", "fixed"),
    "revert": Text("回退", "reverted"),
}
ATTRIBUTES = {
    "rarity": Text("稀有度", "rarity"), "star cost": Text("辉星费用", "star cost"), "cost": Text("费用", "cost"),
    "hp": Text("生命值", "HP"), "block": Text("格挡", "Block"), "damage": Text("伤害", "damage"),
    "strength": Text("力量", "Strength"), "dexterity": Text("敏捷", "Dexterity"), "poison": Text("中毒", "Poison"),
    "doom": Text("灾厄", "Doom"), "energy": Text("能量", "Energy"), "draw": Text("抽牌", "card draw"),
    "forge": Text("铸造", "Forge"), "vigor": Text("活力", "Vigor"), "weak": Text("虚弱", "Weak"),
    "vulnerable": Text("易伤", "Vulnerable"), "focus": Text("集中", "Focus"),
}
RARITIES = {
    "Common": Text("普通", "Common"), "Uncommon": Text("罕见", "Uncommon"),
    "Rare": Text("稀有", "Rare"), "Basic": Text("初始", "Basic"),
}
SECTIONS = {
    "balance": Text("内容与平衡", "content and balance"), "bugfix": Text("修复", "bug fixes"), "art": Text("美术", "art"),
    "audio": Text("音频", "audio"), "ui": Text("界面", "interface"), "text": Text("文本", "text"),
    "performance": Text("性能", "performance"), "modding": Text("模组", "modding"), "intro": Text("公告说明", "introduction"),
}
BRANCHES = {"main": Text("正式版", "main branch"), "beta": Text("测试版", "beta")}


@dataclass(frozen=True)
class Asked:
    """What a question narrows the changes down to: "伤害削弱" / "damage nerf"."""

    zh: str = ""
    noun: str = "change"  # the English noun, before counting
    tail: str = ""  # what follows it: " involving multiplayer"
    verb: Text | None = None  # "was nerfed", when the question is only about that

    def __bool__(self) -> bool:
        return bool(self.zh)

    @property
    def zh_change(self) -> str:
        return self.zh or "改动"

    @property
    def zh_link(self) -> str:
        return "" if self.zh.startswith("与") else "的"
