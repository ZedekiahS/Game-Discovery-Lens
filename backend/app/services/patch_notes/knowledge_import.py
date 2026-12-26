"""Catalogued bilingual notes and optional MediaWiki chapters for one Steam game."""
from dataclasses import replace
from datetime import date
import gzip
from io import BytesIO
import json
import logging
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request
import zlib

from app.services.patch_notes.community_import import _ERRORS, _WikiText, _http, _passages
from app.services.patch_notes.knowledge import CATALOG, PROFILES
from app.services.patch_notes.source_types import Source

logger = logging.getLogger(__name__)
NOTES = "Game Discovery Lens · bilingual notes / 双语整理"
LICENSE = "https://creativecommons.org/licenses/by-nc-sa/3.0/"
_FETCH_ERRORS = (*_ERRORS, EOFError, zlib.error)


def _request(host: str, action: str, *, path: str = "/api.php", **params) -> dict:
    query = urlencode(dict(action=action, format="json", formatversion=2, **params))
    request = Request(f"https://{host}{path}?{query}", headers={
        "User-Agent": "GameDiscoveryLens/1.0 (game reference importer; https://github.com/ZedekiahS/Game-Discovery-Lens)",
        "Accept-Encoding": "gzip"})
    limit = 5 * 1024 * 1024
    with _http.open(request, timeout=30) as response:
        data = response.read(limit + 1)
    if len(data) <= limit and data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=BytesIO(data)) as stream:
            data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("MediaWiki response too large")
    payload = json.loads(data)
    if not isinstance(payload[action], dict):
        raise ValueError("Invalid MediaWiki response")
    return payload[action]


def _key(app_id: int, item: dict) -> str:
    prefix = {"wiki": "wiki", "guide": "body"}[item["kind"]]
    return f"{prefix}:{app_id}:{item['id']}"


def _article(app_id, wiki, entry, page, cached, request):
    host = wiki["domain"]
    key, title = _key(app_id, entry), entry["title"]
    revision = page["revisions"][0]
    oldid = int(revision["revid"])
    if oldid < 1 or "redirect" in page:
        raise ValueError("Invalid page or redirect")
    url = f"https://{host}/{quote(title.replace(' ', '_'), safe=':')}?oldid={oldid}"
    updated = date.fromisoformat(revision["timestamp"][:10]).isoformat()
    author = f"{wiki['credit']} (CC BY-NC-SA 3.0)"
    if cached and cached.url == url and cached.title == title:
        return replace(cached, aliases=entry["aliases"], author=author, stale=False)
    if cached:
        prior = parse_qs(urlsplit(cached.url).query).get("oldid", ["0"])[0]
        if updated < cached.updated or oldid < int(prior):
            raise ValueError("Older MediaWiki revision")
    if request is _request:
        time.sleep(0.8)
    parsed = request(host, "parse", oldid=oldid, prop="text|revid", path=wiki.get("apiPath", "/api.php"))
    if parsed["pageid"] != page["pageid"] or parsed["revid"] != oldid or parsed.get("title", title) != title:
        raise ValueError("MediaWiki revision mismatch")
    parser = _WikiText()
    parser.feed(parsed["text"])
    parser.close()
    # Old patch history and exported blueprint strings cannot answer a gameplay question.
    passages = _passages([(heading, body) for heading, body in parser.blocks
                          if not heading.startswith(("History", "Changelog"))
                          and not re.search(r"\S{120}", body)])
    if not passages:
        raise ValueError(f"No article body for {title}")
    return Source(kind=entry["kind"], key=key, title=title, url=url, author=author, updated=updated,
                  passages=passages, aliases=entry["aliases"])


def _live(app_id: int, wiki: dict, previous: dict[str, Source], *, warnings=None, request=None) -> list[Source]:
    """Commit good pages independently. Never keep asking a throttled host for more pages."""
    host, pages = wiki["domain"], wiki["pages"]
    if host not in PROFILES[app_id].domains or wiki.get("apiPath", "/api.php") not in ("/api.php", "/mediawiki/api.php"):
        raise ValueError("Unlisted MediaWiki endpoint")
    request = request or _request
    published = {}
    stop = False
    for i in range(0, len(pages), 25):
        batch = pages[i:i + 25]
        try:
            listing = request(host, "query", titles="|".join(p["title"] for p in batch), prop="revisions",
                              rvprop="timestamp|ids", meta="siteinfo", siprop="rightsinfo",
                              path=wiki.get("apiPath", "/api.php"))
            if listing["rightsinfo"]["url"] != LICENSE:
                published.clear()
                raise ValueError("Unverified MediaWiki license")
            articles = {p["title"]: p for p in listing["pages"]}
        except _FETCH_ERRORS as error:
            if warnings is None:
                raise
            logger.warning("Wiki listing unavailable for %s at page %s: %s", app_id, i, error)
            break
        for entry in batch:
            key = _key(app_id, entry)
            try:
                published[key] = _article(app_id, wiki, entry, articles[entry["title"]], previous.get(key), request)
            except _FETCH_ERRORS as error:
                if warnings is None:
                    raise
                logger.warning("Wiki article %s unavailable: %s", key, error)
                if isinstance(error, OSError) and not (isinstance(error, HTTPError) and error.code == 404):
                    stop = True
                    break
        if stop:
            break
    if len(published) != len(pages) and warnings is not None:
        warnings.append("wiki")
        for entry in pages:
            key = _key(app_id, entry)
            cached = previous.get(key)
            if key not in published and cached and cached.title == entry["title"] and cached.key == key:
                published[key] = replace(cached, stale=True)
    return list(published.values())


def coverage(app_id: int, sources: list[Source]) -> dict:
    catalog = json.loads((CATALOG / "knowledge" / f"{app_id}.json").read_text(encoding="utf-8"))
    config = catalog.get("mediawiki") or catalog.get("snapshot") or {}
    wanted = {_key(app_id, page) for page in config.get("pages", [])}
    articles = [s for s in sources if s.key in wanted]
    cached = sum(s.stale for s in articles)
    dates = [s.snapshot_date for s in articles if s.snapshot_date]
    return dict(configured=len(wanted), fresh=len(articles) - cached, cached=cached,
                missing=len(wanted) - len(articles), notes=sum(s.author == NOTES for s in sources),
                license=LICENSE if wanted else "", **({"snapshot": min(dates)} if dates else {}))


def fetch_sources(app_id: int, previous: dict[str, Source], warnings: list[str], *,
                  cache_dir: Path | None = None, request=None) -> list[Source]:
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
        result.extend(_live(app_id, wiki, previous, warnings=warnings, request=request))
    if cache_dir is not None and (snapshot := catalog.get("snapshot")):
        from app.services.patch_notes.stardew_wiki import snapshot_sources

        result.extend(snapshot_sources(app_id, snapshot, previous, warnings, cache_dir))
    return result
