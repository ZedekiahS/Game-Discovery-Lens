"""Fetch a game's official announcements from Steam. No key is needed.

The news API only returns English. The store page itself loads the developer's own translations
from a second endpoint, which is public but undocumented: if it goes away, posts are still
imported and answers quote the English text only.
"""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
import logging
import urllib.parse
import urllib.request

NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
EVENTS_URL = "https://store.steampowered.com/events/ajaxgetadjacentpartnerevents/"
OFFICIAL_FEED = "steam_community_announcements"
LANG_ENGLISH, LANG_SCHINESE = 0, 6
PAGE_SIZE = 100
TIMEOUT_SECONDS = 60
logger = logging.getLogger(__name__)


class SteamError(RuntimeError):
    pass


@dataclass(frozen=True)
class Announcement:
    gid: str
    title: str
    title_zh: str | None
    url: str
    timestamp: int
    content: str
    content_zh: str


def get_json(url: str, params: dict[str, object]) -> dict:
    try:
        with urllib.request.urlopen(f"{url}?{urllib.parse.urlencode(params)}", timeout=TIMEOUT_SECONDS) as response:
            return json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise SteamError(f"Steam request failed: {error}") from error


def fetch_announcements(app_id: int) -> list[Announcement]:
    """Every official post, oldest first, with the official Chinese text where there is one."""
    posts = _fetch_english(app_id)
    try:
        translations = _fetch_translations(app_id)
    except (SteamError, KeyError, TypeError) as error:
        logger.warning("Official translations unavailable, importing English only: %s", error)
        translations = []
    return [_announcement(app_id, post, translations) for post in sorted(posts, key=lambda p: p["date"])]


def _fetch_english(app_id: int) -> list[dict]:
    posts: dict[str, dict] = {}
    params: dict[str, object] = {"appid": app_id, "count": PAGE_SIZE, "maxlength": 0, "feeds": OFFICIAL_FEED}
    while True:
        try:
            page = get_json(NEWS_URL, params)["appnews"]["newsitems"]
        except KeyError as error:
            raise SteamError(f"Steam returned an unexpected news format: missing {error}") from error
        new = [item for item in page if item["gid"] not in posts]
        posts.update((item["gid"], item) for item in new)
        if len(page) < PAGE_SIZE or not new:
            # Third-party articles share this API; only the developer's own feed counts.
            return [p for p in posts.values() if p.get("feedname") == OFFICIAL_FEED]
        params["enddate"] = min(item["date"] for item in page)


def _fetch_translations(app_id: int) -> list[dict]:
    """The English and Chinese body of each store event, joined by the event's id."""
    def events(language: int) -> dict[str, dict]:
        params = {"appid": app_id, "count_before": 0, "count_after": PAGE_SIZE, "lang_list": f"{language}_{LANG_ENGLISH}"}
        return {event["gid"]: event for event in get_json(EVENTS_URL, params)["events"]}

    english, chinese = events(LANG_ENGLISH), events(LANG_SCHINESE)
    return [
        {
            "gid": gid,
            "title": event["announcement_body"]["headline"].strip(),
            "date": event["rtime32_start_time"],
            "chinese": chinese.get(gid, {}).get("announcement_body", {}),
        }
        for gid, event in english.items()
    ]


def _announcement(app_id: int, post: dict, translations: list[dict]) -> Announcement:
    # The two endpoints use different ids for the same post, so match title and day.
    match = next(
        (t for t in translations if t["title"] == post["title"].strip() and abs(t["date"] - post["date"]) < 86400),
        None,
    )
    body = match["chinese"] if match else {}
    # Without a translation Steam silently returns the English text again.
    translated = body.get("language") == LANG_SCHINESE
    return Announcement(
        gid=post["gid"],
        title=post["title"],
        title_zh=body["headline"].strip("\u200b ") if translated else None,
        url=f"https://store.steampowered.com/news/app/{app_id}/view/{match['gid']}" if match else post["url"],
        timestamp=post["date"],
        content=post["contents"],
        content_zh=body["body"] if translated else "",
    )
