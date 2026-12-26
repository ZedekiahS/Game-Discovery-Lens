"""Keep the announcements in PostgreSQL and the index built from them in memory."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
from pathlib import Path
import threading

import numpy as np
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import PatchPost, PatchVector
from app.services.embeddings import Embedder, local_embedder
from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.glossary import Manual
from app.services.patch_notes.index import PatchIndex, SourcePost, text_hash
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.steam import Announcement

CATALOG = Path(__file__).resolve().parents[4] / "catalog" / "patch-notes"
EMBEDDING_BATCH = 256


@dataclass(frozen=True)
class PatchGame:
    app_id: int
    name: str
    name_zh: str
    glossary: Path | None = None

    def manual(self) -> Manual:
        if self.glossary:
            return Manual.load(self.glossary)
        terms = {alias: term for term, aliases in PROFILES[self.app_id].aliases.items() for alias in aliases}
        return Manual({}, {}, {}, {}, terms, [], [])


GAME = PatchGame(2868840, "Slay the Spire 2", "杀戮尖塔 2", CATALOG / "slay-the-spire-2.json")
WARHAMMER = PatchGame(1142710, "Total War: WARHAMMER III", "全面战争：战锤 3", CATALOG / "warhammer-3.json")
GAMES = {game.app_id: game for game in (GAME, WARHAMMER)}
GAMES.update({p.app_id: PatchGame(p.app_id, p.name, p.name_zh) for p in PROFILES.values()})


@dataclass(frozen=True)
class SavedPosts:
    added: list[str]
    edited: list[str]
    total: int


# ---- writing, used by app.scripts.sync_patch_notes --------------------------------------


def save_posts(db: Session, app_id: int, announcements: Sequence[Announcement], now: datetime | None = None,
               *, commit: bool = True) -> SavedPosts:
    """Add new posts and update edited ones, keeping the earlier wording of an edited post."""
    now = now or datetime.now(UTC)
    stored = {p.gid: p for p in db.scalars(select(PatchPost).where(PatchPost.app_id == app_id))}
    added, edited = [], []
    for item in announcements:
        old = stored.get(item.gid)
        # A translation that is missing now, but was there before, means the endpoint failed.
        keep = old is not None and bool(old.content_zh) and not item.content_zh
        values = {
            "title": item.title,
            "title_zh": old.title_zh if keep else item.title_zh,
            "url": old.url if keep else item.url,
            "content": item.content,
            "content_zh": old.content_zh if keep else item.content_zh,
        }
        wording = "\n".join([values["title"], values["content"], values["content_zh"]])
        content_hash = hashlib.sha256(wording.encode()).hexdigest()
        if old is None:
            db.add(PatchPost(
                gid=item.gid, app_id=app_id, published_at=datetime.fromtimestamp(item.timestamp, UTC),
                content_hash=content_hash, fetched_at=now, revisions=[], **values,
            ))
            added.append(item.title)
        elif old.content_hash != content_hash:
            earlier = {
                "title": old.title, "content": old.content, "content_zh": old.content_zh,
                "fetched_at": old.fetched_at.isoformat(),
            }
            old.revisions = [*old.revisions, earlier]
            old.content_hash, old.fetched_at = content_hash, now
            for name, value in values.items():
                setattr(old, name, value)
            edited.append(item.title)
    if commit:
        db.commit()
    else:
        db.flush()
    return SavedPosts(added, edited, len(stored) + len(added))


def save_vectors(db: Session, index: PatchIndex, embedder: Embedder) -> int:
    """Embed the passages that have no vector yet and drop those no longer in any post."""
    wanted = {text_hash(text): text for text in index.passages}
    known = set(db.scalars(select(PatchVector.text_hash).where(PatchVector.model == embedder.name)))
    # Passage hashes are shared. An edit to one game must not evict another game's evidence.
    retained = set(wanted)
    for app_id in db.scalars(select(PatchPost.app_id).distinct().where(PatchPost.app_id != index.app_id)):
        retained.update(text_hash(text) for text in load_index(db, GAMES[app_id]).passages)
    db.execute(delete(PatchVector).where(PatchVector.text_hash.not_in(retained) |
                                        (PatchVector.text_hash.in_(wanted) & (PatchVector.model != embedder.name))))
    missing = [key for key in wanted if key not in known]
    for start in range(0, len(missing), EMBEDDING_BATCH):
        batch = missing[start : start + EMBEDDING_BATCH]
        vectors = embedder.encode([wanted[key] for key in batch]).astype("<f4")
        db.add_all(
            PatchVector(text_hash=key, model=embedder.name, vector=vector.tobytes())
            for key, vector in zip(batch, vectors, strict=True)
        )
    db.commit()
    return len(missing)


# ---- reading ----------------------------------------------------------------------------


def load_index(db: Session, game: PatchGame = GAME, until: datetime | None = None) -> PatchIndex:
    query = select(PatchPost).where(PatchPost.app_id == game.app_id)
    if until is not None:
        query = query.where(PatchPost.published_at <= until)
    sources = [
        SourcePost(p.gid, p.title, p.title_zh, p.url, int(p.published_at.timestamp()), p.content, p.content_zh)
        for p in db.scalars(query)
    ]
    return PatchIndex(sources, game.manual(), app_id=game.app_id)


def attach_vectors(db: Session, index: PatchIndex, embedder: Embedder | None) -> bool:
    if embedder is None:
        return False
    rows = db.execute(select(PatchVector.text_hash, PatchVector.vector).where(PatchVector.model == embedder.name))
    return index.use_vectors(embedder, {key: np.frombuffer(vector, dtype="<f4") for key, vector in rows})


_lock = threading.Lock()
_cached: dict[int, tuple[tuple, Answerer | None]] = {}


def current_answerer(db: Session, model_dir: str, game: PatchGame = GAME) -> Answerer | None:
    """The answerer for what is stored now, rebuilt only after a sync. None before the first one."""
    posts, newest = db.execute(
        select(func.count(), func.max(PatchPost.fetched_at)).where(PatchPost.app_id == game.app_id)
    ).one()
    vectors = db.scalar(select(func.count()).select_from(PatchVector))
    version = (db.get_bind(), posts, newest, vectors, model_dir)
    with _lock:  # building takes seconds, so concurrent first requests wait for one build
        cached = _cached.get(game.app_id)
        if cached is None or cached[0] != version:
            index = load_index(db, game)
            attach_vectors(db, index, local_embedder(model_dir) if vectors else None)
            _cached[game.app_id] = version, Answerer(index) if any(p.version for p in index.posts) else None
        return _cached[game.app_id][1]
