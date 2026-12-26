"""Community references are never included in the official patch archive."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import close_db, get_db
from app.services.deepseek import AIProviderError
from app.services.patch_notes import reranker, source_store, source_writer, sync_state, writer
from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.freshness import Evidence, Verdict, assess
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.knowledge_import import coverage
from app.services.patch_notes.phrases import Text
from app.services.patch_notes.source_types import Source, SourceKind
from app.services.patch_notes.store import GAMES, WARHAMMER, current_answerer
from app.services.patch_notes.warhammer import _terms
from app.services.patch_notes.workshop import compatibility, find_patches

router = APIRouter(prefix="/patch-notes/sources", tags=["Community knowledge"])
PAGE_SIZE = 8


class SourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    app_id: int = Field(default=WARHAMMER.app_id, alias="appId", strict=True)


class Search(SourceRequest):
    kind: SourceKind
    query: str = Field(default="", max_length=300)
    mod: str | None = Field(default=None, max_length=40)
    other: str | None = Field(default=None, max_length=40)
    offset: int = Field(default=0, ge=0, le=100000)
    bodiesOnly: bool = False


class SummarySearch(Search):
    language: Literal["zh", "en"]


class Claim(SourceRequest):
    text: str = Field(min_length=1, max_length=800)
    version: str = Field(default="", max_length=24)


class Reading(SourceRequest):
    key: str = Field(min_length=1, max_length=150)
    offset: int = Field(default=0, ge=0, le=100000)


@dataclass(kw_only=True)
class Card(Verdict):
    kind: SourceKind
    key: str
    title: str
    url: str
    author: str
    updated: str
    version: str
    excerpt: str
    requirements: dict[str, str]
    passageCount: int
    stale: bool
    aliases: list[str] = field(default_factory=list)


@dataclass
class Results:
    total: int
    results: list[Card]
    patches: dict[str, str] = field(default_factory=dict)
    reranker: bool | None = None


def _archive(db: Session, app_id: int) -> Answerer | None:
    if app_id != WARHAMMER.app_id and app_id not in PROFILES:
        raise HTTPException(422, "This game has no community sources.")
    archive = current_answerer(db, get_settings().model_dir, GAMES[app_id])
    close_db(db)  # Never hold the connection while encoding, ranking or generating.
    return archive


@router.get("")
def status(db: Session = Depends(get_db), app_id: int = Query(WARHAMMER.app_id, alias="appId")) -> dict:
    archive = _archive(db, app_id)
    release = archive.latest.get("main") if archive else None
    settings = get_settings()
    index = source_store.current(settings.model_dir, app_id=app_id)
    sources = list(index.sources.values()) if index else []
    return {
        "current": release.version if release else "",
        "releaseDate": release.date if release else "",
        "syncedAt": index.synced_at if index else "",
        "counts": {k: sum(s.kind == k for s in sources) for k in source_store.KINDS},
        "guideBodies": sum(s.kind == "guide" and s.has_body for s in sources),
        "guidePassages": sum(len(s.passages) for s in sources if s.kind == "guide" and s.has_body),
        "sync": sync_state.status(settings.model_dir, app_id),
        "summaries": app_id in PROFILES or writer.local_enabled(settings),
        **({"wikiSync": coverage(app_id, sources),
            "reranker": {"active": bool(index and index.ranker), "model": reranker.MODEL.repository}}
           if app_id in PROFILES else {}),
        "mods": [{"key": s.key, "title": s.title, "aliases": s.aliases} for s in sources if s.kind == "mod"],
    }


def _mod_verdict(mod: Source, other: Source | None, current: str) -> Verdict:
    if mod.stale or (other and other.stale):
        return Verdict("unknown", Text("工坊条目未能更新，仅保留上次的资料。", "Workshop refresh failed. Showing a cached copy."))
    # A warning or dependency may be documented by just one author.
    directions = [(mod, other), (other, mod)] if other else [(mod, None)]
    matches = {}
    for source, target in directions:
        status, quote = compatibility(source, target, current)
        if target and status == "outdated" and quote not in [source.title, *source.passages]:
            source, target = target, source
        matches[status] = (source, target, quote)
    status = next(s for s in ("conflict", "requires_patch", "requires", "outdated", "compatible", "unknown")
                  if s in matches)
    source, target, quote = matches[status]
    if status == "requires":
        reason = Text(f"{source.title} 需要 {target.title}。请同时检查版本。", f"{source.title} requires {target.title}. Check versions too.")
    else:
        reason = {
            "conflict": Text("作者明确提示这两个项目不能同时使用。", "The author warns against using these together."),
            "requires_patch": Text("作者要求两者同用时安装适配补丁。", "The author requires a compatibility patch for this pair."),
            "outdated": Text("适配声明落后于收录的正式版或作者标注待更新，尚未实机验证。",
                             "The author's support statement is behind the release or pending an update. Untested in game."),
            "compatible": Text("仅依据作者声明，未实测存档或加载顺序。", "Author statement only. Saves and load order are untested."),
            "unknown": Text("没有足够的明确声明，无法确认兼容性。", "Author information is insufficient to establish compatibility."),
        }[status]
    evidence = [Evidence(source.title, source.url, quote, source.version, source.updated)] if quote else []
    return Verdict(status, reason, evidence)


def _card(source: Source, excerpt: str, verdict: Verdict) -> Card:
    return Card(verdict.status, verdict.reason, verdict.evidence, kind=source.kind, key=source.key, title=source.title,
                url=source.url, author=source.author, updated=source.updated, version=source.version,
                excerpt=excerpt, requirements=source.requirements, stale=source.stale, aliases=source.aliases,
                passageCount=len(source.passages) if source.has_body else 0)


def _passage(archive: Answerer | None, source: Source, excerpt: str) -> Card:
    verdict = assess(archive, excerpt, source.version, source.updated)
    if source.kind == "wiki" and verdict.status == "unknown":
        verdict = Verdict("reference", Text("社区维护的条目，未确认适用版本。", "Community reference. Version unverified."))
    return _card(source, excerpt, verdict)


@router.post("/read")
def read(request: Reading, db: Session = Depends(get_db)) -> Results:
    """Read the indexed body in order. Only locally stored Wiki and guide passages are eligible."""
    archive = _archive(db, request.app_id)
    index = source_store.current(get_settings().model_dir, app_id=request.app_id)
    source = index.sources.get(request.key) if index else None
    if not source or not source.has_body:
        raise HTTPException(404, "No indexed article body.")
    page = source.passages[request.offset:request.offset + PAGE_SIZE]
    return Results(len(source.passages), [_passage(archive, source, text) for text in page])


@router.post("/search")
def search(request: Search, db: Session = Depends(get_db)) -> Results:
    return _search(request, db)


def _search(request: Search, db: Session, *, passages: bool = False) -> Results:
    if request.bodiesOnly and request.kind != "guide":
        raise HTTPException(422, "Body filter is for guides only.")
    if request.kind == "mod" and request.app_id != WARHAMMER.app_id:
        raise HTTPException(422, "No Workshop catalog for this game.")
    archive = _archive(db, request.app_id)
    index = source_store.current(get_settings().model_dir, app_id=request.app_id)
    if not index:
        raise HTTPException(503, "Community sources have not been imported for this game.")
    release = archive.latest.get("main") if archive else None
    current = release.version if release else ""
    if request.mod is not None or request.other is not None:
        keys = [request.mod] + ([request.other] if request.other is not None else [])
        if (request.kind != "mod" or len(set(keys)) != len(keys)
                or any(k not in index.sources or index.sources[k].kind != "mod" for k in keys)):
            raise HTTPException(422, "Choose distinct Workshop items from the collection.")
        mods = [index.sources[k] for k in keys]
        verdict = _mod_verdict(mods[0], mods[1] if len(mods) == 2 else None, current)
        patches = {}
        if len(mods) == 2 and not any(m.stale for m in mods):
            patches = {p.title: p.url for p in find_patches(mods[0], mods[1], index.sources) if not p.stale}
        return Results(len(mods), [_card(m, m.passages[0], verdict) for m in mods], patches)

    extra = _terms(archive.index, request.query) if archive and request.kind != "mod" else []
    matches = index.search(request.kind, request.query, extra, bodies_only=request.bodiesOnly, passages=passages)
    total = len(matches)
    if passages:
        # The UI paginates articles. A long first article must not supply
        # evidence once the user has moved to the next page.
        keys = list(dict.fromkeys(source.key for source, _ in matches))
        total = len(keys)
        selected = set(keys[request.offset:request.offset + PAGE_SIZE])
        page = [pair for pair in matches if pair[0].key in selected][:PAGE_SIZE]
    else:
        page = matches[request.offset:request.offset + PAGE_SIZE]
    cards = []
    for source, excerpt in page:
        if source.kind == "mod":
            cards.append(_card(source, excerpt, _mod_verdict(source, None, current)))
        else:
            cards.append(_passage(archive, source, excerpt))
    return Results(total, cards, reranker=bool(index.ranker) if request.app_id in PROFILES else None)


@router.post("/check")
def check(request: Claim, db: Session = Depends(get_db)) -> Verdict:
    return assess(_archive(db, request.app_id), request.text, request.version)


@router.post("/summary")
def summary(request: SummarySearch, db: Session = Depends(get_db)) -> dict:
    if request.kind == "mod" or not request.query:
        raise HTTPException(422, "Enter a Wiki or guide query.")
    cards = _search(request, db, passages=request.app_id in PROFILES).results
    if not cards or cards[0].status == "outdated" or (request.app_id in PROFILES and cards[0].stale):
        return asdict(source_writer.Summary())
    if request.app_id in PROFILES:
        try:
            answer, method = source_writer.answer_cards(request.app_id, request.query, request.language, cards,
                                                        get_settings())
        except AIProviderError as exc:
            raise HTTPException(503, "Local knowledge answer unavailable.") from exc
        return {**asdict(answer), "method": method}
    passages = [(c.key, c.excerpt) for c in cards if c.status != "outdated" and not c.stale]
    return asdict(source_writer.summarize(request.query, request.language, passages, get_settings()))
