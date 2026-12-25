"""Compare the HNSW index with comparing every row: how fast, and how many of the true neighbours it finds.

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
from app.services.embeddings import local_embedder  # noqa: E402
from app.services.reviews.search import NEAREST  # noqa: E402

QUERY = text("SELECT id, app_id, text FROM review_sentences ORDER BY embedding <#> CAST(:vector AS halfvec(384)) LIMIT :limit")


def run(connection, vectors: list[str], limit: int) -> tuple[list[set[int]], np.ndarray]:
    found, milliseconds = [], []
    for vector in vectors:
        started = time.perf_counter()
        rows = connection.execute(QUERY, {"vector": vector, "limit": limit}).all()
        milliseconds.append((time.perf_counter() - started) * 1000)
        found.append({row.id for row in rows})
    return found, np.array(milliseconds)


def report(name: str, found: list[set[int]], truth: list[set[int]], milliseconds: np.ndarray) -> None:
    recall = np.mean([len(rows & true) / len(true) for rows, true in zip(found, truth, strict=True)])
    print(f"{name:28s} recall {recall:.3f}   median {np.median(milliseconds):7.1f} ms   p95 {np.percentile(milliseconds, 95):7.1f} ms", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=NEAREST)
    parser.add_argument("--ef", type=int, nargs="+", default=[40, 100, 200, 400, 800])
    args = parser.parse_args()
    data = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))
    sentences = [query[language] for query in data["queries"] for language in ("en", "zh")]
    vectors = [HalfVector(vector).to_text() for vector in local_embedder(get_settings().model_dir).encode(sentences)]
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
