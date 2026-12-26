"""Read explicit before/after values under named Warhammer III patch headings."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import re

from app.services.patch_notes.index import PatchIndex, Record
from app.services.patch_notes.warhammer import _key

# Only fully qualified attributes are interchangeable. Keep additional HP distinct
# from HP, armour-piercing separate from base damage, and SP costs separate from MP.
ATTRIBUTES = {
    "melee attack": ("近战攻击", "近攻"),
    "melee defence": ("近战防御", "近防", "melee defense"),
    "armour": ("护甲", "护甲值", "armor"),
    "leadership": ("领导力",),
    "morale": ("士气",),
    "charge bonus": ("冲锋加成", "冲锋奖励"),
    "hit points": ("生命值", "血量", "hp", "health"),
    "additional hit points": ("额外生命值", "额外血量"),
    "entity mass": ("实体质量",),
    "mass": ("质量",),
    "range": ("射程",),
    "effective range": ("有效射程",),
    "effect range": ("效果范围",),
    "weapon strength": ("武器威力", "武器强度"),
    "base weapon damage": ("基础武器伤害", "基础近战伤害", "base melee damage"),
    "armour piercing weapon damage": ("破甲武器伤害", "破甲近战伤害", "ap melee damage"),
    "base missile damage": ("基础远程伤害",),
    "armour piercing missile damage": ("远程破甲伤害", "破甲远程伤害", "ap missile damage"),
    "base explosion damage": ("基础爆炸伤害",),
    "armour piercing explosion damage": ("破甲爆炸伤害",),
    "ammo": ("弹药", "弹药量", "ammunition"),
    "ammo of primary missile weapon": ("主武器弹药量",),
    "reload time": ("装填时间",),
    "base reload time (seconds)": ("基础装填时间", "base reload time"),
    "recruitment cost (mp)": ("多人招募费", "多人招募成本", "多人招募费用", "多人招募价格", "mp recruitment cost"),
    "recruitment cost (sp)": ("单人招募费", "单人招募成本", "战役招募费用", "单人招募费用", "sp recruitment cost"),
    "upkeep cost": ("维护费", "维持费", "维护费用", "upkeep"),
    "winds of magic cost": ("魔法之风消耗", "魔风消耗"),
    "max entities hit by splash attack": ("溅射目标上限", "溅射攻击目标上限"),
    "bonus vs. large": ("反大加成", "对大型加成", "bonus vs large"),
    "bonus vs. infantry": ("反步加成", "对步兵加成", "bonus vs infantry"),
    "run speed": ("奔跑速度",),
    "fly speed": ("飞行速度",),
    "active time (seconds)": ("生效时间", "active time"),
    "recharge time (seconds)": ("冷却时间", "recharge time"),
    "number of uses": ("使用次数",),
}
LABELS = {alias: key for key, aliases in ATTRIBUTES.items() for alias in (key, *aliases)}
NAMES = {
    "雷霆驳船": "thunderbarge", "雷霆巨舰": "thunderbarge", "蟾蜍龙": "toad dragon",
    "地狱守卫": "infernal guard", "地狱卫士": "infernal guard",
    "地狱守卫（巨型武器）": "infernal guard (great weapons)",
    "神殿守卫": "temple guard", "神殿守军": "temple guard",
    "死灵巨像": "necrofex colossus", "旋翼轰炸机": "gyrobombers", "旋翼直升机": "gyrocopters",
}
NUMBER = r"\d+(?:\.\d+)?"
PAIR = re.compile(
    rf"(?P<stat>[a-z. ()]+?)(?:\s*[:=]|\s+(?:increased|reduced|decreased|changed) from)\s*"
    rf"(?P<old>{NUMBER})\s*(?:→|->|>|to)\s*(?P<new>{NUMBER})(?: seconds| meters| per unit)?\.?", re.I)
# Some patches put the absolute values in brackets following a delta.
BRACKETS = re.compile(rf"(?:[+-]{NUMBER} )?([a-z ]+?)(?: now {NUMBER})? \(({NUMBER}) > ({NUMBER})\)\.?", re.I)
DRAGONS = {"miao ying", "yuan bo", "zhao ming"}
DRAGON = re.compile(r"龙形态|巨龙形态|\bdragon form\b", re.I)
VALUE = re.compile(rf"({NUMBER})\s*(点|秒|米|金|金币|seconds?|met(?:er|re)s?|gold)?$", re.I)


@dataclass(frozen=True)
class StatChange:
    record: Record
    name: str
    stat: str
    before: str
    after: str


def _clean(text: str) -> str:
    return text.casefold().replace("’", "'").strip()


def _parse(record: Record) -> StatChange | None:
    name = record.group.split(" / ")[-1].rstrip(":")
    if not name or len(name) > 96 or name.lower() in {"lord", "here are the stat changes", "bombs"}:
        return None
    text = _clean(record.text)
    pair = PAIR.fullmatch(text) or BRACKETS.fullmatch(text)
    if pair and pair[1] in LABELS and pair[2] != pair[3]:
        return StatChange(record, name, LABELS[pair[1]], pair[2], pair[3])
    # A later relative change (e.g. "increased by +2") does not give an
    # absolute value but prevents us from relying on the earlier one.
    relative = re.match(r"([a-z. ()]+?) (?:increased|reduced|decreased|changed) (?:by|to) ", text)
    if relative and relative[1] in LABELS:
        return StatChange(record, name, LABELS[relative[1]], "", "")
    return None


@lru_cache(maxsize=1)
def histories(index: PatchIndex) -> dict[str, dict[str, list[StatChange]]]:
    """Keep variants in the unit name, including mounts, equipment and regiments."""
    facts = defaultdict(dict)
    for record in index.records:
        if record.post.branch == "main" and record.post.version and (fact := _parse(record)):
            facts[_clean(fact.name)].setdefault(fact.stat, []).append(fact)
    for stats in facts.values():
        for sequence in stats.values():
            sequence.sort(key=lambda fact: _key(fact.record.post.version))
    for alias, name in (index.manual.terms | NAMES).items():
        if _clean(name) in facts:
            facts[_clean(alias)] = facts[_clean(name)]
    return dict(facts)


def compare(index: PatchIndex, sentence: str) -> tuple[str, list[StatChange]] | None:
    """An exact subject, stat and value in a standalone claim. Reject qualified comparisons."""
    # Do not infer a base stat from an upgraded, buffed, mounted or conditional value.
    line = _clean(sentence).rstrip("。.!！;；")
    if not re.search(r"\d", line):
        return None
    normalized = DRAGON.sub("", line)
    normalized = re.sub(r"^(?:目前|当前|现在)", "", normalized).strip()
    for name, stats in histories(index).items():
        subject = normalized if name.startswith("the ") else normalized.removeprefix("the ")
        if not subject.startswith(name):
            continue
        rest = re.sub(r"^(?:'s|的|:|：| —)?\s*", "", subject[len(name):])
        rest = re.sub(r"^(?:has |have |拥有|有)", "", rest)
        # Both “unit melee attack is 60” and “unit has 60 melee attack”.
        unit = None
        if first := re.fullmatch(rf"({NUMBER})\s*(?:点)?(.+)", rest):
            number, label = first[1], first[2]
        elif last := VALUE.search(rest):
            label = re.sub(r"(?:\s+(?:is|of|are|=)|[=:：是为]|数值为)?\s*$", "", rest[:last.start()]).strip()
            number, unit = last.groups()
        else:
            continue
        stat = LABELS.get(label)
        if stat not in stats:
            continue
        if unit and unit != "点":
            if (unit in {"金", "金币", "gold"} and "cost" not in stat
                    or (unit == "秒" or unit.startswith("sec")) and "time" not in stat
                    or (unit == "米" or unit.startswith("met")) and "range" not in stat):
                continue
        changes = stats[stat]
        latest = changes[-1]
        dragon = _clean(latest.name) in DRAGONS
        if dragon != bool(DRAGON.search(line)) or not latest.after:
            return "changed", [latest]
        # Do not break a tie when the same patch lists different values.
        for other in changes[:-1]:
            if _key(other.record.post.version) == _key(latest.record.post.version) and other.after != latest.after:
                return "changed", [latest, other]
        if number == latest.after:
            return "reference", [latest]
        if number == latest.before:
            return "outdated", [latest]
        for earlier in reversed(changes[:-1]):
            if number in {earlier.before, earlier.after}:
                return "outdated", [latest, earlier]
        return "changed", [latest]
    return None
