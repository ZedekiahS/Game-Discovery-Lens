from __future__ import annotations

from fastapi import APIRouter, Depends
from psycopg.errors import UndefinedTable
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import get_db
from app.schemas import ReviewSearchOut, ReviewSourceOut, SearchRequest
from app.services.embeddings import local_embedder
from app.services.reviews.search import search_reviews
from app.services.reviews.store import stored
from app.services.vibe_search import get_vibe_index

router = APIRouter(tags=["review-search"])


@router.post("/review-search", response_model=ReviewSearchOut)
def review_search(request: SearchRequest, db: Session = Depends(get_db)) -> ReviewSearchOut:
    """Games whose players wrote something close to the sentence, in any language the model knows."""
    embedder = local_embedder(get_settings().model_dir)
    try:
        source = stored(db) if embedder else None
    except ProgrammingError as error:
        # PostgreSQL without pgvector stops at the migration before this one. Everything else works there.
        if not isinstance(error.orig, UndefinedTable):
            raise
        source = None
    if source is None:
        return ReviewSearchOut(ready=False)
    results = search_reviews(db, embedder, get_vibe_index(), request.query) if request.query.strip() else []
    return ReviewSearchOut(ready=True, results=results, source=ReviewSourceOut(
        provider="Steam", language="en", games=source.games, reviews=source.reviews, sentences=source.sentences,
        fetchedOn=source.fetched_on.isoformat()))
