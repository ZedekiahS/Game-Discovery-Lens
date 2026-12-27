"""Check claims against their own source, never the union of retrieved numbers."""
import re

from app.services.patch_notes.writer import _numbers

# A price or duration can be real and still answer the wrong question.
_PROPERTIES = (
    r"租[赁金用]|周租|月租|\brent(?:al|ing|s)?\b|\blease\b",
    r"退[货款回]|返还|报销|refund|reimburse",
    r"订阅|月费|年费|subscription|monthly fee|annual fee",
    r"维修|保养|maintenance|repair",
    r"报名费|入场费|门票|registration fee|entry fee|admission",
    r"保险|insurance",
    r"每次使用|每次传送|per use|each use|each time",
    r"分贝|decibel|\bdb\b",
    r"帧率|\bfps\b|frame rate",
)
_NUMERALS = dict(zip("zero one two three four five six seven eight nine ten eleven twelve".split(),
                     map(str, range(13))))
_MULTIPLIERS = {
    "2": r"双倍|两倍|(?<![十百])二倍|翻倍|翻一番|\b(?:doubl(?:e[ds]?|ing)|twice|twofold|two times)\b",
    "3": r"(?<![十百])三倍|\b(?:tripl(?:e[ds]?|ing)|thrice|threefold|three times)\b",
}

# A duration with an unrelated unit can otherwise pass as evidence for a
# different action. Answers must use the requested unit without conversion.
_DURATIONS = (
    (r"(?:多少|几)秒|how many seconds?", r"秒|\bseconds?\b|\d\s*s\b"),
    (r"(?:多少|几)分钟|how many minutes?", r"分钟|\bminutes?\b|\d\s*min(?:s)?\b"),
    (r"(?:多少|几)(?:个)?小时|how many hours?", r"小时|\bhours?\b|\d\s*h\b"),
)

_BUY = re.compile(r"买|购入|购得|购置|\b(?:buy|buying|bought|purchas(?:e[ds]?|ing))\b", re.I)
_RESALE = re.compile(r"转卖|卖出|卖给|卖掉|出售给|回收价|\b(?:resale|(?:i|you|players) sell|sell(?:ing)? (?:price|value)|"
                     r"for selling|sells? for|sold for|sell to)\b", re.I)


def transaction_matches(query: str, quote: str) -> bool:
    """Keep player purchase and resale evidence separate, even for the same item."""
    buying, selling = bool(_BUY.search(query)), bool(_RESALE.search(query))
    if buying == selling:
        return True
    wanted, opposite = (_BUY, _RESALE) if buying else (_RESALE, _BUY)
    return not opposite.search(quote) or bool(wanted.search(quote))


_DIRECTIONS = (
    (r"放电|\bdischarg(?:e[ds]?|ing)\b", r"充电|\bcharg(?:e[ds]?|ing)\b"),
    (r"离开|发车|出发|\b(?:leav(?:es?|ing)|depart(?:s|ed|ure|ing)?)\b",
     r"到达|抵达|到站|\barriv(?:e[ds]?|al|ing)\b"),
)
_EVENT = r"生日|节日|\b(?:birthday|holiday|festival)s?\b"


def action_matches(request: str, quote: str) -> bool:
    """A matching time or priority for the reverse action is insufficient."""
    for left, right in _DIRECTIONS:
        a, b = bool(re.search(left, request, re.I)), bool(re.search(right, request, re.I))
        if a != b:
            wanted, opposite = (left, right) if a else (right, left)
            if re.search(opposite, quote, re.I) and not re.search(wanted, quote, re.I):
                return False
    if (re.search(r"平时|通常|一般|\b(?:usually|normally|regular hours)\b", request, re.I)
            and not re.search(_EVENT, request, re.I) and re.search(_EVENT, quote, re.I)
            and re.search(r"\d\s*(?:[ap]\.?m\b|点|时)|\d:\d\d", quote, re.I)
            and not re.search(r"except|unless|除.+外", quote, re.I)):
        return False
    return True


def topical(query: str, evidence: str) -> bool:
    if (re.search(r"(?:额外|额外增加|多得)(?:多少|几)|how (?:much|many) (?:extra|additional)\b", query, re.I)
            and not re.search(r"额外|增加|加成|奖励|\b(?:extra|additional|bonus|adds?|increases?)\b", evidence, re.I)):
        return False
    bypass = r"不(?:购买|买|建造|完成|解锁|使用)|跳过|绕过|without (?:buying|building|completing|unlocking|using)"
    if (re.search(bypass, query, re.I) and re.search(r"\bafter (?:purchasing|buying|building|completing|unlocking|using)", evidence, re.I)
            and not re.search(r"without|alternatively|无需", evidence, re.I)):
        return False
    for pattern in _PROPERTIES:
        if re.search(pattern, query, re.I) and not re.search(pattern, evidence, re.I):
            return False
    for requested, unit in _DURATIONS:
        if re.search(requested, query, re.I) and not re.search(unit, evidence, re.I):
            return False
    return True


def figures(text: str) -> set[str]:
    text = re.sub(r"(?<=\d)[,，](?=\d{3}(?!\d))", "", text)
    for number, pattern in _MULTIPLIERS.items():
        text = re.sub(pattern, f" {number} ", text, flags=re.I)
    text = re.sub(r"\b[a-z]+\b", lambda m: _NUMERALS.get(m[0], m[0]), text.lower())
    return _numbers(text)


_COLORS = (
    ("红", "red"), ("蓝", "blue"), ("绿", "green"), ("黄", "yellow"), ("橙", "orange"),
    ("紫", "purple"), ("白", "white"), ("黑", "black"), ("粉", "pink"), ("棕", "brown"),
    ("灰", "gr[ae]y"), ("青", "cyan"),
)


def quantity_answered(query: str, text: str) -> bool:
    """'There is a penalty' does not answer 'how much is the penalty?'."""
    if re.search(r"几点(?:钟|开|关|到|离|出|打)|\bwhat time (?:does|do|did|will|can)\b", query, re.I):
        if not (figures(text) or re.search(r"[一二三四五六七八九十两]点|正午|中午|午夜|\b(?:noon|midnight)\b", text, re.I)):
            return False
    if not re.search(r"多少|几(?:个|块|级|天|台|次|格|件|份|小时)", query):
        return True
    return bool(figures(text) or re.search(
        r"[零两二三四五六七八九十百千万半]|一(?:个|块|级|天|台|次|格|件|份|小时)|无需|不需要|免费|没有", text))


def color_supported(query: str, text: str, quote: str) -> bool:
    """A colour must be grounded in the same quote as the claim, not a nearby article."""
    if not re.search(r"颜色|什么色|哪种色", query):
        return True
    for zh, en in _COLORS:
        if re.search(rf"{zh}(?:色|线|灯|光|[。！]|$)", text) and not re.search(rf"{zh}|\b{en}\b", quote, re.I):
            return False
    return True


# A contrast can mention two numbered variants but only assign a use to one.
# Keep the identifier next to its predicate, including across translations.
_USED_FOR = re.compile(
    r"(?<=[a-z\u4e00-\u9fff])[-‐‑](\d+)\s*(?:(?:is|are|can be)\s+)?"
    r"(?:used (?:to|for)\b|an ingredient of\b|makes?\b|produces?\b|(?:可|能)?(?:用来|用于|生产|制造|来做))", re.I)


def use_matches(text: str, quote: str) -> bool:
    uses = set(_USED_FOR.findall(quote))
    return not uses or set(_USED_FOR.findall(text)) <= uses


def applicable(request: str, quote: str) -> str:
    """Exclude a later upgrade clause when the question explicitly rules it out."""
    if re.search(r"刚解锁|尚未升级|还没.{0,5}(?:研究|升级)|未升级|before (?:any |further )?upgrades?|"
                 r"without (?:any |further )?(?:research|upgrades?)", request, re.I):
        return re.split(r"[,;，；]\s*(?:with [^,;.]{0,25}further (?:research|upgrade)|"
                        r"after (?:further )?(?:research|upgrading)|后续研究|升级后)", quote, maxsplit=1, flags=re.I)[0]
    return quote


def faithful(text: str, quote: str) -> bool:
    if figures(text) - figures(quote) or not action_matches(text, quote):
        return False
    if not use_matches(text, quote):
        return False
    if (re.search(r"只能|仅能|\bcan only\b", text, re.I)
            and not re.search(r"只能|仅|唯一|必须|\b(?:only|sole|must|exclusively|requires?)\b", quote, re.I)):
        return False
    # "Two flowers" is not evidence for "double yield". Check the multiplier
    # as a relation as well as comparing the numbers themselves.
    for number, pattern in _MULTIPLIERS.items():
        factor = pattern + rf"|(?<![\d.]){number}\s*(?:倍|times\b|[×x](?!\s*\d))"
        if re.search(factor, text, re.I) and not re.search(factor, quote, re.I):
            return False
    # Do not turn a potential adverse effect into the purpose of a restriction.
    if (re.search(r"\b(?:because|would|otherwise)\b", quote, re.I)
            and re.search(r"\bto (?:obscure|hide|block|damage|prevent access)\b|为了(?:遮|挡|破坏)", text, re.I)):
        return False
    negative = r"\b(?:cannot|can't|never|unable to|does not|will not)\b|不能|无法|不会|不可"
    if re.search(negative, quote, re.I) and not re.search(negative, text, re.I):
        if re.search(r"\b(?:can|will|always|able to)\b|可以|能够|一定", text, re.I):
            return False
    if not topical(text, quote):
        return False
    # A generated quantity must retain its unit, even if the number itself occurs elsewhere.
    for unit, alternatives in (
        (r"kw|千瓦", r"kw|千瓦"), (r"mw|兆瓦", r"mw|兆瓦"), (r"%|％", r"%|％|percent"),
        (r"gj|吉焦|gigajoules?", r"gj|吉焦|gigajoules?"), (r"mj|兆焦|megajoules?", r"mj|兆焦|megajoules?"),
        (r"小时|hours?", r"hours?|h\b|小时"), (r"分钟|minutes?", r"minutes?|mins?\b|m\b|分钟"),
        (r"秒|seconds?", r"seconds?|s\b|秒"), (r"金(?:币)?|g\b", r"g\b|金|gold"),
    ):
        for value in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:" + unit + ")", text.replace(",", ""), re.I):
            if not re.search(r"(?<![\d.])" + re.escape(value) + r"\s*(?:" + alternatives + ")",
                             quote.replace(",", ""), re.I):
                return False
    return True
