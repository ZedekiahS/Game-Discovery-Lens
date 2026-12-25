"""Download English Steam reviews for the games in games.json.

Uses IUserReviewsService/GetAppReviews: Valve retired store.steampowered.com/appreviews
in October 2026. No API key is needed. Finished games are skipped, so a stopped run resumes.
Reviewer identities are not stored.
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "backend"))

from app.services.reviews.steam import PAGES, call, fetch_reviews  # noqa: E402

DATA = HERE / "data"


def fetch_store_items(appids: list[int]) -> dict[int, dict]:
    items = {}
    for start in range(0, len(appids), 50):
        response = call(
            "IStoreBrowseService/GetItems",
            {
                "ids": [{"appid": appid} for appid in appids[start : start + 50]],
                "context": {"language": "english", "country_code": "US"},
                "data_request": {"include_tag_count": 20},
            },
        )
        for item in response["store_items"]:
            items[item.get("appid") or item["id"]] = {"name": item.get("name"), "tags": item.get("tags", [])}
    return items


def fetch_game(game: dict, pages: int, pause: float) -> bool:
    """Returns whether anything had to be downloaded."""
    target = DATA / "raw" / f"{game['appId']}.json"
    if target.exists():
        return False
    started = time.perf_counter()
    reviews = fetch_reviews(game["appId"], pages, pause)
    # Write in one step, so that a stopped run never leaves half a file behind.
    partial = target.with_suffix(".part")
    partial.write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")
    partial.rename(target)
    print(f"{game['name']}: {len(reviews)} reviews in {time.perf_counter() - started:.1f}s", flush=True)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=PAGES, help="pages of 100 reviews per game")
    parser.add_argument("--pause", type=float, default=0.6, help="seconds between requests of one worker")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()

    games = json.loads((HERE / "games.json").read_text(encoding="utf-8"))
    (DATA / "raw").mkdir(parents=True, exist_ok=True)
    items = fetch_store_items([game["appId"] for game in games])
    missing = [game["name"] for game in games if not items.get(game["appId"], {}).get("name")]
    if missing:
        raise SystemExit(f"Steam does not know these app ids any more: {missing}")
    with ThreadPoolExecutor(args.workers) as pool:
        jobs = [pool.submit(fetch_game, game, args.pages, args.pause) for game in games]
        downloaded = [job.result() for job in jobs]
    if any(downloaded):
        # The app shows this date next to the reviews.
        (DATA / "fetched_on.txt").write_text(f"{datetime.now(timezone.utc):%Y-%m-%d}\n", encoding="utf-8")


if __name__ == "__main__":
    main()
