from __future__ import annotations

from fastapi import APIRouter, Depends
from psycopg.errors import UndefinedTable
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import get_db
from app.schemas import ReviewSearchOut, ReviewSourceOut, SearchRequest
from app.services.embeddings import review_embedder
from app.services.reviews.search import NEAREST, pick_games
from app.services.reviews.store import nearest, stored
from app.services.vibe_search import get_vibe_index

router = APIRouter(tags=["review-search"])


@router.post("/review-search", response_model=ReviewSearchOut)
def review_search(request: SearchRequest, db: Session = Depends(get_db)) -> ReviewSearchOut:
    """Games whose players wrote something close to the sentence, in any language the model knows."""
    embedder = review_embedder(get_settings().model_dir)
    if embedder is None:
        return ReviewSearchOut(ready=False)
    vector = embedder.encode([request.query])[0]
    try:
        source = stored(db)
        matches = nearest(db, vector, NEAREST) if source and request.query.strip() else []
    except ProgrammingError as error:
        # PostgreSQL without pgvector stops at the migration before this one. Everything else works there.
        if not isinstance(error.orig, UndefinedTable):
            raise
        source = None
    if source is None:
        return ReviewSearchOut(ready=False)
    results = pick_games(matches, get_vibe_index())
    return ReviewSearchOut(ready=True, results=results, source=ReviewSourceOut(
        provider="Steam", language="en", games=source.games, reviews=source.reviews, sentences=source.sentences,
        fetchedOn=source.fetched_on.isoformat()))
