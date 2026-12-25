"""Find games "like X, but darker" from what players write in Steam reviews.

Everything a query needs is in catalog/vibe-index.json, which tools/vibe-index builds offline from
the reviews. The browser demo runs the same rules in frontend/src/lib/vibeSearch.ts, and
tests/fixtures/vibe-search.json holds both to the same answers.
"""

from __future__ import annotations

import base64
import json
import math
import re
from array import array
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from operator import mul
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[3] / "catalog"

RESULT_LIMIT = 5
SHARED_LIMIT = 4
SUGGESTION_LIMIT = 3
# How much of its spelling a mistyped name has to share with a title.
CLOSE_TITLE = 0.5
DIRECTION_WEIGHT = 0.25
MENTION_WEIGHT = 0.5
CONCEPT_WEIGHT = 0.35
# Games below this are not alike enough to show, even when they are the only darker ones.
CLOSE_ENOUGH = 0.3
# "A bit darker" should not reward the darkest game most, so the gain is capped.
DIRECTION_CAP = 1.0
# z-score a difference in review shares must reach: 5% against 3% of 400 reviews can be chance.
SIGNIFICANT = 1.64
# Keeps shares close to zero from looking like huge differences on the log scale.
SHARE_OFFSET = 0.03

SEPARATORS = re.compile(r"[\s,，.。、!！?？;；:：\"“”'‘’()（）《》\-—~…]+")
CJK = re.compile(r"[\u3400-\u9fff]")


@dataclass(frozen=True)
class Direction:
    axis: str
    sign: int


@dataclass(frozen=True)
class VibeQuery:
    reference: int | None
    direction: Direction | None = None
    unrecognized: str | None = None


@dataclass
class VibeGame:
    app_id: int
    name: str
    name_zh: str | None
    reviews: int
    profile: array
    counts: dict[str, tuple[int, int]]
    concepts: list[str]
    mentions: dict[int, int]
    quotes: dict[str, str]
    compared: dict[int, dict[str, str]]
    norm: float = 0.0
    along: dict[str, float] = field(default_factory=dict)
    concept_weight: float = 0.0


class VibeIndex:
    def __init__(self, data: dict, vocabulary: dict) -> None:
        self.source = data["source"]
        self.concepts = data["concepts"]
        self.vocabulary = vocabulary
        self.lines = {axis: decode_vector(line) for axis, line in data["axes"].items()}
        self.games: dict[int, VibeGame] = {}
        self.titles: list[tuple[str, int, bool]] = []
        for record in data["games"]:
            game = VibeGame(
                app_id=record["appId"], name=record["name"], name_zh=record.get("nameZh"), reviews=record["reviews"],
                profile=decode_vector(record["profile"]),
                counts={axis: tuple(pair) for axis, pair in record["counts"].items()},
                concepts=record["concepts"], mentions={int(app): count for app, count in record["mentions"].items()},
                quotes=record["quotes"], compared={int(app): quotes for app, quotes in record["compared"].items()},
            )
            game.norm = dot(game.profile, game.profile)
            game.along = {axis: dot(game.profile, line) / math.sqrt(dot(line, line)) for axis, line in self.lines.items()}
            self.games[game.app_id] = game
            anchored = set(record.get("anchored", []))
            self.titles += [(title, game.app_id, title in anchored) for title in record["titles"]]
        carriers = Counter(concept for game in self.games.values() for concept in game.concepts)
        # Two games that both have fishing are more alike than two that both have a story.
        self.rarity = {concept: math.log(len(self.games) / count) for concept, count in carriers.items()}
        for game in self.games.values():
            game.concept_weight = sum(self.rarity[concept] for concept in game.concepts)
        self.titles.sort(key=lambda title: (-len(title[0]), title[0]))
        self.directions = sorted(
            ((word, axis, sign) for axis, sides in vocabulary["directions"].items()
             for side, sign in (("more", 1), ("less", -1)) for word in sides[side]),
            key=lambda entry: (-len(entry[0]), entry[0]),
        )

    # --- query ---------------------------------------------------------------

    def parse(self, text: str) -> VibeQuery:
        query = normalize(text)
        found = self._find_title(query)
        start, end, reference = found or (0, 0, None)
        rest = f"{query[:start]} {query[end:]}"
        for word in self.vocabulary["literal"]:
            rest = rest.replace(word, " ")
        direction, rest = self._find_direction(rest)
        return VibeQuery(reference, direction, self._leftover(rest))

    def _find_title(self, query: str) -> tuple[int, int, int] | None:
        """The longest known title, preferring one that directly follows "like" or 像."""
        best = None
        for title, app_id, needs_anchor in self.titles:
            start = -1
            while (start := query.find(title, start + 1)) >= 0:
                end = start + len(title)
                if not stands_alone(query, start, end):
                    continue
                anchored = self._after_anchor(query[:start])
                if needs_anchor and not anchored:
                    continue
                if anchored:
                    return start, end, app_id
                best = best or (start, end, app_id)
        return best

    def _after_anchor(self, before: str) -> bool:
        before = SEPARATORS.sub(" ", before).rstrip()
        return before.endswith(tuple(self.vocabulary["anchors"]["zh"])) or bool(
            re.search(r"(?:^|\s)(?:" + "|".join(self.vocabulary["anchors"]["en"]) + r")(?: the| a| an)?$", before))

    def _find_direction(self, text: str) -> tuple[Direction | None, str]:
        matches = []
        for word, axis, sign in self.directions:
            start = -1
            while (start := text.find(word, start + 1)) >= 0:
                if stands_alone(text, start, start + len(word)):
                    matches.append((start, axis, sign, word))
                    # Blank the match so that 难 does not match again inside 困难.
                    text = text[:start] + "\0" * len(word) + text[start + len(word):]
        if not matches:
            return None, text
        start, axis, sign, word = min(matches)
        # Words of another direction are not dropped silently: they come back as unrecognized.
        for other_start, other_axis, _, other in matches:
            if other_axis != axis:
                text = text[:other_start] + other + text[other_start + len(other):]
        before = text[:start].rstrip(" \0")
        for negation in self.vocabulary["negations"]["zh"] + self.vocabulary["negations"]["en"]:
            if before.endswith(negation) and stands_alone(before, len(before) - len(negation), len(before)):
                return Direction(axis, -sign), before[: -len(negation)] + text[start:]
        return Direction(axis, sign), text

    def _leftover(self, text: str) -> str | None:
        words = []
        for part in SEPARATORS.sub(" ", text.replace("\0", " ")).split():
            if CJK.search(part):
                for word in sorted(self.vocabulary["conversation"]["zh"] + self.vocabulary["anchors"]["zh"], key=len, reverse=True):
                    part = part.replace(word, " ")
                words += part.split()
            elif part not in self.vocabulary["conversation"]["en"] and part not in " ".join(self.vocabulary["anchors"]["en"]).split():
                words.append(part)
        return " ".join(words) or None

    def suggest(self, name: str) -> list[VibeGame]:
        """Games whose title is spelled almost like the name that was not found."""
        asked, scores = spelling(name), {}
        for title, app_id, _ in self.titles:
            parts = spelling(title)
            score = 2 * len(asked & parts) / (len(asked) + len(parts)) if asked and parts else 0
            if score >= CLOSE_TITLE:
                scores[app_id] = max(score, scores.get(app_id, 0))
        closest = sorted(scores, key=lambda app_id: (-scores[app_id], app_id))[:SUGGESTION_LIMIT]
        return [self.games[app_id] for app_id in closest]

    # --- ranking -------------------------------------------------------------

    def similarity(self, first: VibeGame, second: VibeGame, axis: str | None) -> float:
        """Cosine of the gameplay profiles, without the part that lies along the asked direction."""
        a, b = (first.along[axis], second.along[axis]) if axis else (0.0, 0.0)
        return (dot(first.profile, second.profile) - a * b) / math.sqrt((first.norm - a * a) * (second.norm - b * b))

    def overlap(self, first: VibeGame, second: VibeGame) -> float:
        """How much two games have in common, from 0 to 1, by the rarity of the concepts they share."""
        shared = sum(self.rarity[concept] for concept in first.concepts if concept in second.concepts)
        return shared / math.sqrt(first.concept_weight * second.concept_weight) if shared else 0.0

    def closeness(self, game: VibeGame, reference: VibeGame, axis: str | None) -> float:
        return (self.similarity(game, reference, axis) + CONCEPT_WEIGHT * self.overlap(game, reference)
                + MENTION_WEIGHT * math.sqrt(game.mentions.get(reference.app_id, 0) / game.reviews))

    def shift(self, game: VibeGame, reference: VibeGame, direction: Direction) -> float | None:
        """How much further a game is in the asked direction, or None when it is not clearly further."""
        gaps, scores = [], []
        for side in (0, 1):
            share, base = (g.counts[direction.axis][side] / g.reviews for g in (game, reference))
            error = math.sqrt(share * (1 - share) / game.reviews + base * (1 - base) / reference.reviews)
            gaps.append(math.log(share + SHARE_OFFSET) - math.log(base + SHARE_OFFSET))
            scores.append((share - base) / error if error else 0.0)
        if direction.sign > 0:
            # Darker needs more reviews that call the game dark: losing cozy ones is not enough.
            return gaps[0] if scores[0] > SIGNIFICANT else None
        # Cozier is also met by losing darkness, so both sides count.
        gap = (gaps[1] - gaps[0]) / 2
        return gap if gap > 0 and (scores[1] > SIGNIFICANT or scores[0] < -SIGNIFICANT) else None

    def rank(self, query: VibeQuery) -> list[tuple[VibeGame, float]]:
        reference = self.games[query.reference]
        ranked = []
        for game in self.games.values():
            if game is reference:
                continue
            score = self.closeness(game, reference, query.direction.axis if query.direction else None)
            if score < CLOSE_ENOUGH:
                continue
            if query.direction:
                shift = self.shift(game, reference, query.direction)
                if shift is None:
                    continue
                score += DIRECTION_WEIGHT * min(shift, DIRECTION_CAP)
            ranked.append((game, score))
        ranked.sort(key=lambda entry: (-entry[1], entry[0].app_id))
        return ranked

    # --- answer --------------------------------------------------------------

    def search(self, text: str) -> dict:
        query = self.parse(text)
        reference = self.games.get(query.reference)
        ranked = self.rank(query)[:RESULT_LIMIT] if reference else []
        suggested = self.suggest(query.unrecognized) if query.unrecognized and not reference else []
        return {
            "reference": describe(reference) if reference else None,
            "suggestions": [describe(game) for game in suggested],
            "direction": {"axis": query.direction.axis, "sign": query.direction.sign} if query.direction else None,
            "unrecognized": query.unrecognized,
            "results": [self._explain(game, reference, query.direction) for game, _ in ranked],
            "source": self.source,
        }

    def _explain(self, game: VibeGame, reference: VibeGame, direction: Direction | None) -> dict:
        quotes = []
        pole = f"{direction.axis}{'+' if direction.sign > 0 else '-'}" if direction else None
        compared = game.compared.get(reference.app_id, {})
        if comparison := compared.get(pole) or compared.get("any"):
            quotes.append(comparison)
        if pole in game.quotes and game.quotes[pole] != comparison:
            quotes.append(game.quotes[pole])
        if not quotes and "gameplay" in game.quotes:
            quotes.append(game.quotes["gameplay"])
        share = None
        if direction:
            # A cozier pick can qualify by being less dark, so report the side that moved most.
            side = 0 if direction.sign > 0 else 1
            if direction.sign < 0:
                rise = game.counts[direction.axis][1] / game.reviews - reference.counts[direction.axis][1] / reference.reviews
                fall = reference.counts[direction.axis][0] / reference.reviews - game.counts[direction.axis][0] / game.reviews
                side = 1 if rise >= fall else 0
            share = {"side": "more" if side == 0 else "less",
                     "game": percent(game.counts[direction.axis][side], game.reviews),
                     "reference": percent(reference.counts[direction.axis][side], reference.reviews)}
        shared = [concept for concept in game.concepts if concept in reference.concepts][:SHARED_LIMIT]
        return {**describe(game), "shared": [{"key": key, **self.concepts[key]} for key in shared],
                "share": share, "quotes": quotes}


def describe(game: VibeGame) -> dict:
    return {"appId": game.app_id, "name": game.name, "nameZh": game.name_zh, "reviews": game.reviews}


def percent(count: int, total: int) -> int:
    # Same rounding as Math.round in the browser.
    return math.floor(100 * count / total + 0.5)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[™®©]", "", text).replace("’", "'")).strip().lower()


def spelling(name: str) -> set[str]:
    """Letter pairs, plus single Chinese characters, because those names are only a few long."""
    letters = SEPARATORS.sub("", name)
    return {letters[index:index + 2] for index in range(len(letters) - 1)} | set(CJK.findall(letters))


def stands_alone(text: str, start: int, end: int) -> bool:
    """ASCII words need boundaries, so "portal" is not found inside "portals". Chinese has none."""
    if text[start].isascii() and text[start].isalnum() and start > 0 and text[start - 1].isascii() and text[start - 1].isalnum():
        return False
    return not (text[end - 1].isascii() and text[end - 1].isalnum()
                and end < len(text) and text[end].isascii() and text[end].isalnum())


def decode_vector(value: str) -> array:
    return array("b", base64.b64decode(value))


def dot(first: array, second: array) -> int:
    return sum(map(mul, first, second))


@lru_cache
def get_vibe_index() -> VibeIndex:
    data = json.loads((CATALOG / "vibe-index.json").read_text(encoding="utf-8"))
    vocabulary = json.loads((CATALOG / "vibe-vocabulary.json").read_text(encoding="utf-8"))
    return VibeIndex(data, vocabulary)
