"""Compare three ways to rank, in two ways that do not share their weaknesses.

1. Hand-written: queries.json lists the games a person would expect.
2. Steam tags: every game as the reference, asked for darker and for cozier. A result counts when
   players' store tags agree on both halves of the request. The search itself never sees tags.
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
    tone = np.array([
        (sum(tags.get(tag, 0) for tag in DARK_TAGS) - sum(tags.get(tag, 0) for tag in COZY_TAGS)) / max(tags.values())
        for tags in weights
    ])
    gameplay_tags = sorted({tag for tags in weights for tag in tags} - DARK_TAGS - COZY_TAGS)
    table = np.array([[tags.get(tag, 0) / max(tags.values()) for tag in gameplay_tags] for tags in weights])
    table *= np.log(len(weights) / (table > 0).sum(axis=0))  # rare tags say more than "Singleplayer"
    table /= np.linalg.norm(table, axis=1, keepdims=True)
    close = table @ table.T
    cases = []
    for reference, direction in product(range(len(index.keys)), (1, -1)):
        near = [i for i in np.argsort(-close[reference]) if i != reference][:NEIGHBOURS]
        relevant = {index.keys[i] for i in near if direction * (tone[i] - tone[reference]) > 0.25}
        if len(relevant) >= 3:
            cases.append((Query(index.keys[reference], "dark", direction), relevant))
    return cases


def main() -> None:
    index, queries = Index.open(), load("queries.json")
    seen = queries["dev"] + queries["test"]
    grid = {
        (weight, mention): average(index, seen, lambda query: index.rank_directed(query, weight, mention))
        for weight, mention in product((0.1, 0.25, 0.5), (0.0, 0.5, 1.0))
    }
    best = max(grid, key=lambda setting: grid[setting])
    rankers = {
        "A similar only": index.rank_similar,
        "B plain vector search": index.rank_text,
        "C similar + direction": lambda query: index.rank_directed(query, *best),
    }
    report = {"grid": {str(key): value for key, value in grid.items()}, "chosen": best, "hand": {}, "tags": {},
              "queries": []}
    print("recall@5, MRR by (direction, mention) weight on dev+test:", *grid.items(), f"chosen {best}", sep="\n  ")

    cases = tag_cases(index)
    chance = np.mean([len(relevant) / (len(index.keys) - 1) for _, relevant in cases])
    print(f"\n{'':24} dev+test  holdout  | precision@5 by tags, {len(cases)} queries (chance {chance:.2f})")
    for name, rank in rankers.items():
        report["hand"][name] = {"seen": average(index, seen, rank), "holdout": average(index, queries["holdout"], rank)}
        hits = [len({key for key, _ in rank(query)[:5]} & relevant) / 5 for query, relevant in cases]
        report["tags"][name] = {"precision": round(float(np.mean(hits)), 3), "queries": len(cases),
                                "chance": round(float(chance), 3)}
        print(f"{name:24} {report['hand'][name]['seen']} {report['hand'][name]['holdout']} | {np.mean(hits):.3f}")
    for part in ("dev", "test", "holdout"):
        for case in queries[part]:
            query = parse_query(case["q"], index.games, index.axes)
            top = {name: [key for key, _ in rank(query)[:5]] for name, rank in rankers.items()}
            report["queries"].append({"part": part, **case, "top5": top})
    (DATA / "evaluation.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
