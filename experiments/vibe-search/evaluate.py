"""Compare the three rankings on queries.json. Weights are chosen on dev, then reported on test."""

import json

from vibe import DATA, Index, load, parse_query

WEIGHTS = (0.25, 0.5, 1.0, 1.5)


def score(ranking: list[tuple[str, float]], expected: list[str], top: int = 5) -> tuple[float, float]:
    keys = [key for key, _ in ranking]
    recall = len(set(keys[:top]) & set(expected)) / min(top, len(expected))
    first = next((1 / position for position, key in enumerate(keys, 1) if key in expected), 0.0)
    return recall, first


def average(index: Index, cases: list[dict], rank) -> tuple[float, float]:
    results = [score(rank(parse_query(case["q"], index.games, index.axes)), case["expect"]) for case in cases]
    return tuple(round(sum(column) / len(results), 3) for column in zip(*results))


def main() -> None:
    index, queries = Index.open(), load("queries.json")
    dev = {weight: average(index, queries["dev"], lambda query: index.rank_directed(query, weight))
           for weight in WEIGHTS}
    best = max(WEIGHTS, key=lambda weight: dev[weight])
    rankers = {
        "A similar only": index.rank_similar,
        "B plain vector search": index.rank_text,
        "C similar + direction": lambda query: index.rank_directed(query, best),
    }
    report = {"dev_by_weight": dev, "weight": best, "summary": {}, "queries": []}
    print(f"dev (recall@5, MRR) by weight: {dev}; chosen {best}")
    for name, rank in rankers.items():
        report["summary"][name] = {part: average(index, queries[part], rank) for part in ("dev", "test")}
        print(f"{name:24} {report['summary'][name]}")
    for part in ("dev", "test"):
        for case in queries[part]:
            query = parse_query(case["q"], index.games, index.axes)
            top = {name: [key for key, _ in rank(query)[:5]] for name, rank in rankers.items()}
            report["queries"].append({"part": part, **case, "top5": top})
    (DATA / "evaluation.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
