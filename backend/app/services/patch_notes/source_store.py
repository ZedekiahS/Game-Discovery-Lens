"""Local community search. Raw third-party text stays in the model volume, outside Git."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime
from functools import lru_cache
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import numpy as np

from app.services.embeddings import DIMENSIONS, Embedder, local_embedder
from app.services.patch_notes.index import Keywords, RRF_K
from app.services.patch_notes.source_types import Source, SourceKind
from app.services.patch_notes.tokens import tokens

FILENAME = "warhammer-community.npz"
KINDS = ("wiki", "guide", "mod")
DOMAINS = {"steamcommunity.com", "totalwarwarhammer.fandom.com", "www.reddit.com"}
FILLER = set(tokens("what when how who where is are can does did should the a of to on at in an and for this that it"))


def documents(sources: list[Source]) -> list[tuple[Source, str]]:
    return [(s, passage) for s in sources for passage in s.passages]


def save(model_dir: str, sources: list[Source], embedder: Embedder | None) -> None:
    """Publish text and its aligned vectors together, only after a successful build."""
    if {s.kind for s in sources} != set(KINDS) or len({s.key for s in sources}) != len(sources):
        raise ValueError("Missing source category or duplicate record. Previous snapshot unchanged.")
    for s in sources:
        urls = [urlsplit(url) for url in (s.url, *s.requirements.values())]
        if not s.title or not s.passages or not all(p.strip() for p in s.passages):
            raise ValueError(f"Empty community material: {s.key}")
        if any(u.scheme != "https" or u.hostname not in DOMAINS for u in urls):
            raise ValueError(f"Unexpected source URL for {s.key}")
    texts = [f"{s.title}: {passage}" for s, passage in documents(sources)]
    vectors = embedder.encode(texts) if embedder else np.empty((0, DIMENSIONS))
    header = json.dumps({
        "syncedAt": datetime.now(UTC).date().isoformat(),
        "sources": [asdict(s) for s in sources],
        "model": embedder.name if embedder else "",
    }, ensure_ascii=False)
    folder = Path(model_dir)
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=folder, prefix="wh3-", suffix=".tmp", delete=False) as file:
        np.savez_compressed(file, header=header, vectors=vectors.astype(np.float16))
    Path(file.name).replace(folder / FILENAME)


class CommunityIndex:
    def __init__(self, sources: list[Source], synced_at: str, vectors: np.ndarray, embedder: Embedder | None):
        self.sources = {s.key: s for s in sources}
        self.synced_at = synced_at
        self.docs = documents(sources)
        self.vectors = vectors
        self.embedder = embedder
        self.keywords = Keywords([tokens(" ".join([s.title, *s.aliases, text])) for s, text in self.docs])

    def search(self, kind: SourceKind, query: str, extra: list[str]) -> list[tuple[Source, str]]:
        """Rank within the requested source type and keep one best excerpt per article."""
        if not query:
            return [(s, s.passages[0]) for s in self.sources.values() if s.kind == kind]
        words = [word for word in tokens(" ".join([query, *extra])) if word not in FILLER]
        eligible = [i for i, (s, _) in enumerate(self.docs) if s.kind == kind]
        allowed = set(eligible)
        lexical = [i for i in self.keywords.ranking(words) if i in allowed]
        scores: dict[int, float] = defaultdict(float)
        for rank, i in enumerate(lexical):
            scores[i] += 1 / (RRF_K + rank)
        if self.embedder and eligible:
            questions = [query, " ".join(extra)] if extra else [query]
            cosines = (self.vectors[eligible] @ self.embedder.encode(questions).T).max(axis=1)
            for rank, pos in enumerate(np.argsort(-cosines, kind="stable")):
                if cosines[pos] < 0.55:
                    break
                scores[eligible[pos]] += 1 / (RRF_K + rank)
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
        matches = {}
        for i in sorted(scores, key=lambda i: -scores[i]):
            s, passage = self.docs[i]
            matches.setdefault(s.key, (s, passage))
        # Generic words like "turn" also match dozens of unrelated factions.
        # Prefer an exact multiword mechanic or an explicit item name when present.
        named = [term.casefold() for term in extra if " " in term]
        exact = [(s, p) for s, p in matches.values()
                 if any(query.casefold() == name.casefold() for name in [s.title, *s.aliases])
                 or any(term in f"{s.title} {p}".casefold() for term in named)]
        return exact or list(matches.values())


@lru_cache(maxsize=1)
def _open(path: Path, modified: int) -> CommunityIndex:
    with np.load(path, allow_pickle=False) as data:
        header = json.loads(str(data["header"]))
        vectors = data["vectors"].astype(np.float32)
    sources = [Source(**row) for row in header["sources"]]
    embedder = local_embedder(str(path.parent)) if header["model"] else None
    if embedder and (embedder.name != header["model"] or len(vectors) != sum(len(s.passages) for s in sources)):
        embedder = None
    return CommunityIndex(sources, header["syncedAt"], vectors, embedder)


def current(model_dir: str) -> CommunityIndex | None:
    path = Path(model_dir) / FILENAME
    try:
        return _open(path, path.stat().st_mtime_ns)
    except FileNotFoundError:
        return None
