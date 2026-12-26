"""Import the official patch notes from Steam. Run it again whenever a new patch is out."""
from __future__ import annotations

import argparse
import sys
import time

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.database import SessionLocal
from app.services.embeddings import LocalEmbedder, local_embedder
from app.services.patch_notes import profile_import, warhammer_import
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.steam import SteamError, fetch_announcements
from app.services.patch_notes.store import GAME, GAMES, PatchGame, load_index, save_posts, save_vectors


def sync(db: Session, model_dir: str, *, game: PatchGame = GAME, vectors: bool = True,
         include_details: bool = False, scheduled: bool = False) -> None:
    print(f"Fetching the announcements of {game.name} from Steam ...", flush=True)
    announcements = fetch_announcements(game.app_id)
    if game.app_id == warhammer_import.APP_ID:
        announcements = [a for a in announcements if warhammer_import.release_of(a.title, a.content)]
        if not any(warhammer_import.release_of(a.title, a.content).branch == "main" for a in announcements):
            raise SteamError("No numbered Warhammer III patches found in the Steam feed.")
        if any(not a.content.strip() for a in announcements):
            raise SteamError("An official Warhammer III announcement has no content.")
        if include_details:
            print("Fetching the linked Creative Assembly release notes ...", flush=True)
            # The scheduled check keeps the original historical supplements.
            # Revisit recent ones to capture corrections and transient failures.
            cutoff = time.time() - 90 * 86400 if scheduled else 0
            details = warhammer_import.fetch_details(a for a in announcements if a.timestamp >= cutoff)
            print(f"Retrieved {len(details)} official articles.", flush=True)
            announcements.extend(details)
    elif profile := PROFILES.get(game.app_id):
        releases = [(a, r) for a in announcements if (r := profile_import.release_of(profile, a.title))]
        if not any(r.branch == "main" for _, r in releases):
            raise SteamError(f"No stable {game.name} release found in the Steam feed.")
        if any(not a.content.strip() for a, _ in releases):
            raise SteamError(f"An official {game.name} announcement has no content.")
        announcements = [a for a, _ in releases]
    saved = save_posts(db, game.app_id, announcements, commit=not scheduled)
    translated = sum(bool(a.content_zh) for a in announcements)
    print(f"{saved.total} posts stored: {len(saved.added)} new, {len(saved.edited)} edited, {translated} with Chinese text.")
    for title in saved.edited:
        print(f"  Edited since the last import: {title}")
    if scheduled:
        # Publish the notes and their vectors together. A failed encode rolls
        # back this transaction on closing the scheduler's session.
        embedder = local_embedder(model_dir, threads=2)
        if embedder is not None:
            save_vectors(db, load_index(db, game), embedder)
        else:
            print("No local embedding model, publishing keyword search only.", file=sys.stderr)
            db.commit()
        return
    if not vectors:
        return
    print(f"Loading the embedding model (about 240 MB on the first run) into {model_dir} ...", flush=True)
    try:
        embedder = LocalEmbedder(model_dir, download=True)
    except Exception as error:  # the download can fail in many ways; keyword search still works
        print(f"The model is unavailable, so questions are answered by keyword search only: {error}", file=sys.stderr)
        return
    index = load_index(db, game)
    print("Embedding new changes ...", flush=True)
    print(f"{save_vectors(db, index, embedder)} new passages embedded, {len(set(index.passages))} in total.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-id", type=int, choices=GAMES, default=GAME.app_id, help="Steam app to import")
    parser.add_argument("--include-details", action="store_true", help="also import linked Warhammer III release notes")
    parser.add_argument("--no-vectors", action="store_true", help="skip the model and search by keywords only")
    args = parser.parse_args()
    if args.include_details and args.app_id != warhammer_import.APP_ID:
        parser.error("--include-details requires --app-id 1142710")
    with SessionLocal() as db:
        try:
            sync(db, get_settings().model_dir, game=GAMES[args.app_id],
                 vectors=not args.no_vectors, include_details=args.include_details)
        except SteamError as error:
            sys.exit(f"{error}\nNothing was changed. Stored patch notes keep working.")


if __name__ == "__main__":
    main()
