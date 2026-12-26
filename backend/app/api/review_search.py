from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import UndefinedTable
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import close_db, get_db
from app.schemas import ReviewReasonsOut, ReviewReasonsRequest, ReviewSearchOut, ReviewSourceOut, SearchRequest
from app.services.deepseek import AIProviderError
from app.services.embeddings import review_embedder
from app.services.reviews import writer
from app.services.reviews.search import NEAREST, pick_games
from app.services.reviews.store import nearest, stored
from app.services.vibe_search import get_vibe_index

router = APIRouter(tags=["review-search"])


@router.post("/review-search", response_model=ReviewSearchOut, response_model_exclude_unset=True)
def review_search(request: SearchRequest, db: Session = Depends(get_db)) -> ReviewSearchOut:
    """Games whose players wrote something close to the sentence, in any language the model knows."""
    settings = get_settings()
    answer = local_search(request.query, settings.model_dir, db)
    if answer.ready:
        answer.reasons_enabled = writer.is_enabled(settings)
    return answer


@router.post("/review-search/reasons", response_model=ReviewReasonsOut)
def review_reasons(request: ReviewReasonsRequest, db: Session = Depends(get_db)) -> ReviewReasonsOut:
    """Generate reasons from the server's own matches, without delaying the local search."""
    settings = get_settings()
    if not request.query.strip() or not writer.is_enabled(settings):
        return ReviewReasonsOut()
    results = local_search(request.query, settings.model_dir, db).results
    if not results:
        return ReviewReasonsOut()
    close_db(db)  # Release the connection and its turn before waiting for the provider.
    try:
        return ReviewReasonsOut(reasons=writer.write(results, request.language, settings))
    except AIProviderError as error:
        raise HTTPException(status_code=503, detail="Review explanations temporarily unavailable.") from error


def local_search(query: str, model_dir: str, db: Session) -> ReviewSearchOut:
    embedder = review_embedder(model_dir)
    if embedder is None:
        return ReviewSearchOut(ready=False, results=[], source=None)
    vector = embedder.encode([query])[0]
    try:
        source = stored(db)
        matches = nearest(db, vector, NEAREST) if source and query.strip() else []
    except ProgrammingError as error:
        # PostgreSQL without pgvector stops at the migration before this one. Everything else works there.
        if not isinstance(error.orig, UndefinedTable):
            raise
        source = None
    if source is None:
        return ReviewSearchOut(ready=False, results=[], source=None)
    results = pick_games(matches, get_vibe_index())
    return ReviewSearchOut(ready=True, results=results, source=ReviewSourceOut(
        provider="Steam", language="en", games=source.games, reviews=source.reviews, sentences=source.sentences,
        fetchedOn=source.fetched_on.isoformat()))
