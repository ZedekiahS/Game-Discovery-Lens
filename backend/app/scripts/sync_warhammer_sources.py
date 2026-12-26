"""Refresh the Warhammer III community index without touching the patch database."""
from collections import Counter
from dataclasses import replace
import json
import os
from pathlib import Path

from app.config import get_settings
from app.services.embeddings import local_embedder
from app.services.patch_notes.community_import import fetch_community
from app.services.patch_notes.guide_import import fetch_guides
from app.services.patch_notes.source_store import current, save
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.steam import SteamError
from app.services.patch_notes.store import CATALOG
from app.services.patch_notes.workshop import fetch_mods


def digests() -> list[Source]:
    rows = json.loads((CATALOG / "warhammer-digests.json").read_text(encoding="utf-8"))
    return [Source(kind="guide", **row) for row in rows]


def refresh(directory: str) -> list[str]:
    snapshot = current(directory, threads=2)
    previous = snapshot.sources if snapshot else {}
    warnings = []
    community = fetch_community(previous)
    public = Path(os.getenv("GDL_WARHAMMER_PUBLIC_DIR") or Path(directory) / "warhammer-public")
    guides = fetch_guides(
        previous, warnings, [s for s in community if s.key.startswith("guide:")],
        steam_cache_dir=Path(directory) / "steam-guides", steam_export_dir=public / "steam-guides",
        steam_api_key=os.getenv("GDL_STEAM_WEB_API_KEY", "").strip(), tactics_file=public / "tactics.json",
    )
    # A Steam body supersedes the description, even on a subsequent rate-limited refresh.
    full = {s.url for s in guides if s.key.startswith("body:steam:")}
    sources = [s for s in community if s.url not in full]
    sources.extend(guides)
    mods = fetch_mods(previous)
    for item in mods:
        if previous.get(item.key) is item:
            warnings.append("workshop")
            item = replace(item, stale=True)
        sources.append(item)
    if {s.kind for s in sources} != {"wiki", "guide", "mod"}:
        raise ValueError("Incomplete source fetch. Keeping the previous snapshot.")
    sources.extend(digests())
    print(f"Indexing {dict(Counter(s.kind for s in sources))}, {sum(len(s.passages) for s in sources)} passages")
    embedder = local_embedder(directory, threads=2)
    save(directory, sources, embedder, snapshot)
    print("Published Warhammer III community index:", embedder.name if embedder else "keywords only")
    return sorted(set(warnings))


def main() -> None:
    try:
        warnings = refresh(get_settings().model_dir)
    except SteamError as error:
        raise SystemExit(f"{error}. Keeping the previous snapshot.") from error
    if warnings:
        print("Partial coverage:", ", ".join(warnings))


if __name__ == "__main__":
    main()
