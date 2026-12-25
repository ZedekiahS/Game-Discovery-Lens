"""Download English Steam reviews and store tags for the games in games.json.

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=4, help="pages of 100 reviews per game")
    parser.add_argument("--pause", type=float, default=1.0, help="seconds between requests")
    parser.add_argument("--only", nargs="*", help="game keys to fetch")
    args = parser.parse_args()

    games = json.loads((HERE / "games.json").read_text(encoding="utf-8"))
    (DATA / "raw").mkdir(parents=True, exist_ok=True)

    items = fetch_store_items([appid for appid, _, _ in games.values()])
    for key, (appid, expected, _) in games.items():
        actual = items.get(appid, {}).get("name") or ""
        # Steam appends marks and edition names, as in "Darkest Dungeon®".
        if not actual.casefold().startswith(expected.casefold()):
            raise SystemExit(f"{key}: app {appid} should be {expected!r}, but Steam says {actual!r}")
    (DATA / "store_items.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")

    for key, (appid, name, _) in games.items():
        target = DATA / "raw" / f"{key}.json"
        if target.exists() or (args.only and key not in args.only):
            continue
        started = time.perf_counter()
        reviews = fetch_reviews(appid, args.pages, args.pause)
        target.write_text(json.dumps(reviews, ensure_ascii=False), encoding="utf-8")
        print(f"{name}: {len(reviews)} reviews in {time.perf_counter() - started:.1f}s", flush=True)


if __name__ == "__main__":
    main()
