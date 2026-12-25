"""Write the sentences for load.js: short ones from reviews, from beyond the part that is stored.

They read like what people type, and none is in the database, so no search is an exact match.
"""

import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.reviews import clean  # noqa: E402

COUNT = 10_000


def main() -> None:
    data = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))
    written = [query[language] for query in data["queries"] for language in ("zh", "en")]
    found = set()
    for path in sorted((ROOT / "tools/vibe-index/data/raw").glob("*.json")):
        for review in json.loads(path.read_text(encoding="utf-8")):
            text = clean.plain(review["review"] or "")
            parts = [part.strip(" -*•\t") for part in clean.SENTENCE_END.split(text)]
            found |= {part for part in parts[30:] if 5 <= len(clean.WORD.findall(part)) <= 15 and len(part) <= 100}
    sentences = sorted(found)
    random.Random(1).shuffle(sentences)
    (HERE / "data").mkdir(exist_ok=True)
    (HERE / "data" / "sentences.json").write_text(json.dumps(written + sentences[:COUNT], ensure_ascii=False), encoding="utf-8")
    print(f"{len(written) + min(COUNT, len(sentences))} sentences, for example: {sentences[:3]}")


if __name__ == "__main__":
    main()
