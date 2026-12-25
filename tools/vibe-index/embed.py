"""Clean each game's reviews, split them into sentences and embed them. One file per game, resumable."""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from embedder import Embedder

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from app.services.reviews.clean import review_sentences  # noqa: E402
from app.services.reviews.titles import own_title_pattern  # noqa: E402

DATA = HERE / "data"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait", action="store_true", help="keep going while fetch_reviews.py is still downloading")
    args = parser.parse_args()
    games = json.loads((HERE / "games.json").read_text(encoding="utf-8"))
    (DATA / "embedded").mkdir(parents=True, exist_ok=True)
    embedder = Embedder()
    while True:
        todo = [game for game in games if not (DATA / "embedded" / f"{game['appId']}.npy").exists()]
        ready = [game for game in todo if (DATA / "raw" / f"{game['appId']}.json").exists()]
        for game in ready:
            started = time.perf_counter()
            reviews = json.loads((DATA / "raw" / f"{game['appId']}.json").read_text(encoding="utf-8"))
            rows, dropped = review_sentences(reviews)
            own_title = own_title_pattern(game["name"])
            texts = [own_title.sub("this game", row["text"]) for row in rows]
            vectors = embedder.encode(texts) if texts else np.zeros((0, 384), dtype=np.float32)
            stem = DATA / "embedded" / str(game["appId"])
            stem.with_suffix(".json").write_text(json.dumps({"rows": rows, "dropped": dropped}, ensure_ascii=False), encoding="utf-8")
            np.save(stem.with_suffix(".npy"), vectors.astype(np.float16))
            print(f"{game['name']}: {len(rows)} sentences in {time.perf_counter() - started:.1f}s", flush=True)
        if len(todo) == len(ready) or not args.wait:
            break
        if not ready:
            time.sleep(5)


if __name__ == "__main__":
    main()
