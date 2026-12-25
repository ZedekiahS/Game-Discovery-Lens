"""Pull "damage increased from 8(10) → 9(11)" out of a change as structured old/new values.

Numbers in brackets are the upgraded card (or, for enemies, the higher Ascension) and are
kept exactly as the developers wrote them.
"""

import re
from dataclasses import dataclass

from app.services.patch_notes.parse import plain

_NUM = r"[+-]?\d[\d,]*(?:\.\d+)?(?:%|x\d+)?(?:\s?\([+-]?\d+%?(?:x\d+)?\))?(?:x\d+)?"
_VALUE = rf"(?:\d+-\d+\(\d+-\d+\)|{_NUM}(?:\s?-\s?{_NUM})?)"
_RARITY = r"(?:Common|Uncommon|Rare|Basic|Ancient|Event)"
_ARROW = r"\s*(?:→|->|=>|to)\s*"
_CHANGE = re.compile(
    rf"(?P<attr>[A-Za-z][A-Za-z0-9' /-]*?)\s*(?:\bfrom\s+)?"
    rf"(?<![\w+-])(?P<old>{_VALUE}|{_RARITY}){_ARROW}(?P<new>{_VALUE}|{_RARITY})(?![\w%])"
)
_AMOUNT = re.compile(
    r"(?:^|[\"“] ?|[.] |- )(?:Deal|Gain|Apply) (\d+(?:\(\d+\))?) "
    r"((?i:damage|block|strength|dexterity|vigor|weak|vulnerable|poison|doom))\b([^.\"”]*)"
)
_DEPENDS = re.compile(r"\b(?:for each|every|per|times|twice|whenever|when|if|equal)\b", re.I)
_FILLER = re.compile(
    r"\b(is|was|are|has been|have been|now|been|slightly|increased|decreased|reduced|raised|"
    r"lowered|changed|shifted|moved|goes|went|gone|from|by|at|its|the|their|all|and|upgraded|"
    r"base)\b",
    re.I,
)
ATTRIBUTES = {
    "rarity": r"rarity|common|uncommon|rare",
    "star cost": r"star cost",
    "cost": r"\b(cost|costs|price)\b",
    "hp": r"\b(max hp|hp|health)\b",
    "block": r"\bblock\b",
    "damage": r"\bdamage\b",
    "strength": r"\bstrength\b",
    "dexterity": r"\bdexterity\b",
    "poison": r"\bpoison\b",
    "doom": r"\bdoom\b",
    "energy": r"\benergy\b",
    "draw": r"\b(draw|draws|drawn)\b",
    "forge": r"\bforge\b",
    "vigor": r"\bvigor\b",
    "weak": r"\bweak\b",
    "vulnerable": r"\bvulnerable\b",
    "focus": r"\bfocus\b",
}


@dataclass(frozen=True)
class ValueChange:
    attr: str  # as written, tidied: "Block gain", "One-Two damage"
    old: str
    new: str


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", _FILLER.sub(" ", text)).strip(" -'/,").lower()


def value_changes(text: str) -> list[ValueChange]:
    found = []
    for line in plain(text).split("\n"):
        # Quoted card text belongs to a rework, where "4(6) to 5" is prose, not a change.
        line = re.sub(r"[“\"][^”\"]*[”\"]", " ", line)
        head = ""
        if ":" in line:
            head, line = line.split(":", 1)
        for clause in re.split(r"(?<=[.;,])\s+|\band\b", line):
            for match in _CHANGE.finditer(clause):
                old, new = (re.sub(r"\s+", "", match[k]) for k in ("old", "new"))
                attr = _tidy(match["attr"])
                if re.fullmatch(_RARITY, old):
                    attr = "rarity"
                if not attr:
                    attr = _tidy(re.sub(r"^\W*(Buffed|Nerfed|Changed|Reworked)\b.*", "", head))
                if old != new:
                    found.append(ValueChange(attr, old, new))
    before, after = card_texts(text)
    known, was = {attribute_of(v.attr) for v in found}, stated_values(before)
    return found + [
        ValueChange(attr, was[attr], value)
        for attr, value in stated_values(after).items()
        if attr in was and was[attr] != value and attr not in known
    ]


def card_texts(text: str) -> tuple[str, str]:
    """The old and new wording of a card in a rework. Either is empty when it is not given."""
    text = plain(text)
    lines = {m[1]: m[2] for m in re.finditer(r"^\W*(Old|New): (.+)$", text, re.M)}
    if "New" in lines:
        return lines.get("Old", ""), lines["New"]
    parts = re.split(r"(?<=[\"”])\s*(?:→|->|=>)\s*", text, maxsplit=1)
    if len(parts) == 2 and re.search(r"[\"“]", parts[1]):
        return parts[0].split(":", 1)[-1], parts[1]
    return "", text.split(":", 1)[-1] if re.search(r"[\"“]", text) else ""


def stated_values(card_text: str) -> dict[str, str]:
    """Rarity, cost and plain amounts in a card's text: "Deal 24(30) damage to ALL enemies."

    Amounts that depend on something ("for each", "4 times", "whenever") are left out, since the
    number alone would say something else.
    """
    found: dict[str, list[str]] = {}
    for match in re.finditer(r"(?:^|[-:] |from )\s*(Common|Uncommon|Rare|Basic)(?= -)", card_text):
        found.setdefault("rarity", []).append(match[1])
    for match in re.finditer(r"- (?:Cost )?(\d+(?:\(\d+\))?)(?= -)", card_text):
        found.setdefault("cost", []).append(match[1])
    for match in _AMOUNT.finditer(card_text):
        if not _DEPENDS.search(match[3]):
            found.setdefault(match[2].lower(), []).append(match[1])
    return {attr: values[0] for attr, values in found.items() if len(values) == 1}


def attribute_of(attr: str) -> str | None:
    """The general stat a written attribute refers to, so "Block gain" matches "Block"."""
    return next((name for name, pat in ATTRIBUTES.items() if re.search(pat, attr, re.I)), None)
