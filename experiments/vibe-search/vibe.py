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
        self.centroids = np.stack([vectors[own].mean(axis=0) for own in self.sentences_of])
        self.common = self.centroids.mean(axis=0)
        self.poles, self.axis_z, self.shares = {}, {}, {}
        for axis, spec in self.axes.items():
            self._score_axis(axis, spec)

    @classmethod
    def open(cls) -> "Index":
        from embedder import Embedder

        rows = json.loads((DATA / "sentences.json").read_text(encoding="utf-8"))
        return cls(np.load(DATA / "index.npz")["vectors"], rows, Embedder())

    def _score_axis(self, axis: str, spec: dict) -> None:
        """Share of a game's reviews that talk about each pole, then a z-scored log ratio."""
        poles = [unit(self.embedder.encode(spec[side]).mean(axis=0)) for side in ("positive", "negative")]
        closeness = [self.vectors @ pole for pole in poles]
        shares = []
        for own, other in ((0, 1), (1, 0)):
            limit = np.quantile(closeness[own], 1 - POLE_SHARE)
            about = (closeness[own] >= limit) & (closeness[own] > closeness[other])
            shares.append([
                len({self.rows[row]["review"] for row in sentences[about[sentences]]})
                / len({self.rows[row]["review"] for row in sentences})
                for sentences in self.sentences_of
            ])
        more, less = np.array(shares)
        ratio = np.log((more + 0.01) / (less + 0.01))
        self.poles[axis] = (poles, closeness)
        self.shares[axis] = (more, less)
        self.axis_z[axis] = (ratio - ratio.mean()) / ratio.std()

    def similarity(self, reference: int, without_axis: str | None = None) -> np.ndarray:
        """Cosine to the reference once what all games share, and optionally the axis, is removed."""
        profiles = self.centroids - self.common
        if without_axis:
            poles, _ = self.poles[without_axis]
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

    def rank_directed(self, query: Query, weight: float = 0.5, cap: float = 1.5) -> list[tuple[str, float]]:
        """C: similar apart from the axis, and further along it than the reference is."""
        reference = self.keys.index(query.reference)
        similar = self.similarity(reference, query.axis)
        others = np.arange(len(self.keys)) != reference
        scores = (similar - similar[others].mean()) / similar[others].std()
        if query.axis:
            shift = query.direction * (self.axis_z[query.axis] - self.axis_z[query.axis][reference])
            # "A bit darker" should not reward the darkest game most, so the gain is capped.
            scores = scores + weight * np.clip(shift, None, cap)
            scores[shift <= 0] = -np.inf
        return self._ordered(scores, query)

    def _ordered(self, scores: np.ndarray, query: Query) -> list[tuple[str, float]]:
        order = np.argsort(-scores)
        return [(self.keys[i], float(scores[i])) for i in order
                if self.keys[i] != query.reference and np.isfinite(scores[i])]

    # --- reasons ------------------------------------------------------------

    def evidence(self, query: Query, key: str) -> dict:
        """Review sentences that back a result: what it shares, and how it differs."""
        reference, own = self.keys.index(query.reference), self.sentences_of[self.keys.index(key)]
        shared_line = unit(self.centroids[reference] - self.common)
        found = {"shared": self._quote(own, self.vectors[own] @ shared_line)}
        if query.axis:
            _, closeness = self.poles[query.axis]
            ahead, behind = closeness if query.direction > 0 else closeness[::-1]
            found["shift"] = self._quote(own, (2 * ahead - behind)[own])
            more, less = self.shares[query.axis]
            index = self.keys.index(key)
            found["share"] = [round(100 * float(side[i])) for side in (more, less) for i in (index, reference)]
        return found

    def _quote(self, own: np.ndarray, scores: np.ndarray, count: int = 2) -> list[dict]:
        quotes, reviews = [], set()
        for row in own[np.argsort(-scores)]:
            if self.rows[row]["review"] not in reviews:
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
        print(f"\n{index.games[key][1]}  {score:.2f}  shares {found.get('share')}")
        for kind in ("shared", "shift"):
            for quote in found.get(kind, []):
                print(f"  {kind}: {quote['text']}")


if __name__ == "__main__":
    main()
