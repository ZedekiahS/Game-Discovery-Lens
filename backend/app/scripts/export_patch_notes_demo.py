"""Save the answers to the example questions for the frontend's demo mode, which has no backend."""
from __future__ import annotations

import json
from pathlib import Path
import sys

from app.api.patch_notes import get_status, imported
from app.db.database import SessionLocal
from app.schemas import PatchAnswerOut

DATA = Path(__file__).resolve().parents[3] / "frontend/src/data"


def main() -> None:
    examples = json.loads((DATA / "patchNotesExamples.json").read_text(encoding="utf-8"))
    with SessionLocal() as db:
        status, answerer = get_status(db), imported(db)
    if status.searchMode != "hybrid":
        sys.exit("The embedding model is missing. Run python -m app.scripts.sync_patch_notes first.")
    answers = []
    for question in examples:
        chinese, english = answerer.answer(question["zh"]), answerer.answer(question["en"])
        # Demo mode stores one answer for both languages, so they have to agree.
        if (chinese.status, chinese.headline) != (english.status, english.headline):
            sys.exit(f"The languages disagree:\n  {question['zh']}  {chinese.headline.zh}\n  {question['en']}  {english.headline.zh}")
        answers.append({
            "question": question,
            "answer": PatchAnswerOut.model_validate(chinese).model_dump(mode="json", by_alias=True),
        })
    demo = {"status": {**status.model_dump(mode="json"), "summaries": False}, "answers": answers}
    path = DATA / "patchNotesDemo.json"
    path.write_text(json.dumps(demo, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(answers)} answers written to {path}")


if __name__ == "__main__":
    main()
