from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import close_db, get_db
from app.schemas import (
    BilingualText, PatchAnswerOut, PatchNotesStatusOut, PatchQuestion, PatchSummaryOut, PatchVersionOut,
)
from app.services.patch_notes import writer
from app.services.patch_notes.answer import Answer, Answerer
from app.services.patch_notes.index import Post
from app.services.patch_notes.store import GAME, current_answerer

router = APIRouter(prefix="/patch-notes", tags=["patch notes"])


@router.get("", response_model=PatchNotesStatusOut)
def get_status(db: Session = Depends(get_db)) -> PatchNotesStatusOut:
    """What is covered. `patches` is 0 until app.scripts.sync_patch_notes has run."""
    game = BilingualText(zh=GAME.name_zh, en=GAME.name)
    answerer = current_answerer(db, get_settings().model_dir)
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
        summaries=writer.is_enabled(get_settings()),
    )


@router.post("/ask", response_model=PatchAnswerOut)
def ask(request: PatchQuestion, db: Session = Depends(get_db)) -> Answer:
    return imported(db).answer(request.question)


@router.post("/summary", response_model=PatchSummaryOut)
def summarize(request: PatchQuestion, db: Session = Depends(get_db)) -> PatchSummaryOut:
    """A written summary, separate from the answer so that the page never waits for a provider."""
    settings = get_settings()
    answer = imported(db).answer(request.question)
    close_db(db)  # The provider can take seconds. Let another request use the connection now.
    written = writer.write(answer, request.language, settings)
    return PatchSummaryOut(text=written.text, sources=written.sources) if written else PatchSummaryOut()


def imported(db: Session) -> Answerer:
    answerer = current_answerer(db, get_settings().model_dir)
    if answerer is None:
        raise HTTPException(status_code=503, detail="Patch notes have not been imported yet.")
    return answerer


def version_out(post: Post | None) -> PatchVersionOut | None:
    return PatchVersionOut(version=f"v{post.version}", date=post.date) if post else None
