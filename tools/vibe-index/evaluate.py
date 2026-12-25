"""Check the published index in two ways that do not share their weaknesses.

1. Hand-written: queries.json lists the games one person would expect.
2. Steam tags: every game as the reference, asked for all four directions. A result counts when
   players' store tags agree on both halves of the request. The search itself never sees tags.

The code under test is the app's own backend/app/services/vibe_search.py. --tune compares weights
on the hand-written queries and on half of the reference games; the other half is only for the report.
"""

import argparse
import json
import sys
from itertools import product
from pathlib import Path

import numpy as np

from fetch_reviews import fetch_store_items

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from app.services import vibe_search  # noqa: E402
from app.services.vibe_search import Direction, VibeIndex, VibeQuery, get_vibe_index  # noqa: E402

TAGS = HERE / "data" / "store_tags.json"
DARK_TAGS = {4342, 1667, 4604, 3952, 1721, 7432, 3978}  # Dark, Horror, Dark Fantasy, Gothic, ...
COZY_TAGS = {4726, 1654, 97376, 552282, 5350, 4305}  # Cute, Relaxing, Cozy, Wholesome, Family, Colorful
HARD_TAGS = {4026, 29482, 1759}  # Difficult, Souls-like, Perma Death
EASY_TAGS = {597, 1654, 97376}  # Casual, Relaxing, Cozy
NEIGHBOURS = 0.1  # share of all games that count as similar by gameplay tags
CLEARLY_FURTHER = 0.2
TOP = 5

Cases = list[tuple[VibeQuery, set[int]]]


def precision(ranking: list[int], relevant: set[int]) -> float:
    return len(set(ranking[:TOP]) & relevant) / TOP


def recall(ranking: list[int], expected: set[int]) -> float:
    return len(set(ranking[:TOP]) & expected) / min(TOP, len(expected))


def store_tags(index: VibeIndex) -> dict[int, dict[int, float]]:
    """Each game's store tags, weighted by how many players chose them."""
    if not TAGS.exists():
        items = fetch_store_items(list(index.games))
        TAGS.write_text(json.dumps({app: {tag["tagid"]: tag["weight"] for tag in item["tags"]} for app, item in items.items()}))
    raw = {int(app): {int(tag): weight for tag, weight in tags.items()} for app, tags in json.loads(TAGS.read_text()).items()}
    return {app: {tag: weight / max(raw[app].values()) for tag, weight in raw[app].items()} for app in index.games if raw.get(app)}


def tag_levels(tags: dict[int, dict[int, float]]) -> dict[str, list[np.ndarray]]:
    """How dark and cozy, or hard and easy, players tagged each game."""
    return {axis: [np.array([sum(own.get(tag, 0) for tag in group) for own in tags.values()]) for group in groups]
            for axis, groups in {"dark": (DARK_TAGS, COZY_TAGS), "hard": (HARD_TAGS, EASY_TAGS)}.items()}


def tag_cases(index: VibeIndex) -> Cases:
    tags = store_tags(index)
    apps = list(tags)
    poles = tag_levels(tags)
    gameplay = sorted({tag for own in tags.values() for tag in own} - DARK_TAGS - COZY_TAGS - HARD_TAGS - EASY_TAGS)
    table = np.array([[tags[app].get(tag, 0) for tag in gameplay] for app in apps])
    table *= np.log(len(apps) / (table > 0).sum(axis=0))  # rare tags say more than "Singleplayer"
    table /= np.linalg.norm(table, axis=1, keepdims=True)
    close = table @ table.T
    cases = []
    for reference, axis, sign in product(range(len(apps)), poles, (1, -1)):
        near = [i for i in np.argsort(-close[reference]) if i != reference][:round(NEIGHBOURS * len(apps))]
        more, less = poles[axis]
        level = more if sign > 0 else less - more
        relevant = {apps[i] for i in near if level[i] - level[reference] > CLEARLY_FURTHER}
        if len(relevant) >= TOP:
            cases.append((VibeQuery(apps[reference], Direction(axis, sign)), relevant))
    return cases


def agreement(index: VibeIndex) -> dict[str, float]:
    """Rank correlation between what reviews say and what players tagged, per axis."""
    tags = store_tags(index)
    result = {}
    for axis, (more, less) in tag_levels(tags).items():
        shares = np.array([[count / index.games[app].reviews for count in index.games[app].counts[axis]] for app in tags])
        result[axis] = round(float(np.corrcoef(ranks(shares[:, 0] - shares[:, 1]), ranks(more - less))[0, 1]), 3)
    return result


def ranks(values: np.ndarray) -> np.ndarray:
    """Positions in sorted order, with the average position for ties."""
    _, group, size = np.unique(values, return_inverse=True, return_counts=True)
    return (np.cumsum(size) - (size - 1) / 2)[group]


def ranked(index: VibeIndex, query: VibeQuery) -> list[int]:
    return [game.app_id for game, _ in index.rank(query)]


def without_direction(index: VibeIndex, query: VibeQuery) -> list[int]:
    return ranked(index, VibeQuery(query.reference))


def hand_cases(index: VibeIndex) -> tuple[list[dict], Cases]:
    by_name = {game["name"]: game["appId"] for game in json.loads((HERE / "games.json").read_text(encoding="utf-8"))}
    rows = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))["queries"]
    return rows, [(index.parse(row["q"]), {by_name[name] for name in row["expect"]} & set(index.games)) for row in rows]


def mean(values: list[float]) -> float:
    return round(float(np.mean(values)), 3)


def tune(index: VibeIndex, by_hand: Cases, cases: Cases) -> None:
    """Change one weight at a time and leave the others as they are."""
    print("recall@5 by hand, precision@5 by tags (tuning half)")
    for name, values in {"DIRECTION_WEIGHT": (0, 0.1, 0.25, 0.5), "MENTION_WEIGHT": (0, 0.25, 0.5, 1),
                         "CONCEPT_WEIGHT": (0, 0.2, 0.35, 0.5), "CLOSE_ENOUGH": (0, 0.2, 0.3, 0.4)}.items():
        current = getattr(vibe_search, name)
        for value in values:
            setattr(vibe_search, name, value)
            print(f"{name} {value}{' (in use)' if value == current else ''}:",
                  mean([recall(ranked(index, query), expected) for query, expected in by_hand]),
                  mean([precision(ranked(index, query), relevant) for query, relevant in cases]), flush=True)
        setattr(vibe_search, name, current)


def report(index: VibeIndex, rows: list[dict], by_hand: Cases, cases: Cases) -> dict:
    methods = {"similar only": without_direction, "similar and further": ranked}
    result = {"games": len(index.games), "reviews": index.source["reviews"], "agreement_with_tags": agreement(index),
              "by_hand": {}, "by_tags": {}, "queries": []}
    for name, method in methods.items():
        result["by_hand"][name] = mean([recall(method(index, query), expected) for query, expected in by_hand])
    random = np.random.default_rng(0)
    groups = {"all": cases, **{f"{axis}{'+' if sign > 0 else '-'}": [case for case in cases if case[0].direction == Direction(axis, sign)]
                               for axis in ("dark", "hard") for sign in (1, -1)}}
    for group, members in groups.items():
        if not members:
            continue
        scores = {name: [precision(method(index, query), relevant) for query, relevant in members] for name, method in methods.items()}
        gap = np.array(scores["similar and further"]) - np.array(scores["similar only"])
        interval = np.percentile([random.choice(gap, len(gap)).mean() for _ in range(2000)], [2.5, 97.5])
        result["by_tags"][group] = {
            "queries": len(members), "chance": mean([len(relevant) / (len(index.games) - 1) for _, relevant in members]),
            **{name: mean(values) for name, values in scores.items()},
            "gain": mean(list(gap)), "gain_95": [round(float(value), 3) for value in interval],
        }
    for row, (query, _) in zip(rows, by_hand):
        result["queries"].append({**row, "top5": [index.games[app].name for app in ranked(index, query)[:TOP]]})
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tune", action="store_true", help="compare weights instead of reporting")
    parser.add_argument("--output", type=Path, default=HERE / "data" / "evaluation.json")
    args = parser.parse_args()
    index = get_vibe_index()
    rows, by_hand = hand_cases(index)
    # The 66 games of the first experiment guided its design, so they never count as unseen.
    seen = {int(app) for app in json.loads((HERE / "seed_games.json").read_text(encoding="utf-8"))}
    apps = sorted(set(index.games) - seen)
    tuning = seen | set(apps[::2])
    cases = tag_cases(index)
    if args.tune:
        tune(index, by_hand, [case for case in cases if case[0].reference in tuning])
        return
    result = report(index, rows, by_hand, [case for case in cases if case[0].reference not in tuning])
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "queries"}, indent=1))


if __name__ == "__main__":
    main()
