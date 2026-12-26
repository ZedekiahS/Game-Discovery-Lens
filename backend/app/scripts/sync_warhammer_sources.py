"""Refresh the Warhammer III community index without touching the patch database."""
from collections import Counter
import json

from app.config import get_settings
from app.services.embeddings import local_embedder
from app.services.patch_notes.community_import import fetch_community
from app.services.patch_notes.source_store import save
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.steam import SteamError
from app.services.patch_notes.store import CATALOG
from app.services.patch_notes.workshop import fetch_mods


def digests() -> list[Source]:
    rows = json.loads((CATALOG / "warhammer-digests.json").read_text(encoding="utf-8"))
    return [Source(kind="guide", **row) for row in rows]


def main() -> None:
    directory = get_settings().model_dir
    try:
        sources = [*fetch_community(), *fetch_mods()]
    except SteamError as error:
        raise SystemExit(f"{error}. Keeping the previous snapshot.") from error
    if {s.kind for s in sources} != {"wiki", "guide", "mod"}:
        raise ValueError("Incomplete source fetch. Keeping the previous snapshot.")
    sources.extend(digests())
    print(f"Indexing {dict(Counter(s.kind for s in sources))}, {sum(len(s.passages) for s in sources)} passages")
    embedder = local_embedder(directory)
    save(directory, sources, embedder)
    print("Published Warhammer III community index:", embedder.name if embedder else "keywords only")


if __name__ == "__main__":
    main()
