"""Evaluate Warhammer III retrieval and cited answers on the frozen Steam question set.

Run after python -m app.scripts.sync_patch_notes --app-id 1142710. The Docker image
omits the test fixtures, so pass --fixture - and pipe the JSON on standard input there.
No question, evidence or answer is sent to a generation provider.

Hit@k requires at least one matching passage in the first k. Complete@5 requires
every requested passage, including both branches for beta-to-live comparisons.
Version checks the primary citation's version and branch. Cited checks all required
passages in the answer. Refusals are reported separately on unsupported questions.
Generated prose is outside the scope of this evaluation.
"""
from __future__ import annotations

import argparse
from datetime import UTC, date, datetime, time
import json
from pathlib import Path
import sys

from app.config import get_settings
from app.db.database import SessionLocal
from app.services.embeddings import local_embedder
from app.services.patch_notes.answer import Answer, Answerer
from app.services.patch_notes.index import PatchIndex, Record
from app.services.patch_notes.store import WARHAMMER, attach_vectors, load_index
from app.services.patch_notes.warhammer import search

FIXTURE = Path(__file__).resolve().parents[3] / "tests/fixtures/warhammer-questions.json"


def evidence_ids(records: list[Record], question: dict) -> list[set[int]]:
    """An excerpt can occur in both the highlights and the full list of changes."""
    targets = []
    for key in question["evidence"]:
        ids = {
            r.id for r in records
            if r.post.version == key["version"] and r.post.branch == key["branch"]
            and key["quote"].casefold() in r.text.casefold()
        }
        if not ids:
            raise ValueError(f"{question['id']} has no matching announcement entry for {key}")
        targets.append(ids)
    return targets


def retrieval_score(ranked: list[Record], targets: list[set[int]]) -> tuple[bool, bool, bool]:
    first_five = {record.id for record in ranked[:5]}
    first = bool(ranked) and any(ranked[0].id in ids for ids in targets)
    return first, any(first_five & ids for ids in targets), all(first_five & ids for ids in targets)


def answer_score(answer: Answer, evidence: list[dict], targets: list[set[int]]) -> tuple[bool, bool]:
    if answer.status != "answered":
        return False, False
    primary = next((item for item in answer.items if item.id == answer.answer_id), None)
    version = primary is not None and any(
        primary.version == f"v{key['version']}" and primary.branch == key["branch"] for key in evidence
    )
    cited = {item.id for item in answer.items}
    return version, all(cited & ids for ids in targets)


def report(index: PatchIndex, groups: list[dict], show_misses: bool = False) -> None:
    questions = [q for group in groups for q in group["questions"]]
    try:
        targets = {q["id"]: evidence_ids(index.records, q) for q in questions}
    except ValueError as error:
        sys.exit(str(error))
    supported = [q for q in questions if q["evidence"]]
    unsupported = [q for q in questions if not q["evidence"]]
    print(f"{len(index.posts)} releases, {len(index.records)} entries, {len(questions)} questions")
    for mode in (("keyword", "vector", "hybrid") if index.mode == "hybrid" else ("keyword",)):
        scores = {}
        for q in supported:
            ranked = search(index, q["question"], mode=mode)
            scores[q["id"]] = retrieval_score(ranked, targets[q["id"]])
        first, five, complete = (sum(column) for column in zip(*scores.values(), strict=True))
        print(f"{mode:8} hit@1 {first}/{len(scores)}, hit@5 {five}/{len(scores)}, complete@5 {complete}/{len(scores)}")
        if show_misses:
            print("  incomplete at five:", ", ".join(i for i, result in scores.items() if not result[2]) or "none")

    answerer = Answerer(index)
    answers = {q["id"]: answerer.answer(q["question"]) for q in questions}
    scores = {q["id"]: answer_score(answers[q["id"]], q["evidence"], targets[q["id"]]) for q in supported}
    version, cited = (sum(column) for column in zip(*scores.values(), strict=True))
    refused = [q["id"] for q in unsupported if answers[q["id"]].status == "not_found"]
    print(f"{index.mode} answers: version {version}/{len(supported)}, cited {cited}/{len(supported)}, "
          f"correct refusals {len(refused)}/{len(unsupported)}")
    for group in groups:
        ids = [q["id"] for q in group["questions"]]
        missed = [i for i in ids if not (scores[i][1] if i in scores else i in refused)]
        print(f"  {group['name']}: {len(ids) - len(missed)}/{len(ids)}")
        if show_misses and missed:
            print("    missed:", ", ".join(missed))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE, help="question file, or - for standard input")
    parser.add_argument("--keywords-only", action="store_true", help="evaluate without the local vector model")
    parser.add_argument("--show-misses", action="store_true", help="show question IDs for missed evidence or refusals")
    args = parser.parse_args()
    fixture = json.loads(sys.stdin.buffer.read() if args.fixture == Path("-") else args.fixture.read_bytes())
    until = datetime.combine(date.fromisoformat(fixture["until"]), time.max, UTC)
    with SessionLocal() as db:
        index = load_index(db, game=WARHAMMER, until=until)
        if not index.posts:
            sys.exit("No Warhammer III patches. Run python -m app.scripts.sync_patch_notes --app-id 1142710 first.")
        if not args.keywords_only and not attach_vectors(db, index, local_embedder(get_settings().model_dir)):
            sys.exit("Missing model or patch vectors. Sync with vectors or explicitly pass --keywords-only.")
    report(index, fixture["sets"], args.show_misses)


if __name__ == "__main__":
    main()
