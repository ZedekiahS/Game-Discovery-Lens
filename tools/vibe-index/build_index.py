"""Turn embedded reviews into catalog/vibe-index.json, the only file the app needs.

For each game: a gameplay profile, how many reviews call it dark, cozy, hard or easy, which other
games its reviews mention, what they talk about, and a few short quotes.
"""

import argparse
import base64
import json
import re
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from itertools import chain, repeat
from pathlib import Path

import numpy as np

from embedder import Embedder
from names import EVERYDAY, TitleIndex, title_forms

from app.services.reviews import clean
from app.services.reviews.titles import plain_title

HERE = Path(__file__).parent
DATA = HERE / "data"
CATALOG = HERE.parents[1] / "catalog"

POLE_SHARE = 0.05  # the 5% of sentences closest to a pole count as "about" it
GAMEPLAY_SHARE = 0.3  # the 30% of a game's sentences that sound most like a gameplay description
GAMEPLAY = (
    "In this game you explore, build, craft, fight and collect resources.",
    "The core gameplay loop is about managing your time, upgrading and progressing.",
    "You play as a character who must complete quests and unlock new areas.",
    "It is a mix of genres, similar to other games of this type.",
    "The mechanics include combat, puzzles, farming, cards, building or exploration.",
)
MIN_REVIEWS = 80
MIN_MENTIONS = 3
QUOTED_MENTIONS = 12  # games per game for which a comparison is quoted
CONCEPTS_PER_GAME = 12
CHUNK = 20_000
QUOTE_CHARS = (35, 200)


def unit(vector: np.ndarray) -> np.ndarray:
    return vector / np.linalg.norm(vector, axis=-1, keepdims=True)


def encode_vector(vector: np.ndarray) -> str:
    """Eight bits per dimension: directions change by well under one percent, size drops to a quarter."""
    return base64.b64encode(np.round(vector / np.abs(vector).max() * 127).astype(np.int8).tobytes()).decode()


def load_games(keys: list[dict]) -> tuple[list[dict], list[dict], np.ndarray]:
    """Games with enough usable reviews, all their sentences, and one vector per sentence."""
    games, rows, vectors = [], [], []
    for game in keys:
        stem = DATA / "embedded" / str(game["appId"])
        if not stem.with_suffix(".npy").exists():
            continue
        saved = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
        if saved["dropped"].get("kept", 0) < MIN_REVIEWS:
            print(f"skipped {game['name']}: {saved['dropped'].get('kept', 0)} usable reviews")
            continue
        rows += [{**row, "game": len(games)} for row in saved["rows"]]
        vectors.append(np.load(stem.with_suffix(".npy")).astype(np.float32))
        games.append({**game, "dropped": saved["dropped"]})
    return games, rows, np.concatenate(vectors)


class Corpus:
    def __init__(self, games: list[dict], rows: list[dict], vectors: np.ndarray) -> None:
        self.games, self.rows, self.vectors = games, rows, vectors
        self.game = np.array([row["game"] for row in rows])
        _, first, self.review = np.unique([row["review"] for row in rows], return_index=True, return_inverse=True)
        self.review_game = self.game[first]
        self.reviews = np.bincount(self.review_game, minlength=len(games))
        self.sentences_of = [np.flatnonzero(self.game == index) for index in range(len(games))]
        self.plain = np.array([not clean.negated(row["text"]) for row in rows])
        self.quotable = np.array([
            QUOTE_CHARS[0] <= len(row["text"]) <= QUOTE_CHARS[1] and clean.quotable(row["text"]) for row in rows
        ])

    def count_reviews(self, marked: np.ndarray) -> np.ndarray:
        """How many of each game's reviews have at least one marked sentence."""
        return np.bincount(self.review_game[np.unique(self.review[marked])], minlength=len(self.games))

    def best(self, candidates: np.ndarray, score: Callable[[np.ndarray], np.ndarray]) -> str | None:
        """The quotable sentence with the highest score. Only the candidates are scored."""
        candidates = candidates[self.quotable[candidates]]
        return clean.quote(self.rows[candidates[np.argmax(score(candidates))]]["text"]) if len(candidates) else None

    def closeness_to(self, vector: np.ndarray) -> Callable[[np.ndarray], np.ndarray]:
        return lambda candidates: self.vectors[candidates] @ vector


def scan(texts: list[str], titles: TitleIndex, patterns: list[re.Pattern]) -> tuple[list[set[int]], np.ndarray]:
    """Which games and which concepts each sentence names."""
    return [titles.find(text) for text in texts], np.array([[bool(pattern.search(text)) for pattern in patterns] for text in texts])


def titles_for(game: dict, aliases: dict[str, list[str]]) -> tuple[list[str], list[str]]:
    """What people may type for a game, and which of those need "like" or 像 right before them."""
    names = {" ".join(re.sub(r"[™®©]", "", name).replace("’", "'").split()).lower()
             for name in (game["name"], plain_title(game["name"]), *aliases.get(game["name"], []))}
    names |= {" ".join(form) for form in title_forms(game["name"])}
    if chinese := game.get("nameZh"):
        names.add(" ".join(chinese.lower().split()))
    anchored = {name for name in names
                if name in EVERYDAY or (name.isascii() and len(name) <= 4) or (not name.isascii() and len(name) <= 2)}
    return sorted(names), sorted(anchored)


def clean_chinese_name(game: dict) -> str | None:
    """Steam's Chinese titles often repeat the English one or wrap it in 《》."""
    name = " ".join(re.sub(r"[™®©《》]", "", game.get("nameZh", "")).split())
    name = re.sub(r"\(.*?\)|（.*?）", "", name)
    pieces = [piece.strip() for piece in re.split(r"\s+[-–—/]\s+|(?<=[\u3400-\u9fff])\s+(?=[A-Za-z(])|(?<=[A-Za-z)])\s+(?=[\u3400-\u9fff])", name)]
    pieces = [piece for piece in pieces if re.search(r"[\u3400-\u9fff]", piece)]
    return pieces[0] if pieces else None


def short_chinese_names(titles: dict[int, set[str]]) -> dict[int, str]:
    """巫师3 for 巫师3：狂猎, but no short form for a series: 生化危机 also starts other games' titles."""
    short = {}
    for app, own in titles.items():
        for title in own:
            start = re.split(r"[：:]", title)[0].strip()
            others = (other for key, names in titles.items() if key != app for other in names)
            if start != title and len(start) >= 3 and not start.isascii() and not any(other.startswith(start) for other in others):
                short[app] = start
    return short


def build(games: list[dict], rows: list[dict], vectors: np.ndarray, embedder: Embedder, fetched_on: str) -> dict:
    corpus = Corpus(games, rows, vectors)
    index_of = {game["appId"]: position for position, game in enumerate(games)}
    axes = json.loads((HERE / "axes.json").read_text(encoding="utf-8"))
    concepts = json.loads((HERE / "concepts.json").read_text(encoding="utf-8"))
    aliases = json.loads((HERE / "aliases.json").read_text(encoding="utf-8"))
    for name, words in json.loads((CATALOG / "search-vocabulary.json").read_text(encoding="utf-8"))["titleAliases"].items():
        aliases[name] = list(dict.fromkeys(words + aliases.get(name, [])))

    # Profiles only use gameplay sentences, because reviews are full of personal stories.
    gameplay = vectors @ unit(embedder.encode(list(GAMEPLAY)).mean(axis=0))
    gameplay_of = [own[np.argsort(-gameplay[own])[:max(1, round(GAMEPLAY_SHARE * len(own)))]] for own in corpus.sentences_of]
    centroids = np.stack([vectors[own].mean(axis=0) for own in gameplay_of])
    profiles = centroids - centroids.mean(axis=0)

    lines, counts, tone, about = {}, {}, {}, {}
    for axis, spec in axes.items():
        poles = [unit(embedder.encode(spec[side]).mean(axis=0)) for side in ("positive", "negative")]
        lines[axis] = poles[0] - poles[1]
        closeness = [vectors @ pole for pole in poles]
        for side, sign in ((0, "+"), (1, "-")):
            near, far = closeness[side], closeness[1 - side]
            marked = (near >= np.quantile(near, 1 - POLE_SHARE)) & (near > far) & corpus.plain
            about[axis + sign], tone[axis + sign] = marked, 2 * near - far
            counts[axis + sign] = corpus.count_reviews(marked)

    titles = TitleIndex({game["appId"]: (game["name"], aliases.get(game["name"], [])) for game in games})
    patterns = [re.compile(rf"\b(?:{spec[2]})\b", re.IGNORECASE) for spec in concepts.values()]
    texts = [row["text"] for row in rows]
    chunks = [texts[start:start + CHUNK] for start in range(0, len(texts), CHUNK)]
    with ProcessPoolExecutor() as pool:
        scans = list(pool.map(scan, chunks, repeat(titles), repeat(patterns)))
    mentioned: dict[int, dict[int, list[int]]] = {}
    for position, apps in enumerate(chain.from_iterable(named for named, _ in scans)):
        for app in apps:
            if index_of[app] != rows[position]["game"]:
                mentioned.setdefault(rows[position]["game"], {}).setdefault(app, []).append(position)
    raised = np.concatenate([marks for _, marks in scans])
    concept_counts = np.stack([corpus.count_reviews(column) for column in raised.T], axis=1)
    concept_share = concept_counts / corpus.reviews[:, None]
    typical = np.median(concept_share, axis=0) + 0.02
    # A concept describes a game when many reviews raise it and clearly more than for other games.
    strength = np.where((concept_share >= 0.04) & (concept_share >= 1.3 * typical),
                        concept_share * np.log(np.maximum(concept_share, 1e-9) / typical), 0)

    chinese_names = {game["appId"]: next((word for word in aliases.get(game["name"], []) if not word.isascii()), None)
                     or clean_chinese_name(game) for game in games}
    short_names = short_chinese_names({
        game["appId"]: {word.lower() for word in (*aliases.get(game["name"], []), chinese_names[game["appId"]]) if word and not word.isascii()}
        for game in games})

    records = []
    for position, game in enumerate(games):
        own = corpus.sentences_of[position]
        found = mentioned.get(position, {})
        mentions = {app: len({corpus.review[row] for row in rows_}) for app, rows_ in found.items()}
        mentions = {app: count for app, count in sorted(mentions.items(), key=lambda entry: (-entry[1], entry[0]))
                    if count >= MIN_MENTIONS}
        quotes = {pole: text for pole in tone
                  if (text := corpus.best(own[about[pole][own]], tone[pole].__getitem__))}
        if text := corpus.best(gameplay_of[position], corpus.closeness_to(profiles[position])):
            quotes["gameplay"] = text
        compared = {}
        for app in list(mentions)[:QUOTED_MENTIONS]:
            name = plain_title(games[index_of[app]]["name"])
            asked = embedder.encode([f"This game is like {name}. If you enjoyed {name}, you will like it."])[0]
            candidates = np.array(found[app])
            candidates = candidates[corpus.plain[candidates]]
            options = {"any": corpus.best(candidates, corpus.closeness_to(asked))}
            for pole in tone:
                options[pole] = corpus.best(candidates[about[pole][candidates]], tone[pole].__getitem__)
            if options := {kind: text for kind, text in options.items() if text}:
                compared[str(app)] = options
        names, anchored = titles_for(game, aliases)
        chinese = chinese_names[game["appId"]]
        extra = {word.lower() for word in (chinese, short_names.get(game["appId"])) if word}
        records.append({
            "appId": game["appId"], "name": plain_title(game["name"]),
            **({"nameZh": chinese} if chinese else {}),
            "titles": sorted({*names, *extra}),
            **({"anchored": anchored} if anchored else {}),
            "reviews": int(corpus.reviews[position]), "profile": encode_vector(profiles[position]),
            "counts": {axis: [int(counts[axis + sign][position]) for sign in "+-"] for axis in axes},
            "concepts": [key for value, key in sorted(zip(-strength[position], concepts)) if value < 0][:CONCEPTS_PER_GAME],
            "mentions": {str(app): count for app, count in mentions.items()},
            "quotes": quotes, "compared": compared,
        })
    return {
        "source": {"provider": "Steam", "language": "en", "games": len(games), "reviews": int(corpus.reviews.sum()),
                   "fetchedOn": fetched_on},
        "axes": {axis: encode_vector(line) for axis, line in lines.items()},
        "concepts": {key: {"en": spec[0], "zh": spec[1]} for key, spec in concepts.items()},
        "games": records,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=CATALOG / "vibe-index.json")
    parser.add_argument("--references", type=Path, default=CATALOG / "vibe-references.json")
    args = parser.parse_args()
    fetched_on = (DATA / "fetched_on.txt").read_text(encoding="utf-8").strip()
    games, rows, vectors = load_games(json.loads((HERE / "games.json").read_text(encoding="utf-8")))
    index = build(games, rows, vectors, Embedder(), fetched_on)
    header = {key: value for key, value in index.items() if key != "games"}
    # One game per line keeps a rebuilt file readable in a diff.
    lines = ",\n".join(json.dumps(game, ensure_ascii=False, separators=(",", ":")) for game in index["games"])
    args.output.write_text(json.dumps(header, ensure_ascii=False)[:-1] + f', "games": [\n{lines}\n]}}\n', encoding="utf-8")
    # The few names the interface needs before it loads the index: catalog games that have an entry.
    catalog = {record["artwork"]["appId"]: record["name"] for record in json.loads((CATALOG / "demo-catalog.json").read_text(encoding="utf-8"))}
    known = {catalog[game["appId"]]: {key: game.get(key) for key in ("name", "nameZh")} for game in index["games"] if game["appId"] in catalog}
    args.references.write_text(json.dumps(dict(sorted(known.items())), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(games)} games, {len(rows)} sentences, {args.output.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
