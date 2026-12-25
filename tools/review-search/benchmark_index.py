"""Compare the HNSW index with comparing every row: how fast, how many of the true neighbours it finds, and
how many of the games that a search shows stay the same.

Only the database is measured; the sentences are embedded beforehand. Run with the backend's Python.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from pgvector import HalfVector  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db.database import engine  # noqa: E402
from app.services.embeddings import review_embedder  # noqa: E402
from app.services.reviews.search import GAMES, NEAREST, rank  # noqa: E402
from app.services.reviews.store import Match  # noqa: E402

QUERY = text("""
    SELECT id, app_id, review_id, positive, text, -(embedding <#> CAST(:vector AS halfvec(384))) AS similarity
    FROM review_sentences ORDER BY embedding <#> CAST(:vector AS halfvec(384)) LIMIT :limit""")


def run(connection, vectors: list[str], limit: int) -> tuple[list[tuple[set[int], set[int]]], np.ndarray]:
    """The rows and the games found for each vector, and the time each query took."""
    found, milliseconds = [], []
    for vector in vectors:
        started = time.perf_counter()
        rows = connection.execute(QUERY, {"vector": vector, "limit": limit}).all()
        milliseconds.append((time.perf_counter() - started) * 1000)
        games = rank([Match(row.app_id, row.review_id, row.positive, row.text, row.similarity) for row in rows])
        found.append(({row.id for row in rows}, {game.app_id for game in games[:GAMES]}))
    return found, np.array(milliseconds)


def share_found(found: list[set[int]], truth: list[set[int]]) -> float:
    return float(np.mean([len(items & true) / len(true) for items, true in zip(found, truth, strict=True) if true]))


def report(name: str, found: list, truth: list, milliseconds: np.ndarray) -> None:
    sentences, games = (share_found([entry[kind] for entry in found], [entry[kind] for entry in truth]) for kind in (0, 1))
    print(f"{name:26s} median {np.median(milliseconds):6.1f} ms   p95 {np.percentile(milliseconds, 95):6.1f} ms   "
          f"sentences found {sentences:.3f}   games found {games:.3f}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=NEAREST)
    parser.add_argument("--ef", type=int, nargs="+", default=[40, 100, 200, 400, 800])
    args = parser.parse_args()
    data = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))
    sentences = [query[language] for query in data["queries"] for language in ("en", "zh")]
    vectors = [HalfVector(vector).to_text() for vector in review_embedder(get_settings().model_dir).encode(sentences)]
    with engine.connect() as connection:
        rows, table, index = connection.execute(text(
            "SELECT (SELECT sum(sentences) FROM review_imports), pg_size_pretty(pg_table_size('review_sentences')), "
            "pg_size_pretty(pg_relation_size('ix_review_sentences_embedding'))")).one()
        print(f"{rows:,} sentences, table {table}, HNSW index {index}; {len(vectors)} queries for the closest {args.limit}")
        for workers in (0, 2):
            connection.execute(text("SET enable_indexscan = off"))
            connection.execute(text(f"SET max_parallel_workers_per_gather = {workers}"))
            run(connection, vectors[:2], args.limit)
            truth, milliseconds = run(connection, vectors, args.limit)
            report(f"every row, {workers + 1} process(es)", truth, truth, milliseconds)
        connection.execute(text("SET enable_indexscan = on"))
        for ef in args.ef:
            connection.execute(text(f"SET hnsw.ef_search = {ef}"))
            run(connection, vectors, args.limit)
            found, milliseconds = run(connection, vectors, args.limit)
            report(f"HNSW, ef_search {ef}", found, truth, milliseconds)


if __name__ == "__main__":
    main()
