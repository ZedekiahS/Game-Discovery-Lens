"""Load Steam reviews into PostgreSQL, sentence by sentence, for searching them by meaning.

Each game is saved when it is done, so the script can be stopped and started again.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, date, datetime
import json
from multiprocessing import get_context
import os
from pathlib import Path
import time

import numpy as np

from app.config import get_settings
from app.db.database import SessionLocal, engine
from app.services.embeddings import COMPACT, LocalEmbedder
from app.services.reviews import store
from app.services.reviews.clean import review_sentences
from app.services.reviews.steam import fetch_reviews
from app.services.reviews.titles import own_title_pattern
from app.services.vibe_search import VibeGame, get_vibe_index

# From this many games on, building the index again is faster than adding to it.
REBUILD_FROM = 50

embedder: LocalEmbedder


def best_known_first(games: list[VibeGame]) -> list[VibeGame]:
    """Order games by how often reviews of other games name them, so that a small import is still useful."""
    named = Counter()
    for game in games:
        named.update(game.mentions)
    return sorted(games, key=lambda game: (-named[game.app_id], game.app_id))


def start_worker(model_dir: str) -> None:
    global embedder
    # One process per core with one thread each embeds more per second than one process with many threads.
    embedder = LocalEmbedder(model_dir, weights=COMPACT, threads=1)


def prepare(app_id: int, name: str, raw: Path | None) -> tuple[int, date, list[dict], np.ndarray]:
    """Fetch, clean and embed the reviews of one game."""
    if raw:
        path = raw / f"{app_id}.json"
        reviews = json.loads(path.read_text(encoding="utf-8"))
        fetched_on = datetime.fromtimestamp(path.stat().st_mtime, UTC).date()
    else:
        reviews, fetched_on = fetch_reviews(app_id), datetime.now(UTC).date()
    rows, outcome = review_sentences(reviews)
    # A game's own title would pull its sentences towards the words in the title.
    own_title = own_title_pattern(name)
    return outcome["kept"], fetched_on, rows, embedder.encode([own_title.sub("this game", row["text"]) for row in rows])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", type=int, help="only this many games, best known first (default: all 500)")
    parser.add_argument("--refresh", action="store_true", help="load games again that are already stored")
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1), help="processes, about 400 MB each")
    parser.add_argument("--index-memory", default="2GB", help="PostgreSQL maintenance_work_mem while building the index")
    parser.add_argument("--raw", type=Path, help="read reviews saved by tools/vibe-index instead of downloading them")
    args = parser.parse_args()

    model_dir = get_settings().model_dir
    print(f"Loading the embedding models (about 360 MB on the first run) into {model_dir} ...", flush=True)
    LocalEmbedder(model_dir, download=True)  # for the questions
    LocalEmbedder(model_dir, download=True, weights=COMPACT)  # for the reviews

    games = best_known_first(list(get_vibe_index().games.values()))[: args.games]
    with SessionLocal() as db:
        stored = set() if args.refresh else store.imported_games(db)
        todo = [game for game in games if game.app_id not in stored]
        print(f"{len(games) - len(todo)} games are already stored, {len(todo)} to load.", flush=True)
        if len(todo) >= REBUILD_FROM:
            store.drop_index(engine)
        started, total = time.perf_counter(), 0
        # Spawned, because onnxruntime does not survive a fork.
        with ProcessPoolExecutor(args.workers, get_context("spawn"), start_worker, (model_dir,)) as pool:
            jobs = {pool.submit(prepare, game.app_id, game.name, args.raw): game for game in todo}
            for done, job in enumerate(as_completed(jobs), 1):
                game, (reviews, fetched_on, rows, vectors) = jobs.pop(job), job.result()
                store.save_game(db, game.app_id, reviews, fetched_on, rows, vectors)
                total += len(rows)
                elapsed = time.perf_counter() - started
                print(f"[{done}/{len(todo)}] {game.name}: {len(rows)} sentences "
                      f"({total / elapsed:.0f} per second, {elapsed / 60:.1f} min)", flush=True)
    print("Building the search index ...", flush=True)
    started = time.perf_counter()
    store.build_index(engine, args.index_memory, args.workers)
    print(f"Done in {time.perf_counter() - started:.0f} seconds.")


if __name__ == "__main__":
    main()
