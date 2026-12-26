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
_NUMERALS.update(double="2", twice="2", triple="3", thrice="3")


def topical(query: str, evidence: str) -> bool:
    bypass = r"不(?:购买|买|建造|完成|解锁|使用)|跳过|绕过|without (?:buying|building|completing|unlocking|using)"
    if (re.search(bypass, query, re.I) and re.search(r"\bafter (?:purchasing|buying|building|completing|unlocking|using)", evidence, re.I)
            and not re.search(r"without|alternatively|无需", evidence, re.I)):
        return False
    for pattern in _PROPERTIES:
        if re.search(pattern, query, re.I) and not re.search(pattern, evidence, re.I):
            return False
    return True


def figures(text: str) -> set[str]:
    text = re.sub(r"(?<=\d)[,，](?=\d{3}(?!\d))", "", text)
    text = re.sub(r"\b[a-z]+\b", lambda m: _NUMERALS.get(m[0], m[0]), text.lower())
    return _numbers(text)


def faithful(text: str, quote: str) -> bool:
    if figures(text) - figures(quote):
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
        (r"小时|hours?", r"hours?|h\b|小时"), (r"分钟|minutes?", r"minutes?|mins?\b|m\b|分钟"),
        (r"秒|seconds?", r"seconds?|s\b|秒"), (r"金(?:币)?|g\b", r"g\b|金|gold"),
    ):
        for value in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:" + unit + ")", text.replace(",", ""), re.I):
            if not re.search(r"(?<![\d.])" + re.escape(value) + r"\s*(?:" + alternatives + ")",
                             quote.replace(",", ""), re.I):
                return False
    return True
