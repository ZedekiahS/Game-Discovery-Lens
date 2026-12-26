"""Compare four passage rankers on a pinned question set, optionally running local RAG."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import logging
from pathlib import Path
import re
from time import perf_counter

import numpy as np

from app.config import get_settings
from app.scripts.evaluate_generation import _ProviderFailure, read_log
from app.scripts.evaluate_knowledge import targets
from app.services.patch_notes import source_store, source_writer
from app.services.patch_notes.warhammer import _terms
from app.services.patch_notes.writer import local_enabled

MODES = ("keyword", "vector", "hybrid", "reranked")
DEPTHS = (1, 3, 5, 20)


def load_cases(paths: list[Path]) -> tuple[list[dict], str]:
    raw = [p.read_bytes().replace(b"\r\n", b"\n") for p in paths]
    cases = [q for data in raw for q in json.loads(data)]
    if not cases or len({q["id"] for q in cases}) != len(cases):
        raise ValueError("Empty suite or duplicate case IDs")
    anchors = targets(cases)
    targets([{**q, **q["second"]} for q in cases if "second" in q])
    for q in cases:
        q["sha256"] = anchors.get(q["id"], "")
    return cases, hashlib.sha256(b"\0".join(raw)).hexdigest()


def identity(key: str, excerpt: str) -> list[str]:
    return [key, hashlib.sha256(excerpt.encode()).hexdigest()]


def usable(card: dict) -> bool:
    return not card["stale"] and card["status"] != "outdated"


def grade_answer(expected: list[dict], cards: list[dict], reply: dict) -> dict:
    text = (reply.get("text") or "").strip()
    citations = reply.get("citations") or []
    if not expected:
        refused = not (text or reply.get("quote") or reply.get("key") or citations)
        return dict(unsupported=1, refused=int(refused))
    evidence = []
    for citation in citations or [reply]:  # Legacy answers expose only key and quote.
        quote = (citation.get("quote") or "").strip()
        matching = [c for c in cards if usable(c) and c["key"] == citation.get("key")
                    and quote and quote in c["excerpt"]
                    and (not citations or all(citation.get(k) == c[k] for k in ("title", "url", "excerpt")))]
        claim = citation.get("claim", text)
        if not matching or not claim or claim not in text:
            return dict(supported=1, answered=int(bool(text)), grounded=0)
        evidence.extend((identity(c["key"], c["excerpt"]), quote, claim) for c in matching)

    def supported(t: dict) -> bool:
        return any(key == [t["key"], t["sha256"]] and all(
            re.search(p, quote, re.I) and re.search(p, claim, re.I) for p in t["patterns"]
        ) for key, quote, claim in evidence)

    passed = text and usable(cards[0]) and (len(expected) == 1 or len(citations) >= 2) and all(map(supported, expected))
    return dict(supported=1, answered=int(bool(text)), grounded=int(bool(passed)))


def latency(samples: list[float]) -> dict:
    return dict(mean=round(float(np.mean(samples)), 2), p50=round(float(np.median(samples)), 2),
                p95=round(float(np.percentile(samples, 95)), 2))


def score(cases: list[dict], rows: list[dict], digest: str) -> dict:
    if ([r["id"] for r in rows] != [q["id"] for q in cases]
            or any(r["suite"] != digest for r in rows) or len({"reply" in r for r in rows}) != 1):
        raise ValueError("Partial run, mismatched suite or inconsistent answer mode")
    ranks = {m: {"single": Counter(), "multi": Counter()} for m in MODES}
    answers = {g: Counter() for g in ("single", "multi", "negative")}
    methods, misses = Counter(), []
    for q, row in zip(cases, rows, strict=True):
        expected = [q, q["second"]] if "second" in q else ([q] if q["key"] else [])
        group = ("negative", "single", "multi")[len(expected)]
        if expected:
            for mode in MODES:
                ranking = row["ranking"][mode]
                counts = ranks[mode][group]
                counts["n"] += 1
                for k in DEPTHS:
                    hit = all([t["key"], t["sha256"]] in ranking[:k] for t in expected)
                    counts[f"top{k}"] += int(hit)
        if "reply" in row:
            reply = row["reply"]
            result = grade_answer(expected, row["cards"], reply)
            answers[group].update(result)
            if reply.get("text"):
                methods[reply["method"]] += 1
            if not (result.get("grounded") or result.get("refused")):
                misses.append(q["id"])
    for mode in MODES:
        ranks[mode]["ms"] = latency([r["ms"][mode] for r in rows])
    report = dict(suite=digest, n=len(rows), retrieval=ranks)
    if "reply" in rows[0]:
        report.update(answers=answers, methods=methods, missed=misses,
                      answerMs=latency([r["ms"]["answer"] for r in rows]))
    return report


def run(cases: list[dict], digest: str, path: Path, answers: bool) -> None:
    from app.api import warhammer_sources as api
    from app.db.database import SessionLocal

    settings = get_settings()
    if answers and not local_enabled(settings):
        raise ValueError("Local generation is disabled")
    games = {}
    for app_id in sorted({q["appId"] for q in cases}):
        index = source_store.current(settings.model_dir, threads=2, app_id=app_id)
        if not index or index.embedder is None or index.ranker is None:
            raise ValueError(f"{app_id}: missing index, encoder or local reranker")
        with SessionLocal() as db:
            games[app_id] = index, api._archive(db, app_id)
    handler = _ProviderFailure(level=logging.WARNING)
    source_writer.logger.addHandler(handler)
    try:
        with path.open("x", encoding="utf-8") as log:
            for q in cases:
                index, archive = games[q["appId"]]
                extra = _terms(archive.index, q["query"]) if archive else []
                row = dict(id=q["id"], suite=digest, ranking={}, ms={})
                for mode in MODES:
                    start = perf_counter()
                    matches = index.search(q["kind"], q["query"], extra, passages=True, mode=mode)
                    row["ms"][mode] = (perf_counter() - start) * 1000
                    if index.ranker is None:
                        raise RuntimeError("Reranking failed; refusing to score hybrid fallback")
                    row["ranking"][mode] = [identity(s.key, text) if not s.stale else None
                                            for s, text in matches[:max(DEPTHS)]]
                if answers:
                    start = perf_counter()
                    cards = [api._passage(archive, s, t) for s, t in matches[:api.PAGE_SIZE]]
                    row["cards"] = [asdict(card) for card in cards]
                    reply, method = source_writer.Summary(), None
                    if cards and usable(row["cards"][0]):
                        reply, method = source_writer.answer_cards(q["appId"], q["query"], q["language"], cards, settings)
                    row["ms"]["answer"] = (perf_counter() - start) * 1000
                    row["reply"] = {**asdict(reply), "method": method}
                print(json.dumps(row, ensure_ascii=False), file=log, flush=True)
                print(q["id"], flush=True)
    finally:
        source_writer.logger.removeHandler(handler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, action="append", required=True)
    parser.add_argument("--answers", action="store_true", help="Also run the production answer path")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", type=Path)
    mode.add_argument("--score", type=Path)
    args = parser.parse_args()
    cases, digest = load_cases(args.fixture)
    if args.save:
        run(cases, digest, args.save, args.answers)
    print(json.dumps(score(cases, read_log(args.save or args.score), digest), indent=2))


if __name__ == "__main__":
    main()
