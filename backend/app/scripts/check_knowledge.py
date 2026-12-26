"""Check a game catalog and preview Steam release titles entirely offline."""
import argparse
from collections import Counter
from pathlib import Path

from app.services.patch_notes.knowledge_catalog import CATALOG, load_profiles, load_sources
from app.services.patch_notes.profile_import import release_of


def check(catalog: Path, app_id: int | None = None, titles: tuple[str, ...] = ()) -> None:
    games = load_profiles(catalog)
    if app_id is not None and app_id not in games:
        raise ValueError(f"{app_id}: no profile in {catalog}")
    for game in games.values():
        if app_id is not None and app_id != game.app_id:
            continue
        data = load_sources(catalog, game)
        provider = next((k for k in ("mediawiki", "snapshot") if k in data), "notes-only")
        remote = data.get(provider, {}).get("pages", [])
        counts = Counter(item["kind"] for item in [*data["notes"], *remote])
        print(f"{game.app_id} {game.name}: {counts['wiki']} wiki, {counts['guide']} guide, "
              f"{len(data['notes'])} notes, {len(remote)} remote ({provider})")
        for title in titles:
            release = release_of(game, title)
            result = f"{release.branch} {release.version}" if release else "ignored"
            print(f"  {result} | {title}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=CATALOG, help="Directory containing knowledge-games.json")
    parser.add_argument("--app-id", type=int, help="Check one game's sources, still checking the whole registry")
    parser.add_argument("--title", action="append", default=[], help="Try a Steam title (repeatable)")
    args = parser.parse_args()
    try:
        check(args.catalog, args.app_id, tuple(args.title))
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
