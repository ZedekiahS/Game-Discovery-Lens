"""Publish one configured game's releases and community evidence without restarting the API."""
from __future__ import annotations

import argparse
from pathlib import Path

from app.config import get_settings
from app.db.database import SessionLocal
from app.scripts.sync_patch_notes import sync
from app.services.embeddings import local_embedder
from app.services.patch_notes import source_store
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.knowledge_catalog import CATALOG, load_sources
from app.services.patch_notes.knowledge_import import fetch_sources
from app.services.patch_notes.store import GAMES, PatchGame


def refresh_sources(directory: str, game: PatchGame) -> list[str]:
    snapshot = source_store.current(directory, app_id=game.app_id, threads=2)
    warnings = []
    sources = fetch_sources(game.app_id, snapshot.sources if snapshot else {}, warnings,
                            cache_dir=Path(directory) / "wiki-cache" / str(game.app_id))
    source_store.save(directory, sources, local_embedder(directory, threads=2), snapshot, app_id=game.app_id)
    print(f"{game.name}: published {len(sources)} articles, {sum(len(s.passages) for s in sources)} passages.")
    return sorted(set(warnings))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-id", type=int, choices=PROFILES, required=True)
    game = GAMES[parser.parse_args().app_id]
    load_sources(CATALOG, PROFILES[game.app_id])  # Validate both inputs before starting the official import.
    directory = get_settings().model_dir
    with SessionLocal() as db:
        sync(db, directory, game=game, scheduled=True)
    if warnings := refresh_sources(directory, game):
        print("Partial coverage:", ", ".join(warnings))


if __name__ == "__main__":
    main()
