"""Save the answers to the example sentences for the frontend's demo mode, which has no backend."""
from __future__ import annotations

import json
from pathlib import Path
import sys

from app.api.review_search import review_search
from app.db.database import SessionLocal
from app.schemas import SearchRequest

DATA = Path(__file__).resolve().parents[3] / "frontend/src/data"


def main() -> None:
    examples = json.loads((DATA / "reviewSearchExamples.json").read_text(encoding="utf-8"))
    answers = []
    with SessionLocal() as db:
        # Each language is searched on its own, as it is with the backend.
        for sentence in (example[language] for example in examples for language in ("zh", "en")):
            answer = review_search(SearchRequest(query=sentence), db).model_dump(mode="json", by_alias=True)
            if not answer["results"]:
                sys.exit("Nothing found. Run python -m app.scripts.sync_reviews first.")
            answers.append({"sentence": sentence, "results": answer["results"]})
    path = DATA / "reviewSearchDemo.json"
    path.write_text(json.dumps({"source": answer["source"], "answers": answers}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(answers)} answers written to {path}")


if __name__ == "__main__":
    main()
