"""Score the patch notes assistant on the question sets in tests/fixtures.

A question counts as correct only if the cited change is from the right version AND has the
right content. A question the posts do not answer counts only if the assistant says so.
Needs the posts of app.scripts.sync_patch_notes; newer ones than the answer key are ignored.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys

from app.config import get_settings
from app.db.database import SessionLocal
from app.services.embeddings import local_embedder
from app.services.patch_notes.answer import Answer, Answerer
from app.services.patch_notes.parse import plain
from app.services.patch_notes.store import attach_vectors, load_index

FIXTURE = Path(__file__).resolve().parents[3] / "tests/fixtures/patch-notes-questions.json"


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).replace("->", "→")


def wrong_keys(questions: list[dict], answerer: Answerer) -> list[str]:
    """Answer keys whose quote is not in the post they name, so a bad key cannot pass."""
    posted = {}
    for record in answerer.index.records:
        posted[record.post.version] = posted.get(record.post.version, "") + flat(plain(record.text)) + "\n"
    return [
        q["id"] for q in questions
        if q.get("quote") and not any(flat(plain(q["quote"])) in posted.get(v, "") for v in q["versions"])
    ]


def mistake(question: dict, answer: Answer, language: str) -> str | None:
    if question["expect"] == "not_found":
        return None if answer.status == "not_found" else "should have found nothing"
    if answer.status != "answered":
        return "found nothing"
    text = flat(" ".join(getattr(part, language) for part in (answer.headline, answer.when, answer.detail)))
    if not any(f"v{version}" in text for version in question["versions"]):
        return "wrong version"
    missing = [need for need in question["must"] if not any(flat(option) in text for option in need.split("|"))]
    return f"without {', '.join(missing)}" if missing else None


def compare_search(questions: list[dict], answerer: Answerer) -> None:
    """How often each kind of search alone retrieves the change that answers the question."""
    scored = [q for q in questions if q["expect"] == "answered" and q["must"]]
    for mode in ("keyword", "vector", "hybrid"):
        first = five = 0
        for q in scored:
            good = []
            for hit in answerer.rank(answerer.understander.parse(q["question"]), mode, 5):
                record, posts = hit.record, answerer.index.posts
                # Main updates restate beta changes; retrieving either finds the change.
                versions = {record.post.version} | {p.version for p in posts if p.shipped_in == record.post.id}
                if record.post.shipped_in is not None:
                    versions.add(posts[record.post.shipped_in].version)
                text = flat(plain(f"{record.text} {record.text_zh}"))
                good.append(
                    not versions.isdisjoint(q["versions"])
                    and all(any(flat(option) in text for option in need.split("|")) for need in q["must"])
                )
            first += bool(good and good[0])
            five += any(good)
        print(f"  {mode:8} first {first}/{len(scored)}, among the first five {five}/{len(scored)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--search", action="store_true", help="compare keyword, vector and hybrid search instead")
    parser.add_argument("--keywords-only", action="store_true", help="score the assistant without the embedding model")
    args = parser.parse_args()
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    with SessionLocal() as db:
        index = load_index(db, until=datetime.fromisoformat(f"{fixture['until']}T00:00:00+00:00"))
        if not index.posts:
            sys.exit("No patch notes stored. Run python -m app.scripts.sync_patch_notes first.")
        embedder = None if args.keywords_only else local_embedder(get_settings().model_dir)
        attach_vectors(db, index, embedder)
    answerer = Answerer(index)
    print(f"{len(index.records)} entries from {len(index.posts)} patches, {index.mode} search")
    for group in fixture["sets"]:
        questions = group["questions"]
        if wrong := wrong_keys(questions, answerer):
            sys.exit(f"The posts do not contain the quotes of these answer keys: {', '.join(wrong)}")
        print(f"\n{group['name']}: {group['description']}")
        if args.search:
            compare_search(questions, answerer)
            continue
        found = [(q, mistake(q, answerer.answer(q["question"]), group["language"])) for q in questions]
        for question, why in found:
            if why:
                print(f"  {question['id']} {question['question']} ({why})")
        print(f"  {sum(not why for _, why in found)}/{len(questions)} now, {group['blind']}/{len(questions)} on the first blind run")


if __name__ == "__main__":
    main()
