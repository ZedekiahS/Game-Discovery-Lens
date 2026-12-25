"""Compare three ways to rank, in two ways that do not share their weaknesses.

1. Hand-written: queries.json lists the games a person would expect.
2. Steam tags: every game as the reference, asked for darker and for cozier. A result counts when
   players' store tags agree on both halves of the request. The search itself never sees tags.

Weights are chosen on the hand-written queries and on half of the reference games. The other half
is only used for the final comparison.
"""

import json
from itertools import product

import numpy as np

from vibe import DATA, Index, Query, load, parse_query

DARK_TAGS = {4342, 1667, 4604, 3952, 1721, 7432, 3978}  # Dark, Horror, Dark Fantasy, Gothic, ...
COZY_TAGS = {4726, 1654, 97376, 552282, 5350, 4305}  # Cute, Relaxing, Cozy, Wholesome, Family, Colorful
NEIGHBOURS = 15  # how many games count as similar by gameplay tags


def score(ranking: list[tuple[str, float]], expected: list[str], top: int = 5) -> tuple[float, float]:
    """Recall@5 and reciprocal rank of the first expected game."""
    keys = [key for key, _ in ranking]
    recall = len(set(keys[:top]) & set(expected)) / min(top, len(expected))
    first = next((1 / position for position, key in enumerate(keys, 1) if key in expected), 0.0)
    return recall, first


def average(index: Index, cases: list[dict], rank) -> tuple[float, float]:
    results = [score(rank(parse_query(case["q"], index.games, index.axes)), case["expect"]) for case in cases]
    return tuple(round(float(np.mean(column)), 3) for column in zip(*results))


def tag_cases(index: Index) -> list[tuple[Query, set[str]]]:
    items = json.loads((DATA / "store_items.json").read_text(encoding="utf-8"))
    weights = [{tag["tagid"]: tag["weight"] for tag in items[str(index.games[key][0])]["tags"]} for key in index.keys]
    dark, cozy = (
        np.array([sum(tags.get(tag, 0) for tag in group) / max(tags.values()) for tags in weights])
        for group in (DARK_TAGS, COZY_TAGS)
    )
    gameplay_tags = sorted({tag for tags in weights for tag in tags} - DARK_TAGS - COZY_TAGS)
    table = np.array([[tags.get(tag, 0) / max(tags.values()) for tag in gameplay_tags] for tags in weights])
    table *= np.log(len(weights) / (table > 0).sum(axis=0))  # rare tags say more than "Singleplayer"
    table /= np.linalg.norm(table, axis=1, keepdims=True)
    close = table @ table.T
    cases = []
    for reference, direction in product(range(len(index.keys)), (1, -1)):
        near = [i for i in np.argsort(-close[reference]) if i != reference][:NEIGHBOURS]
        gain = dark - dark[reference] if direction > 0 else (cozy - dark) - (cozy - dark)[reference]
        relevant = {index.keys[i] for i in near if gain[i] > 0.2}
        if len(relevant) >= 3:
            cases.append((Query(index.keys[reference], "dark", direction), relevant))
    return cases


def precision(cases: list[tuple[Query, set[str]]], rank, top: int = 5) -> list[float]:
    return [len({key for key, _ in rank(query)[:top]} & relevant) / top for query, relevant in cases]


def main() -> None:
    index, queries = Index.open(), load("queries.json")
    by_hand = queries["dev"] + queries["test"] + queries["holdout"]
    cases = tag_cases(index)
    tune = [case for case in cases if index.keys.index(case[0].reference) % 2 == 0]
    final = [case for case in cases if index.keys.index(case[0].reference) % 2 == 1]

    grid = {}
    for setting in product((0.1, 0.25, 0.5, 1.0), (0.0, 0.5, 1.0)):
        def rank(query: Query) -> list[tuple[str, float]]:
            return index.rank_directed(query, *setting)
        grid[setting] = (average(index, by_hand, rank)[0], round(float(np.mean(precision(tune, rank))), 3))
    best = max(grid, key=lambda setting: sum(grid[setting]))
    rankers = {
        "A similar only": index.rank_similar,
        "B plain vector search": index.rank_text,
        "C similar + direction": lambda query: index.rank_directed(query, *best),
    }
    print("recall@5 by hand, precision@5 by tags for (direction, mention) weights; best five:")
    for setting in sorted(grid, key=lambda setting: -sum(grid[setting]))[:5]:
        print(f"  {setting} {grid[setting]}")

    chance = float(np.mean([len(relevant) / (len(index.keys) - 1) for _, relevant in final]))
    report = {"chosen": best, "tag_queries": {"tune": len(tune), "final": len(final)}, "chance": round(chance, 3),
              "rankers": {}, "queries": []}
    print(f"\n{'':24} by hand ({len(by_hand)})   tags tune ({len(tune)})  tags final ({len(final)}), chance {chance:.2f}")
    results = {name: precision(final, rank) for name, rank in rankers.items()}
    for name, rank in rankers.items():
        row = {"hand": average(index, by_hand, rank), "tags_tune": round(float(np.mean(precision(tune, rank))), 3),
               "tags_final": round(float(np.mean(results[name])), 3)}
        report["rankers"][name] = row
        print(f"{name:24} {row['hand']}  {row['tags_tune']}  {row['tags_final']}")
    random = np.random.default_rng(0)
    ours = np.array(results["C similar + direction"])
    for name in list(rankers)[:2]:
        gap = ours - np.array(results[name])
        spread = np.percentile([random.choice(gap, len(gap)).mean() for _ in range(5000)], [2.5, 97.5])
        report["rankers"][name]["c_minus_this_95"] = [round(float(value), 3) for value in spread]
        print(f"C minus {name}: {gap.mean():+.3f}, 95% bootstrap interval {spread.round(3)}")
    for part in ("dev", "test", "holdout"):
        for case in queries[part]:
            query = parse_query(case["q"], index.games, index.axes)
            top = {name: [key for key, _ in rank(query)[:5]] for name, rank in rankers.items()}
            report["queries"].append({"part": part, **case, "top5": top})
    (DATA / "evaluation.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
