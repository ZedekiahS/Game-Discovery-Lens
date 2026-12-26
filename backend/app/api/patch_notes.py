from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import close_db, get_db
from app.schemas import (
    BilingualText, PatchAnswerOut, PatchNotesStatusOut, PatchQuestion, PatchReleaseOut, PatchSummaryOut, PatchVersionOut,
)
from app.services.patch_notes import writer
from app.services.patch_notes.answer import Answer, Answerer
from app.services.patch_notes.index import Post
from app.services.patch_notes.store import GAME, GAMES, WARHAMMER, PatchGame, current_answerer

router = APIRouter(prefix="/patch-notes", tags=["patch notes"])


def game_for(app_id: int) -> PatchGame:
    if app_id not in GAMES:
        raise HTTPException(status_code=422, detail="No patch notes for this game.")
    return GAMES[app_id]


@router.get("", response_model=PatchNotesStatusOut)
def get_status(db: Session = Depends(get_db), app_id: int = Query(GAME.app_id, alias="appId")) -> PatchNotesStatusOut:
    """What is covered. `patches` is 0 until app.scripts.sync_patch_notes has run."""
    selected = game_for(app_id)
    game = BilingualText(zh=selected.name_zh, en=selected.name)
    settings = get_settings()
    answerer = current_answerer(db, settings.model_dir, selected)
    if answerer is None:
        return PatchNotesStatusOut(game=game, patches=0, changes=0)
    index = answerer.index
    return PatchNotesStatusOut(
        game=game,
        patches=len(index.posts),
        changes=sum(record.kind != "note" for record in index.records),
        first=version_out(answerer.first),
        main=version_out(answerer.latest.get("main")),
        beta=version_out(answerer.latest.get("beta")),
        searchMode=index.mode,
        summaries=writer.local_enabled(settings) if selected == WARHAMMER else writer.is_enabled(settings),
        timeline=[PatchReleaseOut(version=f"v{p.version}", date=p.date, title=p.title, branch=p.branch, url=p.url)
                  for p in reversed(index.posts) if p.version],
    )


@router.post("/ask", response_model=PatchAnswerOut)
def ask(request: PatchQuestion, db: Session = Depends(get_db)) -> Answer:
    archive = imported(db) if request.app_id == GAME.app_id else imported(db, game_for(request.app_id))
    return archive.answer(request.question)


@router.post("/summary", response_model=PatchSummaryOut)
def summarize(request: PatchQuestion, db: Session = Depends(get_db)) -> PatchSummaryOut:
    """A written summary, separate from the answer so that the page never waits for a provider."""
    settings = get_settings()
    answer = ask(request, db)
    close_db(db)  # The provider can take seconds. Let another request use the connection now.
    generate = writer.write_local if request.app_id == WARHAMMER.app_id else writer.write
    written = generate(answer, request.language, settings)
    return PatchSummaryOut(text=written.text, sources=written.sources) if written else PatchSummaryOut()


def imported(db: Session, game: PatchGame = GAME) -> Answerer:
    answerer = current_answerer(db, get_settings().model_dir, game)
    if answerer is None:
        raise HTTPException(status_code=503, detail="Patch notes have not been imported yet.")
    return answerer


def version_out(post: Post | None) -> PatchVersionOut | None:
    return PatchVersionOut(version=f"v{post.version}", date=post.date) if post else None
