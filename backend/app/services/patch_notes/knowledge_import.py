"""Catalogued bilingual notes and optional MediaWiki chapters for one Steam game."""
from dataclasses import replace
from datetime import date
import json
import logging
import re
import time
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request

from app.services.patch_notes.community_import import _ERRORS, _WikiText, _http, _passages
from app.services.patch_notes.knowledge import CATALOG, PROFILES
from app.services.patch_notes.source_types import Source

logger = logging.getLogger(__name__)
NOTES = "Game Discovery Lens · bilingual notes / 双语整理"
LICENSE = "https://creativecommons.org/licenses/by-nc-sa/3.0/"


def _request(host: str, action: str, **params) -> dict:
    query = urlencode(dict(action=action, format="json", formatversion=2, **params))
    request = Request(f"https://{host}/api.php?{query}", headers={
        "User-Agent": "GameDiscoveryLens/1.0 (game reference importer)"})
    limit = 5 * 1024 * 1024
    with _http.open(request, timeout=18) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("MediaWiki response too large")
    return json.loads(data)[action]


def _key(app_id: int, item: dict) -> str:
    prefix = {"wiki": "wiki", "guide": "body"}[item["kind"]]
    return f"{prefix}:{app_id}:{item['id']}"


def _live(app_id: int, wiki: dict, previous: dict[str, Source]) -> list[Source]:
    host, pages = wiki["domain"], wiki["pages"]
    result = []
    for i in range(0, len(pages), 30):
        batch = pages[i:i + 30]
        listing = _request(host, "query", titles="|".join(p["title"] for p in batch), prop="revisions",
                           rvprop="timestamp|ids", meta="siteinfo", siprop="rightsinfo")
        if listing["rightsinfo"]["url"] != LICENSE:
            raise ValueError("Unverified MediaWiki license")
        articles = {p["title"]: p for p in listing["pages"]}
        for entry in batch:
            key = _key(app_id, entry)
            title = entry["title"]
            page = articles[title]
            revision = page["revisions"][0]
            oldid = int(revision["revid"])
            url = f"https://{host}/{quote(title.replace(' ', '_'), safe=':')}?oldid={oldid}"
            updated = date.fromisoformat(revision["timestamp"][:10]).isoformat()
            cached = previous.get(key)
            if cached and cached.url == url and cached.title == title:
                result.append(replace(cached, aliases=entry["aliases"], stale=False))
                continue
            if cached and updated < cached.updated:
                raise ValueError("Older MediaWiki revision")
            time.sleep(0.4)
            parsed = _request(host, "parse", oldid=oldid, prop="text|revid")
            if parsed["pageid"] != page["pageid"] or parsed["revid"] != oldid:
                raise ValueError("MediaWiki revision mismatch")
            parser = _WikiText()
            parser.feed(parsed["text"])
            parser.close()
            # History can contradict the main page. Blueprint export strings are not prose.
            passages = _passages([(heading, body) for heading, body in parser.blocks
                                  if not heading.startswith(("History", "Changelog"))
                                  and not re.search(r"\S{120}", body)])
            if not passages:
                raise ValueError(f"No article body for {title}")
            result.append(Source(kind=entry["kind"], key=key, title=title, url=url,
                                 author=f"{wiki['credit']} (CC BY-NC-SA 3.0)", updated=updated,
                                 passages=passages, aliases=entry["aliases"]))
    return result


def fetch_sources(app_id: int, previous: dict[str, Source], warnings: list[str]) -> list[Source]:
    """Keep dated editorial notes independent from remote revision availability."""
    domains = PROFILES[app_id].domains
    catalog = json.loads((CATALOG / "knowledge" / f"{app_id}.json").read_text(encoding="utf-8"))
    result = []
    for note in catalog["notes"]:
        url = urlsplit(note["url"])
        if url.scheme != "https" or url.netloc not in domains:
            raise ValueError("Unlisted source URL")
        result.append(Source(kind=note["kind"], key=_key(app_id, note), title=note["title"],
                             url=note["url"], author=NOTES, updated=date.fromisoformat(note["updated"]).isoformat(),
                             passages=note["passages"], aliases=note["aliases"]))
    if wiki := catalog.get("mediawiki"):
        if wiki["domain"] not in domains:
            raise ValueError("Unlisted MediaWiki host")
        try:
            result.extend(_live(app_id, wiki, previous))
        except _ERRORS as error:
            logger.warning("MediaWiki refresh unavailable for %s, retaining prior articles: %s", app_id, error)
            warnings.append("wiki")
            for page in wiki["pages"]:
                cached = previous.get(_key(app_id, page))
                if cached and cached.title == page["title"]:
                    result.append(replace(cached, stale=True))
    return result
