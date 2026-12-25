"""Work out what a question is asking: which card, which version, what kind of change."""

import re
from dataclasses import dataclass, field

from app.services.patch_notes.glossary import Entity, Manual, has_han
from app.services.patch_notes.parse import version_key

KINDS = {
    "nerf": r"削弱|砍|nerf(?:s|ed)?|weaken(?:ed)?|变弱",
    "buff": r"增强|加强|强化|buff(?:s|ed)?|strengthened|变强",
    "rework": r"重做|重制|rework(?:s|ed)?|redesigned|改版|大改",
    "revert": r"回退|撤回|改回|还原|退回|回调|回滚|revert(?:s|ed)?|rolled back",
    "remove": r"移除|删除|删掉|删了|去掉|砍掉|取消|弃用|removed?|deprecated|taken out",
    "add": r"新增|加入|添加|增加了?新|新出|上线|引入|实装|added|introduced",
    "fix": r"修复|修好|修了|修正|fix(?:es|ed)?",
}
DIRECTIONS = {
    "up": r"提高|提升|上调|增加|变高|变多|变大|涨|increase[sd]?|raised|go(?:es)? up|went up|higher",
    "down": r"降低|下调|减少|变低|变少|变小|下降|降|decrease[sd]?|reduced?|lowered|go(?:es)? down|went down|lower",
}
ATTRIBUTES = {
    "rarity": r"稀有度|rarity|\bcommon\b|\buncommon\b|\brare\b",
    "star cost": r"辉星费用|star cost",
    "cost": r"费用|耗能|几费|多少费|\d费|cost|价格",
    "hp": r"血量|生命值|生命|\bhp\b|多少血|几点血",
    "block": r"格挡|护甲|block",
    "damage": r"伤害|damage",
    "strength": r"力量|strength",
    "dexterity": r"敏捷|dexterity",
    "poison": r"中毒|poison",
    "doom": r"灾厄|doom",
    "energy": r"能量|energy",
    "draw": r"抽牌|抽几张|draw",
    "forge": r"铸造|forge",
    "vigor": r"活力|vigor",
    "weak": r"虚弱|\bweak\b",
    "vulnerable": r"易伤|vulnerable",
    "focus": r"集中|focus",
}
SECTIONS = {
    "balance": r"平衡性?|数值改动|balance",
    "art": r"美术|卡图|art\b",
    "audio": r"音效|音乐|音频",
    "ui": r"界面|\bui\b",
    "modding": r"模组|\bmods?\b",
    "performance": r"性能|优化",
}
CURRENT = r"现在|目前|当前|如今|最新(?:的)?(?:数值|状态|效果|是)|\bnow\b|\bcurrent(?:ly)?\b|\btoday\b"
# "给几点格挡" without any word about changing asks for today's number.
AMOUNT = r"几点|几费|几张|几层|几个|多少|how much|how many (?!times)"
CHANGING = r"什么时候|啥时候|何时|哪|几次|多少次|改|变|[加增减降涨砍调从]|when|which|chang|\bfrom\b|\bget\b"
WHEN = r"什么时候|啥时候|何时|哪一?次|哪一?个?版|\bwhen\b|\bwhich\b"
WHY = r"为什么|为啥|为何|原因|理由|怎么想|why"
INTRODUCED = (
    r"加入|加的|新增|添加|上线|推出|支持|引入|实装|新出|开始有|什么时候有|哪个版本有|"
    r"从哪|开始|added|introduced|support"
)
FIRST = r"第一次|最早|首次|最初|\bfirst\b"
LAST = r"最近一次|最近|上一次|上次|最后一次|最后|\blatest\b|\blast\b|most recent"
_STOP = re.compile(
    r"什么时候|啥时候|何时|哪个版本|哪一个版本|哪次|哪一次|哪个|哪些|几次|多少次|多少|几张|几点|"
    r"版本|更新|补丁|公告|官方|游戏|改动|改变|改过|改成|改了|改的|改|调整|变化|变成|变了|变动|变|"
    r"怎么|怎样|什么|是否|有没有|是不是|能不能|吗|呢|吧|啊|了|的|被|是|在|有|把|将|对|和|与|从|到|"
    r"这张|那张|这个|那个|卡牌|张牌|牌|卡|遗物|药水|数值|效果|一共|总共|都|做过|做了|做|过|次|请问|"
    r"东西|内容|方面|地方|新的|告诉我|我想知道|历史|记录|测试版|正式版|杀戮尖塔\s?2?|尖塔|"
    # Whole words only, or "in" would eat into "invincible".
    r"\b(?:beta|main|branch|when|what|which|where|who|how|why|was|were|did|does|do|is|are|be|been|has|have|had|"
    r"the|a|an|this|that|it|its|cards?|relics?|potions?|enemy|boss|patch(?:es)?|versions?|updates?|notes?|game|"
    r"chang(?:e|es|ed|ing)|much|many|times|get|gets|got|in|of|to|for|on|by|at|with|and|or|s|now|there|any|made|"
    r"happen(?:ed)?|slay|spire|please|tell|me|i|you|we)\b"
    r"|[\s\W_]",
    re.I,
)


# Words that only make it a question. They would otherwise match announcement prose such as
# "we don't yet know when (什么时候) this will happen".
_ASKING = re.compile(
    r"我想知道|告诉我|请问|(?:是|在|从)?(?:什么时候|啥时候|何时|哪一?个版本|哪一?次更新|哪一?次)|"
    r"怎么样|怎么|是不是|有没有|是否|吗|呢|吧|啊|[?？。!！]|"
    r"\b(?:(?:in )?(?:which|what) (?:patch|version|update)|when|how (?:many times|much|many)|what|why|"
    r"was|were|did|does|do|is|are|has|have|been|the)\b",
    re.I,
)
_LITERAL = re.compile(r"[a-z][a-z0-9.+-]{2,}|\d{4,}")
_CAPITALISED = re.compile(r"(?<=[^\W_] )[A-Z][\w+-]+")


@dataclass
class Query:
    text: str
    core: str = ""  # the question without its question words, for searching
    literals: list[str] = field(default_factory=list)  # Latin words and long numbers in it
    names: list[str] = field(default_factory=list)  # capitalised words inside an English question
    entities: list[int] = field(default_factory=list)
    pools: list[str] = field(default_factory=list)
    sections: list[str] = field(default_factory=list)
    versions: list[str] = field(default_factory=list)
    unknown_versions: list[str] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)
    direction: str | None = None
    attrs: list[str] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)  # English for general terms in the question
    branch: str | None = None
    current: bool = False
    why: bool = False
    when: bool = False
    target_pools: list[str] = field(default_factory=list)  # "改成先古牌": what it became
    introduced: bool = False  # asks when something first appeared
    position: str | None = None  # "first" | "last"
    residue: str = ""  # what nothing above explains; drives the free-text search


class Understander:
    def __init__(
        self, entities: list[Entity], manual: Manual, versions: list[tuple[str, str]],
        ordinary: frozenset[str] = frozenset(),
    ) -> None:
        self.manual = manual
        self.ordinary = ordinary  # words the posts also use in lower case, such as "break"
        self.versions = versions
        self.names: list[tuple[str, int]] = []
        for i, entity in enumerate(entities):
            for name in {entity.name.rstrip("+"), *(a.rstrip("+") for a in entity.aliases)}:
                self.names.append((name.lower(), i))
            self.names += [(z, i) for z in entity.zh]
        self.names.sort(key=lambda n: -len(n[0]))
        self.pools = sorted(
            ((alias, pool) for pool, zh in manual.pools.items() for alias in [pool.lower(), *zh]),
            key=lambda p: -len(p[0]),
        )

    @staticmethod
    def _find(needle: str, text: str) -> tuple[int, int] | None:
        if has_han(needle):
            at = text.find(needle)
            return (at, at + len(needle)) if at >= 0 else None
        match = re.search(rf"(?<![a-z]){re.escape(needle)}(?![a-z])", text)
        return match.span() if match else None

    def _is_ordinary_word(self, name: str, after: str, question: str) -> bool:
        """"When did my save break?" is not about the card Break, but "when was Break buffed" is."""
        return (
            name in self.ordinary
            and not re.match(r"\s*(?:card|relic|potion|power|event)", after)
            and not re.search(rf"(?<![A-Za-z]){re.escape(name.capitalize())}(?![A-Za-z])", question)
        )

    def _versions(self, text: str, query: Query) -> str:
        known = {v for v, _ in self.versions}
        for match in re.finditer(r"v?\s?(?<![\d.])(0?\.?\d{2,3}(?:\.\d+)?)(?![\d.])", text):
            raw = match[1]
            if not re.match(r"0?\.", raw) and "v" not in match[0]:
                continue
            version = "0." + re.sub(r"^0?\.", "", raw)
            exact = version if version.count(".") == 2 else version + ".0"
            if exact in known:
                query.versions.append(exact)
            elif family := sorted(
                (v for v in known if v.startswith(exact.rsplit(".", 1)[0] + "."))
                if version.count(".") == 1
                else [],
                key=version_key,
            ):
                query.versions += family
            else:
                query.unknown_versions.append(exact)
            text = text.replace(match[0], " ", 1)
        numerals = {"一": 1, "二": 2, "三": 3, "四": 4, "1": 1, "2": 2, "3": 3, "4": 4}
        major = re.search(
            r"(?:大型更新|重大更新|大更新|major update)\s*#?\s*([一二三四1-4])"
            r"|第([一二三四1-4])次(?:大型|重大|大)更新",
            text,
        )
        if major:
            number = numerals[major[1] or major[2]]
            title = next((v for v, t in self.versions if f"Major Update #{number} " in t), None)
            if title:
                query.versions.append(title)
            else:
                query.unknown_versions.append(f"#{number}")
            text = text.replace(major[0], " ", 1)
        return text

    def parse(self, question: str) -> Query:
        query = Query(question, core=_ASKING.sub(" ", question).strip() or question)
        text = self._versions(question.lower(), query)
        rest = text
        # "恐惧症" (phobia) is not the card 恐惧, and "怪物图鉴" is not about monsters: a short
        # name inside a longer known term does not count.
        blocked = [(at, at + len(zh)) for zh in self.manual.terms if (at := text.find(zh)) >= 0]

        def inside_longer(span: tuple[int, int]) -> bool:
            return any(
                a <= span[0] and span[1] <= b and b - a > span[1] - span[0] for a, b in blocked
            )

        for name, entity in self.names:
            if (span := self._find(name, rest)) and not inside_longer(span):
                if self._is_ordinary_word(name, rest[span[1] :], question):
                    continue
                if entity not in query.entities:
                    query.entities.append(entity)
                # Same-length padding keeps the positions of the terms found above valid.
                rest = rest[: span[0]] + " " * (span[1] - span[0]) + rest[span[1] :]
        for alias, pool in self.pools:
            if (span := self._find(alias, rest)) and not inside_longer(span):
                if pool not in query.pools:
                    query.pools.append(pool)
                rest = rest[: span[0]] + " " * (span[1] - span[0]) + rest[span[1] :]
        query.attrs = [a for a, p in ATTRIBUTES.items() if re.search(p, rest)]
        if "star cost" in query.attrs and "cost" in query.attrs:
            query.attrs.remove("cost")
        unread = rest
        for zh in sorted(self.manual.terms, key=len, reverse=True):
            if zh in unread:  # longest first, so 稀有度 is not also read as 稀有
                query.terms.append(self.manual.terms[zh])
                unread = unread.replace(zh, " ")
        for pattern in (ATTRIBUTES[a] for a in query.attrs):
            rest = re.sub(pattern, " ", rest)
        if query.versions:
            query.sections = [k for k, p in SECTIONS.items() if re.search(p, rest)]
            for section in query.sections:
                rest = re.sub(SECTIONS[section], " ", rest)
        query.kinds = [k for k, p in KINDS.items() if re.search(p, rest)]
        query.direction = next((d for d, p in DIRECTIONS.items() if re.search(p, rest)), None)
        query.current = bool(re.search(CURRENT, rest)) or bool(
            query.entities and re.search(AMOUNT, rest) and not re.search(CHANGING, rest)
        )
        query.introduced = bool(re.search(INTRODUCED, rest))
        query.why = bool(re.search(WHY, rest))
        query.when = bool(re.search(WHEN, rest))
        query.target_pools = [
            pool
            for alias, pool in self.pools
            if re.search(rf"(?:改成|变成|改为|变为){re.escape(alias)}", text)
        ]
        query.position = (
            "first" if re.search(FIRST, rest) else "last" if re.search(LAST, rest) else None
        )
        if re.search(r"正式版|主分支|(?<![a-z])main(?![a-z])", rest):
            query.branch = "main"
        elif re.search(r"测试版|(?<![a-z])beta(?![a-z])", rest):
            query.branch = "beta"
        for pattern in [*KINDS.values(), *DIRECTIONS.values(), CURRENT, WHY, FIRST, LAST]:
            rest = re.sub(pattern, " ", rest)
        query.literals = [w for w in _LITERAL.findall(rest) if not _STOP.fullmatch(w)]
        query.names = [w for w in _CAPITALISED.findall(question) if not _STOP.fullmatch(w)]
        query.residue = _STOP.sub("", rest)
        return query
