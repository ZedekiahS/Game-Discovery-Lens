"""Local community search. Raw third-party text stays in the model volume, outside Git."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime
from functools import lru_cache
import json
import logging
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from typing import Literal
from urllib.parse import urlsplit

import numpy as np

from app.services.embeddings import DIMENSIONS, Embedder, local_embedder
from app.services.patch_notes import reference, reranker
from app.services.patch_notes.index import Keywords, RRF_K
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.knowledge_import import NOTES
from app.services.patch_notes.source_types import Source, SourceKind
from app.services.patch_notes.tokens import tokens
from app.services.patch_notes.warhammer_import import APP_ID as WARHAMMER_ID

FILENAME = "warhammer-community.npz"
KINDS = ("wiki", "guide", "mod")
DOMAINS = {"steamcommunity.com", "totalwarwarhammer.fandom.com", "www.reddit.com", "2d4chan.org"}
FILLER = set(tokens("what when how who where is are can does did should the a of to on at in an and for this that it"))
MIN_COSINE = 0.55
Mode = Literal["keyword", "vector", "hybrid", "reranked"]
logger = logging.getLogger(__name__)


def documents(sources: list[Source]) -> list[tuple[Source, str]]:
    return [(s, passage) for s in sources for passage in s.passages]


def _filename(app_id: int) -> str:
    if app_id == WARHAMMER_ID:
        return FILENAME  # Keep the installed archive and its embeddings.
    if app_id not in PROFILES:
        raise ValueError("No community profile for this game.")
    return f"community-{app_id}.npz"


def save(model_dir: str, sources: list[Source], embedder: Embedder | None,
         previous: CommunityIndex | None = None, *, app_id: int = WARHAMMER_ID) -> None:
    """Publish text and its aligned vectors together, only after a successful build."""
    filename = _filename(app_id)
    domains = DOMAINS if app_id == WARHAMMER_ID else PROFILES[app_id].domains
    expected = set(KINDS) if app_id == WARHAMMER_ID else {"wiki", "guide"}
    if {s.kind for s in sources} != expected or len({s.key for s in sources}) != len(sources):
        raise ValueError("Missing source category or duplicate record. Previous snapshot unchanged.")
    for s in sources:
        urls = [urlsplit(url) for url in (s.url, *s.requirements.values())]
        if not s.title or not s.passages or not all(p.strip() for p in s.passages):
            raise ValueError(f"Empty community material: {s.key}")
        if any(u.scheme != "https" or u.netloc not in domains for u in urls):
            raise ValueError(f"Unexpected source URL for {s.key}")
    texts = [f"{s.title}: {passage}" for s, passage in documents(sources)]
    if previous and len(previous.vectors) and not embedder:
        raise ValueError("Embedding model unavailable. Keeping the previous hybrid snapshot.")
    if embedder and previous and previous.embedder and previous.embedder.name == embedder.name:
        existing = {f"{s.title}: {p}": i for i, (s, p) in enumerate(previous.docs)}
        missing = [i for i, t in enumerate(texts) if t not in existing]
        vectors = np.empty((len(texts), DIMENSIONS), dtype=np.float32)
        for i, text in enumerate(texts):
            if text in existing:
                vectors[i] = previous.vectors[existing[text]]
        if missing:
            vectors[missing] = embedder.encode([texts[i] for i in missing])
    else:
        vectors = embedder.encode(texts) if embedder else np.empty((0, DIMENSIONS))
    header = json.dumps({
        "appId": app_id, "syncedAt": datetime.now(UTC).date().isoformat(),
        "sources": [asdict(s) for s in sources],
        "model": embedder.name if embedder else "",
    }, ensure_ascii=False)
    folder = Path(model_dir)
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, prefix=f"{app_id}-", suffix=".tmp", delete=False) as file:
        np.savez_compressed(file, header=header, vectors=vectors.astype(np.float16))
    Path(file.name).replace(folder / filename)


class CommunityIndex:
    def __init__(self, sources: list[Source], synced_at: str, vectors: np.ndarray, embedder: Embedder | None,
                 *, app_id: int = WARHAMMER_ID, ranker: reranker.Reranker | None = None):
        self.profiled = app_id in PROFILES
        self.ranker = ranker
        self.sources = {s.key: s for s in sources}
        self.synced_at = synced_at
        self.docs = documents(sources)
        self.vectors = vectors
        self.embedder = embedder
        self.keywords = Keywords([tokens(" ".join([s.title, *s.aliases, text])) for s, text in self.docs])

    def search(self, kind: SourceKind, query: str, extra: list[str], *, bodies_only: bool = False,
               passages: bool = False, mode: Mode = "reranked") -> list[tuple[Source, str]]:
        """Search cards show one excerpt per article. RAG can use several sections."""
        def included(s: Source) -> bool:
            return s.kind == kind and (not bodies_only or s.has_body)

        if not query:
            return [(s, s.passages[0]) for s in self.sources.values() if included(s)]
        words = [word for word in tokens(" ".join([query, *extra])) if word not in FILLER]
        eligible = [i for i, (s, _) in enumerate(self.docs) if included(s)]
        named_articles = {s.key for s in self.sources.values()
                          if included(s) and reference.named(query, [s.title, *s.aliases])} if self.profiled else set()
        allowed = set(eligible)
        lexical = [] if mode == "vector" else [i for i in self.keywords.ranking(words) if i in allowed]
        if mode == "keyword":
            return [self.docs[i] for i in lexical]
        scores: dict[int, float] = defaultdict(float)
        vector_lead = None
        for rank, i in enumerate(lexical):
            scores[i] += 1 / (RRF_K + rank)
        if self.embedder and eligible:
            questions = [query, " ".join(extra)] if extra else [query]
            cosines = (self.vectors[eligible] @ self.embedder.encode(questions).T).max(axis=1)
            vector_lead = eligible[int(np.argmax(cosines))]
            if mode == "vector":
                return [self.docs[eligible[pos]] for pos in np.argsort(-cosines, kind="stable")]
            for rank, pos in enumerate(np.argsort(-cosines, kind="stable")):
                if cosines[pos] < MIN_COSINE:
                    break
                i = eligible[pos]
                # Once the question identifies an article, a weak vector match
                # just over the recall threshold should not displace its lead.
                weight = 1.0
                if self.docs[i][0].key in named_articles:
                    weight = min(1.0, (float(cosines[pos]) - MIN_COSINE) / 0.1)
                scores[i] += weight / (RRF_K + rank)
        if mode == "vector":
            return []
        # A title or a Chinese alias locates the article. Rank the actual
        # passage separately so a repeated heading cannot bury the answer.
        duration = re.search(r"多少回合|几个回合|多久|how long|how many turns", query, re.I)
        for i in eligible:
            s, passage = self.docs[i]
            names = [s.title, *s.aliases]
            if query.casefold() in (name.casefold() for name in names):
                scores[i] += 1
            elif query.casefold() in s.title.casefold():
                scores[i] += 0.025
            elif any(len(name) > 1 and name.casefold() in query.casefold() for name in s.aliases):
                scores[i] += 0.015
            if i in scores:
                if duration and re.search(r"\d+\s*(?:turns?\b|回合)", passage, re.I):
                    scores[i] += 0.024
                scores[i] += 0.008 * len(set(words).intersection(tokens(passage)))
        if self.profiled:
            attributes = reference.attributes(query)
            for i in scores:
                source, text = self.docs[i]
                if source.key in named_articles:
                    scores[i] += 0.09
                    if source.author != NOTES and text == source.passages[0] and re.search(r"[\u4e00-\u9fff]", query):
                        # Only translated queries need a lead bonus. English detail
                        # terms already distinguish sections of the original text.
                        scores[i] += 0.012
                if text.startswith(("Bugs —", "Trivia —")) and not re.search(r"bug|glitch|trivia|漏洞|趣闻", query, re.I):
                    scores[i] -= 0.035
                if source.stale:
                    scores[i] -= 0.025
                if attributes:
                    scores[i] += 0.04 if reference.supports(attributes, text) else -0.04
                if source.author == NOTES and (not named_articles or source.key in named_articles):
                    terms = reference.overlap(query, [source.title, *source.aliases], text)
                    if terms or (attributes and reference.supports(attributes, text)):
                        scores[i] += 0.035 + min(terms, 3) * 0.012
        order = sorted(scores, key=lambda i: -scores[i])
        if self.profiled and mode == "reranked" and self.ranker and len(order) > 1:
            pool = order[:reranker.LIMIT]
            texts = [f"{self.docs[i][0].title}: {self.docs[i][1]}" for i in pool]
            try:
                logits = self.ranker.score(query, texts)
            except Exception:
                logger.exception("Reranking failed, retaining hybrid order")
                self.ranker = None
            else:
                # Preserve explicit item names and unit constraints. Compare logits
                # only within this query and do not promote unretrieved passages.
                combined = {i: scores[i] + 0.007 * float(logit) for i, logit in zip(pool, logits, strict=True)}
                order[:len(pool)] = sorted(pool, key=lambda i: -combined[i])
        # A long first request can crowd the second subject out of the answer
        # window. Reserve a place for a missing subquestion. Reuse
        # hybrid retrieval so each part has its own unit and article signals.
        parts = reference.questions(query) if self.profiled and mode == "reranked" and self.ranker else []
        if parts and order:
            order = self._cover_parts(kind, parts, bodies_only, eligible, order, lexical, vector_lead)
        elif (self.profiled and mode == "reranked" and self.ranker and len(named_articles) > 1
              and lexical and lexical[0] in order[:reranker.LIMIT] and lexical[0] not in order[:8]):
            # A comparison may have one shared predicate and no explicit split.
            order.remove(lexical[0])
            order.insert(7, lexical[0])
        if self.profiled and passages:
            return [self.docs[i] for i in order]
        matches = {}
        for i in order:
            s, passage = self.docs[i]
            matches.setdefault(s.key, (s, passage))
        if self.profiled:
            return list(matches.values())
        # Generic words like "turn" also match dozens of unrelated factions.
        # Prefer an exact multiword mechanic or an explicit item name when present.
        named = [term.casefold() for term in extra if " " in term]
        exact = [(s, p) for s, p in matches.values()
                 if any(query.casefold() == name.casefold() for name in [s.title, *s.aliases])
                 or any(term in f"{s.title} {p}".casefold() for term in named)]
        results = exact or list(matches.values())
        # Bilingual faction aliases are shared by the campaign and multiplayer
        # chapters. A generic match on "tactics" often ranks the wrong one first.
        if kind == "guide":
            multiplayer = bool(re.search(r"多人|对战|PVP|multiplayer", query, re.I))
            campaign = bool(re.search(r"战役|大地图|campaign", query, re.I))
            if multiplayer != campaign:
                chapter = " / Multiplayer" if multiplayer else " / Campaign"
                focused = [pair for pair in matches.values() if chapter in pair[0].title
                           and any(a.casefold() in query.casefold() for a in pair[0].aliases)]
                results = focused + [pair for pair in results if pair not in focused]
        return results

    def _cover_parts(self, kind, parts, bodies_only, eligible, order, lexical, vector_lead):
        """Balance full-question and independent clause matches within the eight-passage page."""
        indexes = {(self.docs[i][0].key, self.docs[i][1]): i for i in eligible}

        def ranked(text, mode):
            hits = self.search(kind, text, [], bodies_only=bodies_only, passages=True, mode=mode)
            return [indexes[s.key, p] for s, p in hits[:reranker.LIMIT] if not s.stale]

        groups, leads, confirmed = [], [], []
        protect = set()
        for part in parts:
            hits = ranked(part, "hybrid")
            if self.embedder and re.search(r"[\u4e00-\u9fff]", part):
                semantic, words = ranked(part, "vector"), ranked(part, "keyword")
                agreed = [i for i in semantic[:2] if i in words]
                hits = agreed + [i for i in hits if i not in agreed]
                # A Chinese alias in the setup can hide an unnamed object in the
                # question. English evidence may have no lexical overlap at all.
                if vector_lead in semantic[:3]:
                    leads.append(vector_lead)
                leads.extend(semantic[:1])
                confirmed.extend(i for i in lexical[:2] if i in words[:2])
                focus = re.split(r"[，,。]", part)[-1]
                focused = ranked(focus, "vector") if focus != part and len(focus) >= 6 else []
                confirmed.extend(i for i in focused[:2] if i in words)
                protect.update(agreed + words[:1] + focused[:1])
            groups.append(hits[:3])
        reserved = [group[i] for i in range(3) for group in groups if i < len(group)]
        order = list(dict.fromkeys([*order[:6], *reserved, *order[6:]]))
        if not leads:
            return order
        # Keep the strongest joint matches and protect individual facts already
        # on the page. Both search and answers must agree on article pagination.
        anchors = [i for i in order[:8] if i in protect]
        additions = list(dict.fromkeys([*leads, *anchors, *confirmed]))
        # Only use a third slot if two slots cannot accommodate the evidence.
        keep = 5 if len(set(additions).difference(order[:6])) > 2 else 6
        return list(dict.fromkeys([*order[:keep], *additions, *order[keep:]]))


@lru_cache(maxsize=1 + len(PROFILES))
def _open(path: Path, modified: int, threads: int, app_id: int) -> CommunityIndex:
    with np.load(path, allow_pickle=False) as data:
        header = json.loads(str(data["header"]))
        if header.get("appId", WARHAMMER_ID) != app_id:
            raise ValueError("Community snapshot belongs to a different game.")
        vectors = data["vectors"].astype(np.float32)
    sources = [Source(**row) for row in header["sources"]]
    embedder = local_embedder(str(path.parent), threads=threads) if header["model"] else None
    if embedder and (embedder.name != header["model"] or len(vectors) != sum(len(s.passages) for s in sources)):
        embedder = None
    ranker = reranker.local(str(path.parent)) if app_id in PROFILES else None
    return CommunityIndex(sources, header["syncedAt"], vectors, embedder, app_id=app_id, ranker=ranker)


def current(model_dir: str, *, threads: int = 0, app_id: int = WARHAMMER_ID) -> CommunityIndex | None:
    path = Path(model_dir) / _filename(app_id)
    try:
        return _open(path, path.stat().st_mtime_ns, threads, app_id)
    except FileNotFoundError:
        return None
