"""Game titles as reviewers write them."""

import re

MARKS = re.compile(r"[™®©]")
EDITION = re.compile(
    r"\s*(?:[-–—:(]\s*)?\b(?:definitive|complete|enhanced|game of the year|goty|emperor|anniversary|legendary|ultimate|"
    r"special|juggernaut|gold|legacy|deluxe|remastered|reloaded|early access|steam)\b.*$", re.IGNORECASE)


def plain_title(name: str) -> str:
    return re.sub(r"\s+", " ", MARKS.sub("", name).replace("’", "'")).strip()


def own_title_pattern(name: str) -> re.Pattern:
    """Matches a game's title and its short form, so "Darkest Dungeon" does not read as a dark game."""
    title = plain_title(name)
    forms = {title, EDITION.sub("", title), re.split(r"[:–—]| - ", title)[0].strip()}
    forms |= {re.sub(r"\s+(?:\d+|[IVX]+)$", "", form) for form in forms}
    ordered = sorted((form for form in forms if len(form) > 2), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(re.escape(form) for form in ordered) + r")\b", re.IGNORECASE)
