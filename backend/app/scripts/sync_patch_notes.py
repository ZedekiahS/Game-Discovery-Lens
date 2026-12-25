"""Import the official patch notes from Steam. Run it again whenever a new patch is out."""
from __future__ import annotations

import argparse
import sys

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import SessionLocal
from app.services.embeddings import LocalEmbedder
from app.services.patch_notes.steam import SteamError, fetch_announcements
from app.services.patch_notes.store import GAME, load_index, save_posts, save_vectors


def sync(db: Session, model_dir: str, *, vectors: bool = True) -> None:
    print(f"Fetching the announcements of {GAME.name} from Steam ...", flush=True)
    announcements = fetch_announcements(GAME.app_id)
    saved = save_posts(db, GAME.app_id, announcements)
    translated = sum(bool(a.content_zh) for a in announcements)
    print(f"{saved.total} posts stored: {len(saved.added)} new, {len(saved.edited)} edited, {translated} with Chinese text.")
    for title in saved.edited:
        print(f"  Edited since the last import: {title}")
    if not vectors:
        return
    print(f"Loading the embedding model (about 240 MB on the first run) into {model_dir} ...", flush=True)
    try:
        embedder = LocalEmbedder(model_dir, download=True)
    except Exception as error:  # the download can fail in many ways; keyword search still works
        print(f"The model is unavailable, so questions are answered by keyword search only: {error}", file=sys.stderr)
        return
    index = load_index(db)
    print("Embedding new changes ...", flush=True)
    print(f"{save_vectors(db, index, embedder)} new passages embedded, {len(set(index.passages))} in total.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-vectors", action="store_true", help="skip the model and search by keywords only")
    args = parser.parse_args()
    with SessionLocal() as db:
        try:
            sync(db, get_settings().model_dir, vectors=not args.no_vectors)
        except SteamError as error:
            sys.exit(f"{error}\nNothing was changed. Stored patch notes keep working.")


if __name__ == "__main__":
    main()
