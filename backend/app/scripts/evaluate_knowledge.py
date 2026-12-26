"""Run a fixed question set against a loopback API or rescore its saved JSONL responses."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from urllib.request import ProxyHandler, Request, build_opener

from app.services.patch_notes.knowledge import CATALOG
from app.services.patch_notes.community_import import _NoRedirects

FIXTURE = CATALOG.parents[1] / "tests/fixtures/knowledge-questions.json"


def targets(questions: list[dict]) -> dict[str, str]:
    """Freeze evidence identity and the paragraph within its article, independently of model output."""
    articles = {}
    imports = set()
    passages = json.loads(FIXTURE.with_name("knowledge-wiki-passages.json").read_text(encoding="utf-8"))
    for app_id in {q["appId"] for q in questions}:
        catalog = json.loads((CATALOG / "knowledge" / f"{app_id}.json").read_text(encoding="utf-8"))
        config = catalog.get("mediawiki") or catalog.get("snapshot") or {}
        for page in config.get("pages", []):
            prefix = "wiki" if page["kind"] == "wiki" else "body"
            imports.add(f"{prefix}:{app_id}:{page['id']}")
        for row in catalog["notes"]:
            prefix = "wiki" if row["kind"] == "wiki" else "body"
            articles[f"{prefix}:{app_id}:{row['id']}"] = row["passages"]
    anchors = {}
    for q in questions:
        if not q["key"]:
            continue
        if q["key"] in imports and q["patterns"]:
            # Upstream text stays outside Git. Pin the reviewed paragraph, not just an item name.
            for pattern in q["patterns"]:
                re.compile(pattern, re.I)
            digest = q.get("sha256") or passages[q["id"]]["sha256"]
            if not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ValueError(f"{q['id']}: invalid paragraph hash")
            anchors[q["id"]] = digest
            continue
        evidence = articles[q["key"]][q["passage"] - 1]
        if not q["patterns"] or not all(re.search(p, evidence, re.I) for p in q["patterns"]):
            raise ValueError(f"{q['id']}: expected facts missing from source")
        anchors[q["id"]] = hashlib.sha256(evidence.encode()).hexdigest()
    return anchors


def run(questions: list[dict], path: Path, port: int) -> None:
    opener = build_opener(ProxyHandler({}), _NoRedirects)

    def post(route, payload):
        url = f"http://127.0.0.1:{port}/api/patch-notes/sources/{route}"
        req = Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        with opener.open(req, timeout=90) as response:
            return json.load(response)

    # Never replace the baseline by mistake. Do not count transport failures as refusals.
    with path.open("x", encoding="utf-8") as log:
        for q in questions:
            data = {k: q[k] for k in ("appId", "kind", "query")}
            cards = post("search", data)["results"]
            reply = post("summary", dict(data, language=q["language"]))
            json.dump(dict(id=q["id"], cards=cards, reply=reply), log, ensure_ascii=False)
            log.write("\n")
            log.flush()
            print(q["id"], reply.get("method") or ("answer" if reply["text"] else "-"), flush=True)


def grade(question: dict, anchor: str, cards: list[dict], reply: dict) -> dict[str, int]:
    answer = (reply.get("text") or "").strip()
    quote = (reply.get("quote") or "").strip()
    key = reply.get("key")
    if not question["key"]:
        return {"unsupported": 1, "refused": int(not answer and not quote and not key)}
    patterns = question["patterns"]
    found = [card["key"] == question["key"] and not card.get("stale")
             and hashlib.sha256(card["excerpt"].encode()).hexdigest() == anchor
             for card in cards]
    cited = bool(answer and quote and any(hit and not card.get("stale") and card["key"] == key
                                         and quote in card["excerpt"] for hit, card in zip(found, cards)))
    correct = (cited and all(re.search(p, answer, re.I) and re.search(p, quote, re.I) for p in patterns))
    return dict(supported=1, top1=int(any(found[:1])), top3=int(any(found[:3])),
                answered=int(bool(answer)), cited=int(cited), grounded=int(correct))


def score(questions: list[dict], rows: list[dict]) -> dict:
    if len({q["id"] for q in questions}) != len(questions) or (
        [r["id"] for r in rows] != [q["id"] for q in questions]
    ):
        raise ValueError("Missing, duplicated or reordered evaluation cases")
    anchors = targets(questions)
    counts = Counter()
    missed, methods = [], Counter()
    for q, row in zip(questions, rows, strict=True):
        reply = row["reply"]
        result = grade(q, anchors.get(q["id"], ""), row["cards"], reply)
        counts.update(result)
        if reply.get("text"):
            methods[reply.get("method") or "legacy"] += 1
        if not (result.get("grounded") or result.get("refused")):
            missed.append(q["id"])
    return dict(counts=dict(counts), methods=dict(methods), missed=missed)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--port", type=int, default=8000)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", type=Path, help="Run search and summary and record responses locally")
    mode.add_argument("--score", type=Path, help="Read a previously recorded JSONL file")
    args = parser.parse_args()
    raw = args.fixture.read_bytes()
    questions = json.loads(raw)
    print("Question set SHA-256", hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest())
    targets(questions)
    if args.save:
        run(questions, args.save, args.port)
    rows = [json.loads(line) for line in (args.save or args.score).read_text(encoding="utf-8").splitlines()]
    print(json.dumps(score(questions, rows), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
