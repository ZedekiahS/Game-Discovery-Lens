"""Find which games a sentence names, and hide a game's own title from the embedding model."""

import re
from collections import Counter

MARKS = re.compile(r"[™®©]")
EDITION = re.compile(
    r"\s*(?:[-–—:(]\s*)?\b(?:definitive|complete|enhanced|game of the year|goty|emperor|anniversary|legendary|ultimate|"
    r"special|juggernaut|gold|legacy|deluxe|remastered|reloaded|early access|steam)\b.*$", re.IGNORECASE)
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7"}
TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
# Titles that are also everyday words only count when written as a name inside a sentence.
EVERYDAY = {
    "rust", "doom", "control", "peak", "raft", "inside", "stray", "rounds", "portal", "the forest", "unpacking", "outlast",
    "among us", "banished", "grounded", "foundation", "spore", "days gone", "forager", "the isle", "riven", "dispatch",
    "viewfinder", "overwatch", "tunic", "soma", "carrion", "raid", "scum", "mad max", "dead space", "limbo", "gris",
    "the long dark", "omori", "big walk", "starbound", "forza", "fishing planet", "arc raiders", "chained together",
}


def plain_title(name: str) -> str:
    return re.sub(r"\s+", " ", MARKS.sub("", name).replace("’", "'")).strip()


def tokens(text: str) -> tuple[str, ...]:
    return tuple(TOKEN.findall(text.lower().replace("’", "'")))


def title_forms(name: str) -> set[tuple[str, ...]]:
    """The full title, the title without its edition, and both with arabic numerals."""
    title = plain_title(name)
    forms = {tokens(title), tokens(EDITION.sub("", title))}
    forms |= {tuple(ROMAN.get(word, word) for word in form) for form in forms}
    return {form for form in forms if form}


class TitleIndex:
    """Assigns each mention to one game, trying longer titles first."""

    def __init__(self, games: dict[int, tuple[str, list[str]]]) -> None:
        self.by_first: dict[str, list[tuple[tuple[str, ...], int]]] = {}
        # "The Witcher 3: Wild Hunt" is usually called "The Witcher 3", but "Total War" is not one game.
        prefixes = {app: tokens(plain_title(name).split(":")[0]) for app, (name, _) in games.items() if ":" in name}
        shared = Counter(prefixes.values())
        starts = Counter(form[:size] for name, _ in games.values() for form in title_forms(name)
                         for size in range(1, len(form) + 1))
        for app, (name, aliases) in games.items():
            forms = title_forms(name) | {tokens(alias) for alias in aliases if alias.isascii()}
            prefix = prefixes.get(app)
            if prefix and shared[prefix] == 1 and len(prefix) > 1 and starts[prefix] <= 3:
                forms.add(prefix)
                forms.add(tuple(ROMAN.get(word, word) for word in prefix))
            for form in forms:
                self.by_first.setdefault(form[0], []).append((form, app))
        for options in self.by_first.values():
            options.sort(key=lambda option: -len(option[0]))

    def find(self, sentence: str) -> set[int]:
        text = sentence.replace("’", "'")
        spans = [(match.group(), match.start()) for match in TOKEN.finditer(text.lower())]
        words = [word for word, _ in spans]
        found, position = set(), 0
        while position < len(words):
            for form, app in self.by_first.get(words[position], ()):
                if tuple(words[position:position + len(form)]) == form and self._is_name(form, text, spans, position):
                    found.add(app)
                    position += len(form) - 1
                    break
            position += 1
        return found

    @staticmethod
    def _is_name(form: tuple[str, ...], text: str, spans: list[tuple[str, int]], position: int) -> bool:
        if " ".join(form) not in EVERYDAY:
            return True
        return position > 0 and text[spans[position][1]].isupper() and not text.isupper()


def own_title_pattern(name: str) -> re.Pattern:
    """Matches a game's title and its short form, so "Darkest Dungeon" does not read as a dark game."""
    title = plain_title(name)
    forms = {title, EDITION.sub("", title), re.split(r"[:–—]| - ", title)[0].strip()}
    forms |= {re.sub(r"\s+(?:\d+|[IVX]+)$", "", form) for form in forms}
    ordered = sorted((form for form in forms if len(form) > 2), key=len, reverse=True)
    return re.compile(r"\b(?:" + "|".join(re.escape(form) for form in ordered) + r")\b", re.IGNORECASE)
