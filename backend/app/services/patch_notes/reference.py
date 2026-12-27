"""Match the requested property in a passage independently of its article title."""
import re

from app.services.patch_notes.tokens import tokens


def questions(query: str) -> list[str]:
    """Split explicit requests, never a list of names or units inside a question."""
    # Only consider commas when there are no clear sentence boundaries.
    parts = re.split(r"[?？;；]\s*(?:and\s+)?(?=\S)|,?\s+and\s+"
                     r"(?=(?:(?:at|in|on|for|with|from)\s+)?(?:how|which|what|when|where|who|why|can|do|does|is|are)\b)",
                     query, maxsplit=2, flags=re.I)
    if len(parts) == 1:
        # Keep introductory conditions with the first question.
        ask = r"多少|几[级个块天次格倍种点件台份小时]|多[久长大远高快]|什么|哪|何时|怎么|能否|如何|是否|能不能|谁|吗"
        for comma in re.finditer(r"[，,]", query):
            first, rest = query[:comma.start()], query[comma.end():]
            if re.search(ask, first) and re.search(ask, rest):
                parts = [first, rest]
                break
    parts = [part.strip(" ?？,，") for part in parts]
    return parts if len(parts) > 1 and all(parts) else []


def parallel(query: str) -> bool:
    """A shared predicate can ask for separate values without two question marks."""
    return bool(re.search(r"分别|各自|各(?:要|需|有|能|多少|几)|相比|对比|"
                          r"\b(?:versus|compare|respectively|for each)\b|\band\b.*\beach\b", query, re.I))


# A term in the heading identifies the subject. Units and predicates in the
# text distinguish e.g. stored energy from charge rate on that same page.
_DURATION = (r"\d[\d, ]*(?:天|秒|分|小时|周|days?|minutes?|seconds?|hours?|weeks?|[dhms]\b)"
             r"|每(?:天|日|周|月|星期)|\b(?:daily|weekly|monthly|(?:every|per|once a) (?:day|week|month))\b"
             r"|\b(?:one|two|three|four|five|six|seven|eight|nine|ten) (?:hours?|days?|minutes?|weeks?)\b")

_ATTRIBUTES = [
    (r"几级|多少级|what level", r"\d+\s*级|level\s*\d"),
    (r"how much energy|储能|多少能量", r"\d\s*[kmg]?j\b|焦耳"),
    (r"功率|千瓦|兆瓦|瓦特|how much power", r"\d\s*[kmg]?w\b|千瓦|兆瓦|瓦特"),
    (r"多久|多长时间|how long", _DURATION + r"|永久|永远|\b(?:permanent(?:ly)?|forever|indefinitely)\b"),
    (r"几天|多少分钟|how often|how many (?:in-game )?(?:days|minutes|seconds)", _DURATION),
    (r"多少钱|多少金|花费|售价|price|how much does .*cost", r"\d\s*(?:金|g\b|coins?)|price|cost|售价"),
    (r"百分之|百分比|几成|percent", r"%|％|百分之"),
    (r"(?:what|which) size|尺寸|长宽|几乘几",
     r"\d+\s*(?:[×x]|by)\s*\d+|\d+\s*行\s*\d+\s*列|\d+ rows.*\d+ columns"),
    (r"rows and columns|几行几列", r"\d+\s*行\s*\d+\s*列|\d+ rows.*\d+ columns|\d+\s+by\s+\d+"),
    (r"友谊|好感|friendship", r"友谊|好感|friendship"),
    (r"比例|ratio\b", r"比例|均分|比\s*\d|\d\s*[:/]\s*\d|equally|ratio\b"),
    (r"每秒|per second", r"每秒|per second|/s\b|a second"),
    (r"倍率|几倍|multiplier", r"倍|multiplier|\d\s*[×x]|\b(?:double|twice|triple)\b"),
    (r"多少格|几格|how many (?:tiles|slots)", r"\d\s*(?:(?:个)?(?:存储|储物)?格|tiles?|slots?)"),
]


def attributes(query: str) -> list[str]:
    return [evidence for pattern, evidence in _ATTRIBUTES if re.search(pattern, query, re.I)]


def supports(patterns: list[str], text: str) -> bool:
    return all(re.search(pattern, text, re.I) for pattern in patterns)


def named(query: str, names: list[str]) -> bool:
    """Match whole English item names and contiguous Chinese names."""
    for name in names:
        if len(name) == 1 and not name.isascii() and re.search(r"[只头匹棵株条]" + re.escape(name), query):
            return True
        if len(name) < 2 or name.casefold() not in query.casefold():
            continue
        if not name.isascii() or re.search(r"\b" + re.escape(name) + r"s?\b", query, re.I):
            return True
    return False


def overlap(query: str, subject: list[str], passage: str) -> int:
    """Count evidence terms after removing repeated article names from the question."""
    rest = query.casefold()
    for name in sorted(subject, key=len, reverse=True):
        if len(name) > 1:
            rest = rest.replace(name.casefold(), " ")
    return len(set(tokens(rest)).intersection(tokens(passage)) - _FILLER)


_FILLER = set(tokens("how what why are is the and of can does a do in on for to many much it with get I "
                     "多少 什么 多久 可以 怎么 需要 是否 一个 普通 多少 时候 如何"))
