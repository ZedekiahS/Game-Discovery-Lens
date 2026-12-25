from __future__ import annotations

from fastapi import APIRouter

from app.schemas import SearchRequest, VibeSearchOut
from app.services.vibe_search import get_vibe_index

router = APIRouter(tags=["vibe-search"])


@router.post("/vibe-search", response_model=VibeSearchOut)
def vibe_search(request: SearchRequest) -> dict:
    return get_vibe_index().search(request.query)
