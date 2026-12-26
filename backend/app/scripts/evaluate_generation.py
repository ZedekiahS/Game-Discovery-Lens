"""Measure local generation without the product's extractive shortcut or fallback."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import logging
from pathlib import Path

from app.config import get_settings
from app.scripts.evaluate_knowledge import grade, score, targets
from app.services.patch_notes import source_store, source_writer
from app.services.patch_notes.writer import local_enabled


def _card(q: dict, digest: str | None, directory: str) -> dict:
    if digest:
        index = source_store.current(directory, app_id=q["appId"])
        source = index.sources[q["key"]]
        if source.kind != q["kind"] or source.stale:
            raise ValueError(f"{q['id']}: unavailable evidence")
        for text in source.passages:
            if hashlib.sha256(text.encode()).hexdigest() == digest:
                return {"key": source.key, "title": source.title, "excerpt": text}
        raise ValueError(f"{q['id']}: paragraph changed, review the fixture")

    # For negatives, provide a real distractor. Never signal that a question has no answer.
    from app.api.warhammer_sources import Search, search
    from app.db.database import SessionLocal

    with SessionLocal() as db:
        results = search(Search(appId=q["appId"], kind=q["kind"], query=q["query"]), db).results
    if not results or results[0].stale or results[0].status == "outdated":
        raise ValueError(f"{q['id']}: no eligible search result")
    card = results[0]
    return {"key": card.key, "title": card.title, "excerpt": card.excerpt}


class _ProviderFailure(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        # The serving code converts transport/schema failures to empty answers.
        # They must not count as correct refusals in this experiment.
        raise RuntimeError(record.getMessage())


def evaluate(questions: list[dict], path: Path, mode: str, replay: list[dict] | None) -> list[dict]:
    settings = get_settings()
    if not local_enabled(settings):
        raise ValueError("Enable the local model before running the generation benchmark")
    anchors = targets(questions)
    if replay is not None and [q["id"] for q in questions] != [row["id"] for row in replay]:
        raise ValueError("Mismatched replay cases")
    rows = []
    handler = _ProviderFailure(level=logging.WARNING)
    source_writer.logger.addHandler(handler)
    try:
        with path.open("x", encoding="utf-8") as out:
            for i, q in enumerate(questions):
                digest = anchors.get(q["id"]) if mode == "fixed" else None
                if replay is None:
                    card = _card(q, digest, settings.model_dir)
                else:
                    prior = replay[i]
                    if prior["mode"] != mode or prior["model"] != settings.warhammer_model:
                        raise ValueError("Replay requires the same mode and model")
                    card, = prior["cards"]
                case = [q["appId"], q["query"], q["language"], card]
                fingerprint = hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()
                if replay is not None and fingerprint != replay[i]["input"]:
                    raise ValueError(f"{q['id']}: generation input changed")
                if digest and (q["key"] != card["key"] or
                               digest != hashlib.sha256(card["excerpt"].encode()).hexdigest()):
                    raise ValueError(f"{q['id']}: wrong fixed evidence")
                # No expected terms, correct sentence index or labels go to the model.
                reply = source_writer.summarize(q["query"], q["language"], [(card["key"], card["excerpt"])],
                                                settings, titles={card["key"]: card["title"]})
                row = dict(id=q["id"], mode=mode, model=settings.warhammer_model, input=fingerprint,
                           cards=[card], reply={**asdict(reply), "method": "deepseek" if reply.text else None})
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                print(q["id"], "generated" if reply.text else "empty", flush=True)
    finally:
        source_writer.logger.removeHandler(handler)
    return rows


def report(questions: list[dict], rows: list[dict]) -> dict:
    if not rows or len({(r["mode"], r["model"]) for r in rows}) != 1:
        raise ValueError("Cannot mix models or evidence modes")
    if any(r["reply"].get("method") != ("deepseek" if r["reply"]["text"] else None) for r in rows):
        raise ValueError("Mixed or extractive answers cannot be scored as generation")
    result = score(questions, rows)
    for metric in ("top1", "top3"):
        result["counts"].pop(metric, None)
    result["model"] = rows[0]["model"]
    result["mode"] = rows[0]["mode"]
    anchors = targets(questions)
    correct = [r for q, r in zip(questions, rows, strict=True)
               if grade(q, anchors.get(q["id"], ""), r["cards"], r["reply"]).get("grounded")]
    result["correctVerbatim"] = sum(r["reply"]["text"].strip() == r["reply"]["quote"].strip() for r in correct)
    result["correctReworded"] = len(correct) - result["correctVerbatim"]
    return result


def read_log(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--mode", choices=["fixed", "retrieved"], default="fixed")
    parser.add_argument("--replay", type=Path, help="Reuse only the evidence cards of an earlier run")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save", type=Path)
    group.add_argument("--score", type=Path)
    args = parser.parse_args()
    data = args.fixture.read_bytes().replace(b"\r\n", b"\n")
    print("Question set SHA-256", hashlib.sha256(data).hexdigest())
    questions = json.loads(data)
    if args.score:
        rows = read_log(args.score)
        if args.replay:
            parser.error("--replay requires --save")
    else:
        rows = evaluate(questions, args.save, args.mode, read_log(args.replay) if args.replay else None)
    print(json.dumps(report(questions, rows), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
