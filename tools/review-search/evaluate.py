"""Check whether any-sentence search finds fitting games, with players' Steam tags as the judge.

queries.json holds 48 sentences in Chinese and English, each with the tags a fitting game should have:
one tag from every group. The search never sees tags. Settings were chosen on half of the sentences;
--held-out reports the other half.

Run with the backend's Python, after app.scripts.sync_reviews and tools/vibe-index/fetch_reviews.py.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import get_settings  # noqa: E402
from app.db.database import SessionLocal  # noqa: E402
from app.services.embeddings import review_embedder  # noqa: E402
from app.services.reviews.search import search_reviews  # noqa: E402
from app.services.vibe_search import get_vibe_index  # noqa: E402

TOP = 5


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--held-out", action="store_true", help="report the half that no setting was chosen on")
    parser.add_argument("--show", action="store_true", help="print the games found for each sentence")
    args = parser.parse_args()
    data = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))
    tags = json.loads((ROOT / "tools/vibe-index/data/store_tags.json").read_text())
    ids, index = data["tagIds"], get_vibe_index()
    embedder = review_embedder(get_settings().model_dir)
    queries = [query for query in data["queries"] if query["heldOut"] == args.held_out]
    fitting = [{app for app in index.games
                if all(any(str(ids[tag]) in tags.get(str(app), {}) for tag in group) for group in query["tags"])} for query in queries]
    print(f"{len(queries)} sentences; a random game fits {sum(map(len, fitting)) / len(queries) / len(index.games):.2f} of the time")
    with SessionLocal() as db:
        for language in ("en", "zh"):
            hits = []
            for query, fits in zip(queries, fitting, strict=True):
                found = search_reviews(db, embedder, index, query[language])
                hits.append(sum(game["appId"] in fits for game in found) / TOP)
                if args.show:
                    print(f"  {hits[-1]:.1f}  {query[language]}: " + ", ".join(game["name"] for game in found))
            print(f"{language}: {sum(hits) / len(hits):.3f} of the first {TOP} games fit; "
                  f"{sum(hit > 0 for hit in hits)} of {len(hits)} sentences found at least one")


if __name__ == "__main__":
    main()
