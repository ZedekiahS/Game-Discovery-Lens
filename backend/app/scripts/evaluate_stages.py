"""Trace retrieval, generation and verification in one offline RAG run."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from app.scripts import evaluate_rag as rag
from app.scripts.evaluate_rag import grade_answer, identity, load_cases, read_log, usable
from app.services.patch_notes import source_writer as writer


def run(cases: list[dict], digest: str, path: Path, answers: bool = True) -> None:
    """Observe the serial evaluator only. Never send targets or traces to the model."""
    if not answers:
        raise ValueError("Stage evaluation requires answers")
    context, verify = writer._context, writer.verified
    trace = dict(context=[], attempts=[])

    def selected(*args, **kwargs):
        cards = context(*args, **kwargs)
        trace["context"] = [identity(c.key, c.excerpt) for c in cards]
        return cards

    def observe(generate):
        def generate_once(*args, **kwargs):
            start = perf_counter()
            result = generate(*args, **kwargs)
            elapsed = (perf_counter() - start) * 1000
            reply = result[0] if isinstance(result, tuple) else result
            trace["attempts"].append(dict(candidate=asdict(reply), accepted=None,
                                          generationMs=elapsed, verificationMs=0))
            return result
        return generate_once

    def checked(query, cards, reply, *args, **kwargs):
        attempt = trace["attempts"][-1]
        if attempt["candidate"] != asdict(reply):
            raise RuntimeError("Untraced verification input")
        start = perf_counter()
        accepted = verify(query, cards, reply, *args, **kwargs)
        attempt.update(accepted=accepted, verificationMs=(perf_counter() - start) * 1000)
        return accepted

    def serialize(value):
        # evaluate_rag serializes exactly one final Summary per row, even on
        # early abstention. Reset there so a skipped question never inherits a trace.
        nonlocal trace
        data = asdict(value)
        if isinstance(value, writer.Summary):
            data["stages"] = trace
            trace = dict(context=[], attempts=[])
        return data

    with (patch.object(writer, "_context", selected),
          patch.object(writer, "answer", observe(writer.answer)),
          patch.object(writer, "_generate_claims", observe(writer._generate_claims)),
          patch.object(writer, "verified", checked),
          patch.object(rag, "asdict", serialize)):
        rag.run(cases, digest, path, answers)


def _stages(q, row):
    reply = row["reply"].copy()
    trace = reply.pop("stages")
    reply.pop("method")
    cards, context, attempts = row["cards"], trace["context"], trace["attempts"]
    page = [identity(c["key"], c["excerpt"]) if not c["stale"] else None for c in cards]
    available = [key for key, c in zip(page, cards) if usable(c)]
    if page != row["ranking"]["reranked"][:8] or any(item not in available for item in context):
        raise ValueError(f"{q['id']}: inconsistent retrieval trace")
    approved = [a["candidate"] for a in attempts if a["accepted"] is True]
    if approved != ([reply] if reply["text"] else []):
        raise ValueError(f"{q['id']}: inconsistent final answer and verification")

    counts = Counter(n=1, answered=int(bool(reply["text"])),
                     generated=int(any(a["candidate"]["text"] for a in attempts)),
                     verified=int(any(a["accepted"] is not None for a in attempts)))
    if not q["key"]:
        counts.update(grade_answer([], cards, reply))
        return "negative", counts
    targets = [q, q["second"]] if "second" in q else [q]
    group = "single" if len(targets) == 1 else ("cross" if q["key"] != q["second"]["key"] else "same")
    expected = [[t["key"], t["sha256"]] for t in targets]
    good = [a for a in attempts if grade_answer(targets, cards, a["candidate"])["grounded"]]
    checked = any(a["accepted"] is not None for a in good)
    top = all(t in available for t in expected)
    selected = all(t in context for t in expected)
    if good and not selected:
        raise ValueError(f"{q['id']}: grounded candidate outside recorded context")
    grounded = grade_answer(targets, cards, reply)["grounded"]
    # Count questions, not attempts. A duplicate or late retry may never
    # reach the verifier and is not evidence of a false rejection.
    counts.update(top8=int(top), context=int(selected), groundedCandidate=int(bool(good)),
                  grounded=grounded, lostRetrieval=int(not top), lostContext=int(top and not selected),
                  lostGeneration=int(selected and not good), lostUnchecked=int(bool(good) and not checked),
                  lostVerification=int(checked and not grounded))
    return group, counts


def score(cases: list[dict], rows: list[dict], digest: str) -> dict:
    report = rag.score(cases, rows, digest)
    counts = {group: Counter() for group in ("single", "same", "cross", "negative")}
    by_language = {}
    times = {"generationMs": [], "verificationMs": []}
    for q, row in zip(cases, rows, strict=True):
        if "stages" not in row.get("reply", {}):
            raise ValueError(f"{q['id']}: missing stage trace")
        group, metrics = _stages(q, row)
        counts[group].update(metrics)
        if group in ("cross", "negative"):
            groups = by_language.setdefault(q["language"], {"cross": Counter(), "negative": Counter()})
            groups[group].update(metrics)
        for field, samples in times.items():
            samples.append(sum(a[field] for a in row["reply"]["stages"]["attempts"]))
    report["stages"] = counts
    report["stagesByLanguage"] = by_language
    report.update({k: rag.latency(v) for k, v in times.items()})
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, action="append", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", type=Path)
    mode.add_argument("--score", type=Path)
    args = parser.parse_args()
    cases, digest = load_cases(args.fixture)
    if args.save:
        run(cases, digest, args.save)
    print(json.dumps(score(cases, read_log(args.save or args.score), digest), indent=2))


if __name__ == "__main__":
    main()
