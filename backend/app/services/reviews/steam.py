"""Read player reviews from Steam's official API. No key is needed.

Valve retired store.steampowered.com/appreviews in October 2026; this is its replacement.
"""

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.steampowered.com"
PAGES = 4
PAGE_SIZE = 100
# Reviewer identities are not kept.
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
        except (OSError, http.client.HTTPException, ValueError):
            pass
        time.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"gave up on {path} after {attempts} attempts")


def fetch_reviews(app_id: int, pages: int = PAGES, pause: float = 0.6) -> list[dict]:
    """The most helpful English reviews of any age."""
    reviews, cursor = {}, "*"
    for _ in range(pages):
        response = call("IUserReviewsService/GetAppReviews", {
            "appid": app_id,
            "filter": 0,  # helpful first
            "day_range": 0,  # any age
            "languages": ["english"],
            "purchase_type": 1,  # Steam and non-Steam copies
            "num_per_page": PAGE_SIZE,
            "cursor": cursor,
        })
        before = len(reviews)
        for review in response.get("reviews", []):
            reviews[review["recommendationid"]] = {key: review.get(key) for key in KEPT_FIELDS}
        time.sleep(pause)
        if len(reviews) == before or response.get("cursor") in (None, cursor):
            break
        cursor = response["cursor"]
    return list(reviews.values())
