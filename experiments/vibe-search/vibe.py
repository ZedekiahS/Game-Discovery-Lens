"""Find games "like X, but more Y" from what players write in Steam reviews.

    python vibe.py build
    python vibe.py search "像星露谷,但更阴暗一点"
"""

import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import clean

HERE = Path(__file__).parent
DATA = HERE / "data"
POLE_SHARE = 0.05  # the 5% of sentences closest to a pole count as "about" it
SIGNIFICANT = 1.64  # z-score a difference in review shares must reach (95%, one-sided)
GAMEPLAY_SHARE = 0.3  # the 30% of a game's sentences that sound most like a gameplay description
GAMEPLAY = (
    "In this game you explore, build, craft, fight and collect resources.",
    "The core gameplay loop is about managing your time, upgrading and progressing.",
    "You play as a character who must complete quests and unlock new areas.",
    "It is a mix of genres, similar to other games of this type.",
    "The mechanics include combat, puzzles, farming, cards, building or exploration.",
)


def load(name: str) -> dict:
    return json.loads((HERE / name).read_text(encoding="utf-8"))


# --- query -----------------------------------------------------------------


@dataclass
class Query:
    reference: str
    axis: str | None = None
    direction: int = 0


def parse_query(text: str, games: dict, axes: dict) -> Query:
    """Split "像星露谷,但更阴暗一点" into a reference game and a direction."""
    lowered = text.lower()
    names = [(name.lower(), key) for key, (_, title, aliases) in games.items() for name in (title, *aliases)]
    matches = [(len(name), name, key) for name, key in names if name in lowered]
    if not matches:
        raise ValueError("no known game in the query")
    _, name, reference = max(matches)
    rest = lowered.replace(name, " ")
    words = [
        (len(word), axis, sign)
        for axis, spec in axes.items()
        for sign, key in ((1, "more"), (-1, "less"))
        for word in spec[key]
        if (re.search(rf"\b{word}\b", rest) if word.isascii() else word in rest)
    ]
    if not words:
        return Query(reference)
    _, axis, direction = max(words)
    return Query(reference, axis, direction)


# --- index -----------------------------------------------------------------


def build_index() -> None:
    from embedder import Embedder

    games = load("games.json")
    rows, texts, dropped = [], [], Counter()
    for game_index, (key, (_, title, _)) in enumerate(games.items()):
        path = DATA / "raw" / f"{key}.json"
        if not path.exists():
            print(f"no reviews for {key}")
            continue
        own_title = re.compile(re.escape(title), re.IGNORECASE)
        seen = set()
        for review in json.loads(path.read_text(encoding="utf-8")):
            text = clean.plain(review["review"] or "")
            reason = clean.reject_reason(text)
            if reason is None and text in seen:
                reason = "duplicate"
            if reason:
                dropped[reason] += 1
                continue
            seen.add(text)
            dropped["kept"] += 1
            for sentence in clean.sentences(text):
                rows.append({"game": game_index, "review": review["recommendationid"],
                             "positive": review["voted_up"], "text": sentence})
                # A title such as "Darkest Dungeon" must not make a game look dark by itself.
                texts.append(own_title.sub("this game", sentence))
    vectors = Embedder().encode(texts)
    np.savez(DATA / "index.npz", vectors=vectors, game=np.array([row["game"] for row in rows]))
    (DATA / "sentences.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    (DATA / "clean_stats.json").write_text(json.dumps(dropped), encoding="utf-8")
    print(f"{len(rows)} sentences; reviews: {dict(dropped)}")


class Index:
    def __init__(self, vectors: np.ndarray, rows: list[dict], embedder) -> None:
        self.games, self.axes = load("games.json"), load("axes.json")
        self.keys = list(self.games)
        self.vectors, self.rows, self.embedder = vectors, rows, embedder
        self.game = np.array([row["game"] for row in rows])
        self.sentences_of = [np.flatnonzero(self.game == index) for index in range(len(self.keys))]
        # Reviews are numbered so that shares can be counted without Python loops.
        _, first, self.review = np.unique([row["review"] for row in rows], return_index=True, return_inverse=True)
        self.review_game = self.game[first]
        self.mention_cache: dict[str, np.ndarray] = {}
        # Reviews are full of personal stories, so a game's profile only uses gameplay sentences.
        gameplay = vectors @ unit(embedder.encode(list(GAMEPLAY)).mean(axis=0))
        self.gameplay_of = [
            own[np.argsort(-gameplay[own])[: max(1, round(GAMEPLAY_SHARE * len(own)))]] for own in self.sentences_of
        ]
        centroids = np.stack([vectors[own].mean(axis=0) for own in self.gameplay_of])
        self.profiles = centroids - centroids.mean(axis=0)
        self.plain = np.array([not clean.negated(row["text"]) for row in rows])
        self.poles, self.shares = {}, {}
        for axis, spec in self.axes.items():
            self._score_axis(axis, spec)

    @classmethod
    def open(cls) -> "Index":
        from embedder import Embedder

        rows = json.loads((DATA / "sentences.json").read_text(encoding="utf-8"))
        return cls(np.load(DATA / "index.npz")["vectors"], rows, Embedder())

    def _score_axis(self, axis: str, spec: dict) -> None:
        """For each pole, the share of a game's reviews that talk about it."""
        poles = [unit(self.embedder.encode(spec[side]).mean(axis=0)) for side in ("positive", "negative")]
        closeness = [self.vectors @ pole for pole in poles]
        shares = []
        for own, other in ((0, 1), (1, 0)):
            limit = np.quantile(closeness[own], 1 - POLE_SHARE)
            about = (closeness[own] >= limit) & (closeness[own] > closeness[other]) & self.plain
            shares.append(self._review_share(about))
        self.poles[axis] = (poles, closeness)
        self.shares[axis] = shares

    def _review_share(self, marked: np.ndarray) -> np.ndarray:
        """Share of each game's reviews with at least one marked sentence."""
        count = len(self.keys)
        with_mark = np.bincount(self.review_game[np.unique(self.review[marked])], minlength=count)
        return with_mark / np.bincount(self.review_game, minlength=count)

    def _mentions(self, key: str) -> np.ndarray:
        """Which sentences name a game. Players compare games to each other all the time."""
        if key in self.mention_cache:
            return self.mention_cache[key]
        _, title, aliases = self.games[key]
        names = "|".join(re.escape(name) for name in (title, *aliases) if name.isascii())
        pattern = re.compile(rf"\b(?:{names})\b", re.IGNORECASE)
        self.mention_cache[key] = np.array([bool(pattern.search(row["text"])) for row in self.rows])
        return self.mention_cache[key]

    def similarity(self, reference: int, axis: str | None = None) -> np.ndarray:
        """Cosine between gameplay profiles, with the direction of the axis removed when one is given."""
        profiles = self.profiles
        if axis:
            poles, _ = self.poles[axis]
            line = unit(poles[0] - poles[1])
            profiles = profiles - np.outer(profiles @ line, line)
        profiles = profiles / np.linalg.norm(profiles, axis=1, keepdims=True)
        return profiles @ profiles[reference]

    # --- three ways to rank -------------------------------------------------

    def rank_similar(self, query: Query) -> list[tuple[str, float]]:
        """A: ignore the adjective and return the most similar games."""
        return self._ordered(self.similarity(self.keys.index(query.reference)), query)

    def rank_text(self, query: Query, top: int = 5) -> list[tuple[str, float]]:
        """B: plain vector search with the whole request, averaging each game's best sentences."""
        words = {("dark", 1): "darker", ("dark", -1): "cozier", ("hard", 1): "harder", ("hard", -1): "easier"}
        title = self.games[query.reference][1]
        text = f"A game like {title}, but {words[(query.axis, query.direction)]}."
        closeness = self.vectors @ self.embedder.encode([text])[0]
        scores = np.array([np.sort(closeness[own])[-top:].mean() for own in self.sentences_of])
        return self._ordered(scores, query)

    def shift(self, query: Query) -> np.ndarray:
        """How much further each game is in the wanted direction than the reference (log scale).

        "Darker" needs more reviews that call the game dark: losing cozy ones is not enough.
        "Cozier" is also met by losing darkness, so both poles count. A gap that sampling noise
        could explain, such as 5% against 3% of 400 reviews, is not a gap: those games get -inf.
        """
        reference = self.keys.index(query.reference)
        size = np.bincount(self.review_game, minlength=len(self.keys))
        gaps, real = [], []
        for share in self.shares[query.axis]:
            error = np.sqrt((share * (1 - share) / size) + (share * (1 - share) / size)[reference])
            gaps.append(np.log(share + 0.03) - np.log(share[reference] + 0.03))
            real.append((share - share[reference]) / np.maximum(error, 1e-9))
        if query.direction > 0:
            return np.where(real[0] > SIGNIFICANT, gaps[0], -np.inf)
        moved = (real[1] > SIGNIFICANT) | (real[0] < -SIGNIFICANT)
        gap = (gaps[1] - gaps[0]) / 2
        return np.where(moved & (gap > 0), gap, -np.inf)

    def rank_directed(self, query: Query, weight: float = 0.25, mention_weight: float = 0.5,
                      cap: float = 1.0) -> list[tuple[str, float]]:
        """C: similar gameplay, often compared to the reference, and further in the wanted direction."""
        reference = self.keys.index(query.reference)
        mentioned = np.sqrt(self._review_share(self._mentions(query.reference)))
        scores = self.similarity(reference, query.axis) + mention_weight * mentioned
        if query.axis:
            # "A bit darker" should not reward the darkest game most, so the gain is capped.
            scores = scores + weight * np.clip(self.shift(query), None, cap)
        return self._ordered(scores, query)

    def _ordered(self, scores: np.ndarray, query: Query) -> list[tuple[str, float]]:
        order = np.argsort(-scores)
        return [(self.keys[i], float(scores[i])) for i in order
                if self.keys[i] != query.reference and np.isfinite(scores[i])]

    # --- reasons ------------------------------------------------------------

    def evidence(self, query: Query, key: str) -> dict:
        """Review sentences that back a result: comparisons, shared gameplay, and the difference."""
        reference, index = self.keys.index(query.reference), self.keys.index(key)
        own, gameplay = self.sentences_of[index], self.gameplay_of[index]
        compared = own[self._mentions(query.reference)[own]]
        both = unit(self.profiles[reference]) + unit(self.profiles[index])
        found = {"shared": self._quote(gameplay, self.vectors[gameplay] @ both)}
        if query.axis:
            _, closeness = self.poles[query.axis]
            wanted, opposite = closeness if query.direction > 0 else closeness[::-1]
            tone = 2 * wanted - opposite
            for kind, pool in (("shift", own), ("compared", compared)):
                pool = pool[self.plain[pool]]
                found[kind] = self._quote(pool, tone[pool])
            share = self.shares[query.axis][0 if query.direction > 0 else 1]
            found["share"] = {"result": round(100 * share[index]), "reference": round(100 * share[reference])}
        return found

    def _quote(self, own: np.ndarray, scores: np.ndarray, count: int = 2) -> list[dict]:
        quotes, reviews = [], set()
        for row in own[np.argsort(-scores)]:
            if self.rows[row]["review"] not in reviews and clean.quotable(self.rows[row]["text"]):
                reviews.add(self.rows[row]["review"])
                quotes.append(self.rows[row])
            if len(quotes) == count:
                break
        return quotes


def unit(vector: np.ndarray) -> np.ndarray:
    return vector / np.linalg.norm(vector)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build")
    search = commands.add_parser("search")
    search.add_argument("text")
    search.add_argument("--top", type=int, default=5)
    args = parser.parse_args()
    if args.command == "build":
        return build_index()

    index = Index.open()
    query = parse_query(args.text, index.games, index.axes)
    print(query)
    for name, ranking in (("A similar only", index.rank_similar(query)),
                          ("B plain vector search", index.rank_text(query) if query.axis else []),
                          ("C similar + direction", index.rank_directed(query))):
        print(f"\n{name}: " + " > ".join(index.games[key][1] for key, _ in ranking[: args.top]))
    for key, score in index.rank_directed(query)[: args.top]:
        found = index.evidence(query, key)
        print(f"\n{index.games[key][1]}  {score:.2f}  % of reviews: {found.get('share')}")
        for kind in ("compared", "shared", "shift"):
            for quote in found.get(kind, []):
                print(f"  {kind}: {quote['text']}")


if __name__ == "__main__":
    main()
