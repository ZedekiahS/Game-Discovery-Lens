"""Keep review sentences and their embeddings in PostgreSQL, and find the closest ones to a query."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import logging

from pgvector import HalfVector
from pgvector.psycopg import register_vector
from psycopg.errors import DiskFull
from sqlalchemy import delete, func, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
import numpy as np

from app.db.models import ReviewImport, ReviewSentence

INDEX = "ix_review_sentences_embedding"
# Memory that building the index takes per sentence, with some to spare.
INDEX_BYTES = 2048
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Match:
    app_id: int
    review_id: int
    positive: bool
    text: str
    similarity: float


def nearest(db: Session, vector: np.ndarray, limit: int) -> list[Match]:
    """The stored sentences closest in meaning, best first."""
    # How many candidates the index keeps while it searches. Fewer than `limit` would return too few rows.
    db.execute(select(func.set_config("hnsw.ef_search", str(limit), True)))
    distance = ReviewSentence.embedding.max_inner_product(HalfVector(vector))
    rows = db.execute(
        select(ReviewSentence.app_id, ReviewSentence.review_id, ReviewSentence.positive, ReviewSentence.text, distance)
        .order_by(distance).limit(limit))
    return [Match(app_id, review_id, positive, text, -negative) for app_id, review_id, positive, text, negative in rows]


@dataclass(frozen=True)
class Stored:
    games: int
    reviews: int
    sentences: int
    fetched_on: date


def stored(db: Session) -> Stored | None:
    """What has been imported, or None when nothing has."""
    games, reviews, sentences, fetched_on = db.execute(select(
        func.count(), func.sum(ReviewImport.reviews), func.sum(ReviewImport.sentences), func.max(ReviewImport.fetched_on),
    ).select_from(ReviewImport)).one()
    return Stored(games, reviews, sentences, fetched_on) if sentences else None


def imported_games(db: Session) -> set[int]:
    return set(db.scalars(select(ReviewImport.app_id)))


def save_game(db: Session, app_id: int, fetched_on: date, rows: list[dict], vectors: np.ndarray) -> None:
    """Replace one game's sentences in a single transaction."""
    db.execute(delete(ReviewImport).where(ReviewImport.app_id == app_id))
    reviews = len({row["review"] for row in rows})
    db.add(ReviewImport(app_id=app_id, reviews=reviews, sentences=len(rows), fetched_on=fetched_on))
    db.flush()
    connection = db.connection().connection.driver_connection
    register_vector(connection)
    with connection.cursor() as cursor, cursor.copy(
        "COPY review_sentences (review_id, app_id, positive, text, embedding) FROM STDIN WITH (FORMAT BINARY)"
    ) as copy:
        copy.set_types(["int8", "int4", "bool", "text", "halfvec"])
        for row, vector in zip(rows, vectors, strict=True):
            copy.write_row((int(row["review"]), app_id, row["positive"], row["text"], HalfVector(vector)))
    db.commit()


def drop_index(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text(f"DROP INDEX IF EXISTS {INDEX}"))


def create_index(connection: Connection) -> None:
    # The vectors have length 1, so the inner product orders them like the cosine and is cheaper.
    connection.execute(text(f"CREATE INDEX IF NOT EXISTS {INDEX} ON review_sentences USING hnsw (embedding halfvec_ip_ops)"))


def build_index(engine: Engine, workers: int) -> None:
    """Build the HNSW index if it is missing."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        # The build becomes many times slower once the graph no longer fits in this memory.
        sentences = connection.scalar(select(func.coalesce(func.sum(ReviewImport.sentences), 0)))
        memory = max(64, sentences * INDEX_BYTES >> 20)
        connection.execute(text("SELECT set_config('maintenance_work_mem', :memory, false)"), {"memory": f"{memory}MB"})
        for parallel in (workers, 0):
            connection.execute(text("SELECT set_config('max_parallel_maintenance_workers', :n, false)"), {"n": str(parallel)})
            try:
                create_index(connection)
                break
            except OperationalError as error:
                # Parallel workers share the graph through /dev/shm, and Docker allows only 64 MB there by default.
                if not (parallel and isinstance(error.orig, DiskFull)):
                    raise
                logger.warning("Too little shared memory for a parallel index build, continuing with one process.")
        connection.execute(text("ANALYZE review_sentences"))
        connection.execute(text("RESET ALL"))
