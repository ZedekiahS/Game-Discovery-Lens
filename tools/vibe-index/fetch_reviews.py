"""Download English Steam reviews for the games in games.json.

Uses IUserReviewsService/GetAppReviews: Valve retired store.steampowered.com/appreviews
in October 2026. No API key is needed. Finished games are skipped, so a stopped run resumes.
Reviewer identities are not stored.
"""

import argparse
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
API = "https://api.steampowered.com"
KEPT_FIELDS = ("recommendationid", "review", "voted_up", "votes_up", "votes_funny", "timestamp_created")


def call(path: str, payload: dict, attempts: int = 6) -> dict:
    url = f"{API}/{path}/v1/?" + urllib.parse.urlencode({"input_json": json.dumps(payload)})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return json.load(response)["response"]
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500:
                raise
            time.sleep(2 ** (attempt + 1))
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"gave up on {path} after {attempts} attempts")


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


def fetch_reviews(appid: int, pages: int, pause: float) -> list[dict]:
    reviews, cursor = {}, "*"
    for _ in range(pages):
        response = call(
            "IUserReviewsService/GetAppReviews",
            {
                "appid": appid,
                "filter": 0,  # helpful first
                "day_range": 0,  # any age
                "languages": ["english"],
                "purchase_type": 1,  # Steam and non-Steam copies
                "num_per_page": 100,
                "cursor": cursor,
            },
        )
        page = response.get("reviews", [])
        before = len(reviews)
        for review in page:
            reviews[review["recommendationid"]] = {key: review.get(key) for key in KEPT_FIELDS}
        time.sleep(pause)
        if len(reviews) == before or response.get("cursor") in (None, cursor):
            break
        cursor = response["cursor"]
    return list(reviews.values())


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
    parser.add_argument("--pages", type=int, default=4, help="pages of 100 reviews per game")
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
