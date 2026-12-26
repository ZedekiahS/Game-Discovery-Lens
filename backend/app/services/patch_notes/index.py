"""Hybrid search over individual changes: keywords (BM25) and meaning (embeddings).

Everything but the vectors is derived from the stored posts in about two seconds, so the index
lives in memory and there is no second copy in the database that could go stale. A few thousand
vectors do not need a vector index: comparing all of them takes about a millisecond.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import cached_property
import hashlib
import math
import re

import numpy as np

from app.services.embeddings import Embedder
from app.services.patch_notes import profile_import, warhammer_import
from app.services.patch_notes.align import mine_names, pair_changes
from app.services.patch_notes.glossary import Entity, Manual, build_entities
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.parse import Change, Release, changes, names_in, plain, release_of, version_key
from app.services.patch_notes.tokens import tokens
from app.services.patch_notes.values import ValueChange, card_texts, stated_values, value_changes

RRF_K = 60  # the usual constant for reciprocal rank fusion
BM25_K1, BM25_B = 1.2, 0.75
_TYPED = r"(?:cards?|relics?|potions?|events?|enemy|enemies|power|boss)\b"


@dataclass(frozen=True)
class SourcePost:
    """An official announcement as stored."""

    gid: str
    title: str
    title_zh: str | None
    url: str
    timestamp: int
    content: str
    content_zh: str


@dataclass
class Post:
    id: int
    version: str | None
    branch: str  # "main" | "beta"
    date: str
    timestamp: int
    title: str
    title_zh: str | None
    url: str
    shipped_in: int | None  # the main-branch update that first contains this beta


@dataclass
class Record:
    """One change, with everything needed to cite it."""

    id: int
    post: Post
    section: str
    group: str
    kind: str
    text: str
    text_zh: str
    subjects: set[int] = field(default_factory=set)
    mentions: set[int] = field(default_factory=set)
    values: list[ValueChange] = field(default_factory=list)
    final: dict[str, str] = field(default_factory=dict)  # what the new card text states


@dataclass
class Hit:
    record: Record
    score: float
    cosine: float
    coverage: float  # share of the question's distinctive keywords found in this change


class Keywords:
    """BM25 over an inverted index."""

    def __init__(self, documents: Sequence[Sequence[str]]) -> None:
        self.words = [set(d) for d in documents]
        self._lengths = [len(d) for d in documents]
        self._average = sum(self._lengths) / max(len(documents), 1) or 1
        self._postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, document in enumerate(documents):
            for word, count in Counter(document).items():
                self._postings[word].append((i, count))

    def ranking(self, words: Sequence[str]) -> list[int]:
        total, scores = len(self.words), defaultdict(float)
        for word in dict.fromkeys(words):
            found = self._postings.get(word, [])
            idf = max(math.log((total - len(found) + 0.5) / (len(found) + 0.5)), 1e-6)
            for i, count in found:
                length = BM25_K1 * (1 - BM25_B + BM25_B * self._lengths[i] / self._average)
                scores[i] += idf * count * (BM25_K1 + 1) / (count + length)
        return sorted(scores, key=lambda i: (-scores[i], i))

    def rarity(self, word: str) -> float:
        return math.log((len(self.words) + 1) / (len(self._postings.get(word, [])) + 0.5))


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def subjects_of(text: str) -> list[str]:
    """Names the change is about, as opposed to names it merely mentions.

    "Changed **Tyranny** card: now triggers before **Bombardment**" is about Tyranny.
    """
    head = text.split("\n", 1)[0]
    before = re.split(r"[:：]", head, maxsplit=1)[0]
    return names_in(before) or names_in(head)


class PatchIndex:
    """Parsed posts, the names they use, and the search over their changes."""

    def __init__(self, sources: Sequence[SourcePost], manual: Manual, *, app_id: int = 2868840) -> None:
        self.app_id = app_id
        self.manual = manual
        self.posts: list[Post] = []
        self.records: list[Record] = []
        self._passages: list[tuple[int, str]] = []  # change id and a text to embed for it
        self._vectors: np.ndarray | None = None
        self.embedder: Embedder | None = None
        ordered = sorted(sources, key=lambda s: s.timestamp)
        if app_id == warhammer_import.APP_ID:
            self.entities, self._by_name = [], {}
            parsed = []
            details = {s.gid[3:]: s for s in ordered if s.gid.startswith("ca:")}
            for source in ordered:
                if source.gid.startswith("ca:"):
                    continue
                release = warhammer_import.release_of(source.title, source.content)
                if release:
                    en = warhammer_import.changes(source.content)
                    zh = warhammer_import.changes(source.content_zh)
                    pairs = pair_changes(en, zh)
                    if article := details.get(source.gid):
                        seen = {(c.group, c.text) for c in en}
                        for change in warhammer_import.changes(article.content):
                            if (change.group, change.text) not in seen:
                                change.source_url = article.url
                                pairs.append((change, None))
                    parsed.append((source, release, pairs))
        elif profile := PROFILES.get(app_id):
            self.entities, self._by_name = [], {}
            parsed = []
            seen = set()
            for source in ordered:
                release = profile_import.release_of(profile, source.title)
                # Steam sometimes republishes identical patch notes with distinct IDs.
                if not release or (release, source.content) in seen:
                    continue
                seen.add((release, source.content))
                en = profile_import.passages(source.content)
                zh = profile_import.passages(source.content_zh)
                if en:
                    parsed.append((source, release, pair_changes(en, zh)))
        else:
            parsed = self._translated([(s, r) for s in ordered if (r := release_of(s.title))])
        self._add_posts([(source, release) for source, release, _ in parsed])
        self._add_records([pairs for _, _, pairs in parsed])

    # ---- building -----------------------------------------------------------------------

    def _translated(
        self, patches: list[tuple[SourcePost, Release]]
    ) -> list[tuple[SourcePost, Release, list[tuple[Change, Change | None]]]]:
        """Pair each English change with its official Chinese wording and learn the names."""
        split = [(s, r, changes(s.content), changes(s.content_zh)) for s, r in patches]
        mined: dict[str, dict[str, int]] = {}
        parsed = []
        for _ in range(2):  # names learnt in the first pass correct the second (see align.py)
            parsed = [(s, r, pair_changes(en, zh, mined)) for s, r, en, zh in split]
            mined = mine_names([(en, zh) for _, _, pairs in parsed for en, zh in pairs if zh])
        # Features such as Badges are bold too, but "徽章" in a question is a topic, not a card.
        topics = {n for n, zh in mined.items() if set(zh) & set(self.manual.terms)}
        names = [n for _, _, pairs in parsed for en, _ in pairs for n in names_in(en.text)]
        self.entities: list[Entity]
        self.entities, self._by_name = build_entities(
            [n for n in names if n not in topics], mined, self.manual
        )
        return parsed

    def _add_posts(self, patches: list[tuple[SourcePost, Release]]) -> None:
        mains = [(i, r) for i, (_, r) in enumerate(patches) if r.branch == "main" and r.version]
        for i, (source, release) in enumerate(patches):
            shipped = None
            if release.branch == "beta" and release.version:
                if self.app_id == warhammer_import.APP_ID:
                    shipped = next((j for j, r in mains if j > i and r.version == release.version
                                    and warhammer_import.confirms_release(patches[j][0].content)), None)
                elif self.app_id not in PROFILES:
                    mine = version_key(release.version)
                    shipped = next((j for j, r in mains if version_key(r.version) >= mine), None)
            day = datetime.fromtimestamp(source.timestamp, UTC).date().isoformat()
            self.posts.append(Post(
                i, release.version, release.branch, day, source.timestamp,
                source.title, source.title_zh, source.url, shipped,
            ))

    def _add_records(self, translated: list[list[tuple[Change, Change | None]]]) -> None:
        names = sorted(self._by_name, key=len, reverse=True)
        finder = re.compile(r"(?<![\w'])(" + "|".join(map(re.escape, names)) + r")(?![\w])") if names else None
        documents = []
        for post, pairs in zip(self.posts, translated, strict=True):
            bold = {n for en, _ in pairs for n in names_in(en.text)}
            for en, zh in pairs:
                origin = replace(post, url=en.source_url) if en.source_url else post
                record = Record(len(self.records), origin, en.section, en.group, en.kind, en.text, zh.text if zh else "")
                if self.app_id != warhammer_import.APP_ID and self.app_id not in PROFILES:
                    if en.kind != "note":
                        record.values = value_changes(en.text)
                        record.final = stated_values(card_texts(en.text)[1])
                    self._link_names(record, finder, bold)
                self.records.append(record)
                named = [z for e in record.subjects | record.mentions for z in self.entities[e].zh]
                body = [en.group, en.section, plain(en.text), plain(record.text_zh), *named]
                documents.append(tokens(" ".join(body)))
                prefix = f"{en.group}: " if en.group else ""
                self._passages.append((record.id, prefix + plain(en.text)))
                if record.text_zh:
                    self._passages.append((record.id, plain(record.text_zh)))
        self.keywords = Keywords(documents)

    def _link_names(self, record: Record, finder: re.Pattern | None, bold: set[str]) -> None:
        explicit = subjects_of(record.text) if record.kind != "note" else []
        record.subjects = {self._by_name[n] for n in explicit if n in self._by_name}
        text = plain(record.text)
        for match in finder.finditer(text) if finder else ():
            name, entity = match[1], self._by_name[match[1]]
            if entity in record.subjects:
                continue
            # Many names are ordinary words ("Break"), so a name that is not bold needs a cue:
            # "Break card", bold elsewhere in the post, or its official translation alongside.
            if (
                f"**{name}" in record.text
                or re.match(rf"\s+{_TYPED}", text[match.end():])
                or (record.kind == "note" and name in bold)
                or any(z in record.text_zh for z in self.entities[entity].zh)
            ):
                if not explicit and record.kind != "note" and not record.subjects:
                    record.subjects.add(entity)
                else:
                    record.mentions.add(entity)

    @cached_property
    def ordinary_words(self) -> frozenset[str]:
        """Words the posts write in lower case, so they are not only names."""
        return frozenset(w for r in self.records for w in re.findall(r"(?<![\w'])[a-z]{3,}", plain(r.text)))

    # ---- vectors ------------------------------------------------------------------------

    @property
    def passages(self) -> list[str]:
        return [text for _, text in self._passages]

    def use_vectors(self, embedder: Embedder, stored: Mapping[str, np.ndarray]) -> bool:
        """Search by meaning too, if every change has a vector. Returns whether it does."""
        vectors = [stored.get(text_hash(text)) for text in self.passages]
        if not vectors or any(v is None for v in vectors):
            return False
        self._vectors, self.embedder = np.stack(vectors), embedder
        self._owners = np.array([i for i, _ in self._passages])
        self._first_row = {i: row for row, i in reversed(list(enumerate(self._owners.tolist())))}
        return True

    @property
    def mode(self) -> str:
        return "hybrid" if self._vectors is not None else "keyword"

    def cosines(self, texts: Sequence[str]) -> np.ndarray:
        """Best similarity of each change, in either language, to any of `texts`."""
        best = np.zeros(len(self.records), dtype=np.float32)
        if self._vectors is not None and texts:
            np.maximum.at(best, self._owners, (self._vectors @ self.embedder.encode(texts).T).max(axis=1))
        return best

    def similarities(self, record: Record, others: Sequence[Record]) -> np.ndarray | None:
        """How close other changes are to this one, comparing the English texts."""
        if self._vectors is None:
            return None
        rows = [self._first_row[r.id] for r in others]
        return self._vectors[rows] @ self._vectors[self._first_row[record.id]]

    # ---- search -------------------------------------------------------------------------

    def coverage(self, words: Sequence[str], record_id: int) -> float:
        """How much of the question, weighted by word rarity, this change contains."""
        weights = {w: self.keywords.rarity(w) for w in dict.fromkeys(words)}
        held = sum(v for w, v in weights.items() if w in self.keywords.words[record_id])
        return held / (sum(weights.values()) or 1)

    def search(
        self, question: str, extra: Sequence[str] = (), limit: int = 10,
        mode: str = "hybrid", allowed: set[int] | None = None,
    ) -> list[Hit]:
        """Rank changes for a question. `extra` holds English equivalents of its terms.

        `mode` is "hybrid", "keyword" or "vector"; the single modes exist for the evaluation.
        """
        words = tokens(" ".join([question, *extra]))
        cosine = self.cosines([] if mode == "keyword" else [question, *([" ".join(extra)] if extra else [])])
        rankings = []
        if mode != "vector":
            rankings.append(self.keywords.ranking(words))
        if mode != "keyword" and self._vectors is not None:
            rankings.append(np.argsort(-cosine, kind="stable").tolist())
        scores: dict[int, float] = defaultdict(float)
        for ranking in rankings:
            kept = [i for i in ranking if allowed is None or i in allowed]
            for rank, i in enumerate(kept[:200]):
                scores[i] += 1 / (RRF_K + rank + 1)
        top = sorted(scores, key=lambda i: -scores[i])[:limit]
        return [Hit(self.records[i], scores[i], float(cosine[i]), self.coverage(words, i)) for i in top]
