"""Fetch attributed tactics and Steam guide chapters separately from guide descriptions."""
from __future__ import annotations

from dataclasses import replace
import gzip
from html import unescape
from html.parser import HTMLParser
from io import BytesIO
import json
import logging
from pathlib import Path
import re
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request
import zlib

from app.services.patch_notes.community_import import STEAM_GUIDES, _ERRORS, _http, _passages
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.steam_chapters import SUB_SECTIONS, SteamQueue, api_sections
from app.services.patch_notes.workshop import PAGE

logger = logging.getLogger(__name__)
_FETCH_ERRORS = (*_ERRORS, EOFError, zlib.error)


def _read(url: str, *, steam_api_key: str = "") -> str:
    limit = 4 * 1024 * 1024
    request = Request(url, headers={
        "User-Agent": "GameDiscoveryLens/1.0 (Warhammer III community reference importer)",
        "Accept-Encoding": "gzip",
    })
    if steam_api_key:
        if not url.startswith(SUB_SECTIONS):
            raise ValueError("Unexpected Steam Web API endpoint")
        request.add_unredirected_header("x-webapi-key", steam_api_key)
    with _http.open(request, timeout=25) as response:
        data = response.read(limit + 1)
    if len(data) <= limit and data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=BytesIO(data)) as compressed:
            data = compressed.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Guide response exceeds the size limit")
    return data.decode("utf-8")


class _SteamBody(HTMLParser):
    """Capture only headings and chapter bodies. A guide description is not a chapter."""
    fields = {"workshopItemTitle", "guideTopAuthor", "subSectionTitle", "subSectionDesc"}

    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[tuple[str, str]] = []
        self.origins: list[str] = []
        self.depth = 0
        self.ignored = ""
        self.title = self.author = self.heading = self.text = self.field = ""

    def handle_starttag(self, tag, attrs):
        if self.ignored:
            return
        if tag in {"script", "style", "s", "strike", "del"}:
            self.ignored = tag
        elif tag == "meta" and dict(attrs).get("property") == "og:url":
            self.origins.append(dict(attrs).get("content") or "")
        elif tag == "link" and dict(attrs).get("rel") == "canonical":
            self.origins.append(dict(attrs).get("href") or "")
        elif tag == "div":
            if self.depth:
                self.depth += 1
                self.text += " "
            elif field := self.fields.intersection((dict(attrs).get("class") or "").split()):
                self.depth = 1
                self.field = field.pop()
        elif self.depth and tag in {"br", "li", "p", "td", "th"}:
            self.text += " "

    def handle_data(self, data):
        if self.depth and not self.ignored:
            self.text += data

    def handle_comment(self, data):
        if match := re.fullmatch(r"saved from url=\(\d+\)(\S+)", data.strip()):
            self.origins.append(match[1])

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored:
                self.ignored = ""
            return
        if tag != "div" or not self.depth:
            return
        self.depth -= 1
        if self.depth:
            self.text += " "
            return
        text = " ".join(self.text.split())
        self.text = ""
        if self.field == "workshopItemTitle":
            self.title = text
        elif self.field == "guideTopAuthor":
            self.author = text.removeprefix("By ")
        elif self.field == "subSectionTitle":
            self.heading = text
        elif self.field == "subSectionDesc" and text:
            self.blocks.append((self.heading, text))


def _steam_body(summary: Source, *, export: Path | None = None, api_key: str = "") -> Source | None:
    item = summary.key.removeprefix("guide:")
    if item not in STEAM_GUIDES or summary.url != PAGE + item:
        raise ValueError("Unexpected guide identifier")
    title = " ".join(summary.title.removeprefix("[Steam 指南简介] ").split())
    author = summary.author
    if api_key:
        query = urlencode({"publishedfileid": item, "for_table_of_contents": "false"})
        blocks = api_sections(_read(SUB_SECTIONS + query, steam_api_key=api_key))
    else:
        parser = _SteamBody()
        if export is not None:
            if export.is_symlink() or not export.is_file():
                raise ValueError("Expected a regular Steam guide export")
            with export.open("rb") as file:
                data = file.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024:
                raise ValueError("Oversized Steam guide export")
            parser.feed(data.decode("utf-8-sig"))
            # Neither the file's timestamp nor today's metadata dates an offline copy.
            summary = replace(summary, updated="", version="", stale=True)
        else:
            parser.feed(_read(PAGE + item))
        parser.close()
        if parser.title != title or parser.depth or (export is not None and not parser.origins):
            raise ValueError(f"Unexpected or incomplete Steam guide page: {item}")
        for link in parser.origins:
            url = urlsplit(link)
            if (url.scheme != "https" or url.netloc != "steamcommunity.com"
                    or url.path.rstrip("/") != "/sharedfiles/filedetails"
                    or parse_qs(url.query).get("id") != [item]):
                raise ValueError("Steam guide page has an unexpected origin")
        blocks = parser.blocks
        author = parser.author or author
    if sum(len(content) for _, content in blocks) < 150:
        return None  # Some map guides contain only images.
    return replace(summary, key=f"body:steam:{item}", title=title, author=author, passages=_passages(blocks))


def _steam(previous: dict[str, Source], warnings: list[str], summaries: list[Source], *,
           cache_dir: Path | None = None, export_dir: Path | None = None, api_key: str = "") -> list[Source]:
    queue = SteamQueue.load(cache_dir, authenticated=bool(api_key))
    paused = queue.retry_at > time.time()
    requested = False
    result = {}
    ordered = queue.ordered(summaries)
    for index, summary in enumerate(ordered):
        item = summary.key.removeprefix("guide:")
        if item not in STEAM_GUIDES or summary.url != PAGE + item:
            raise ValueError("Unexpected Steam guide")
        key = "body:steam:" + item
        saved = previous.get(key)
        if saved and saved.updated == summary.updated and not saved.stale:
            result[summary.key] = saved
            continue
        if queue.empty.get(item) == summary.updated:
            continue
        if not paused:
            if requested:
                time.sleep(5)
            requested = True
            try:
                body = _steam_body(summary, api_key=api_key)
            except _FETCH_ERRORS as error:
                # HTTP errors can reflect request headers. Never log the key or response.
                status = error.code if isinstance(error, HTTPError) else type(error).__name__
                logger.warning("Steam guide %s unavailable (%s)", key, status)
                paused = not isinstance(error, HTTPError) or error.code != 404
                if paused:
                    following = ordered[(index + 1) % len(ordered)]
                    queue.pause(following.key.removeprefix("guide:"), error)
            else:
                if body:
                    result[summary.key] = body
                else:
                    queue.empty[item] = summary.updated
                continue
        if "steam-body" not in warnings:
            warnings.append("steam-body")
        if export_dir and (not saved or saved.stale):
            path = export_dir / f"{item}.html"
            if path.exists():
                try:
                    saved = _steam_body(summary, export=path) or saved
                except _FETCH_ERRORS as error:
                    logger.warning("Invalid Steam guide export %s (%s)", item, type(error).__name__)
        if saved:
            result[summary.key] = saved
    queue.save()
    return [result[s.key] for s in summaries if s.key in result]


# Restrict mixed-edition tactics to factions introduced in Warhammer III.
_FACTIONS = {
    "Chaos Dwarfs": "混沌矮人", "Daemons of Chaos": "混沌恶魔", "Grand Cathay": "震旦",
    "Khorne": "恐虐", "Kislev": "基斯里夫", "Nurgle": "纳垢", "Ogre Kingdoms": "食人魔王国",
    "Slaanesh": "色孽", "Tzeentch": "奸奇",
}
_SITE = "https://2d4chan.org/mediawiki/"
_PREFIX = "Total War Warhammer/Tactics/"
_RIGHTS = "2d4chan:Copyrights"
_LICENSE = "https://creativecommons.org/licenses/by-nc-sa/3.0/"
_HEADINGS = {
    "Campaign Advice", "Campaign Mechanics and Tactics", "Campaign Strategies",
    "Multiplayer Strategies", "Tactics",
}
# Forum-style essays include asides, obsolete advice and crude jokes. Exclude
# entire affected paragraphs instead of rewriting them as author statements.
_SKIP = re.compile(
    r"https?://|\{\{|\[\[(?:Category|File|Image):|\b(?:mortal empires|eye of the vortex|warhammer (?:i|ii|1|2))\b|"
    r"\b(?:fuck|shit|bullshit|asshole|crap|piss|bastard|rape|retard|horny|dick|porn|wank|slut|bitch|cock|pussy)\w*|"
    r"\b(?:ass|balls|nuts|nude|sex|sexy|sucks?|tits|boobs|damn)\b", re.I)


def _sections(wikitext: str) -> dict[str, list[tuple[str, str]]]:
    """Only campaign/matchup prose; preserve opposition names on split paragraphs."""
    sections: dict[str, list[tuple[str, str]]] = {}
    chapter = heading = ""
    for line in wikitext.splitlines():
        line = line.strip()
        if match := re.fullmatch(r"(={2,})\s*([^=]+?)\s*\1", line):
            if len(match[1]) == 2:
                chapter = match[2] if match[2] in _HEADINGS else ""
            heading = match[2]
            continue
        if not chapter or not line or line.startswith(("[[Category:", "{{")):
            continue
        line = re.sub(r"<s>.*?</s>", "", line, flags=re.I)
        line = re.sub(r"<[^>]+>", " ", line)
        line = re.sub(r"\[\[([^]\n|]+)\|([^]\n]+)]]", r"\2", line)
        line = " ".join(unescape(line.replace("'''", "").replace("''", "")).split())
        line = line.replace("[[", "").replace("]]", "")
        if matchup := re.match(r"^\*+\s*([^:]{2,50}):\s*", line):
            heading = ("" if chapter.startswith("Campaign") else "vs ") + matchup[1].strip()
            line = line[matchup.end():]
        line = line.lstrip("*: ")
        if len(line) >= 45 and not _SKIP.search(heading + " " + line):
            sections.setdefault(chapter, []).append((heading, line))
    return sections


def tactics_response() -> str:
    # The site's rightsinfo is empty. Check its published license notice in
    # the same MediaWiki request as the revision-linked articles.
    titles = [_RIGHTS, *(_PREFIX + faction for faction in _FACTIONS)]
    query = urlencode(dict(action="query", titles="|".join(titles), prop="revisions", rvslots="main",
                           rvprop="timestamp|ids|content", format="json", formatversion=2))
    return _read(_SITE + "api.php?" + query)


def parse_tactics(payload: str) -> list[Source]:
    pages = json.loads(payload)["query"]["pages"]
    revisions = {p["title"]: p["revisions"][0] for p in pages}
    if _LICENSE not in revisions[_RIGHTS]["slots"]["main"]["content"]:
        raise ValueError("Unverified tactics reuse license")
    result = []
    for faction, alias in _FACTIONS.items():
        title = _PREFIX + faction
        rev = revisions[title]
        revision = int(rev["revid"])
        if revision < 1 or not re.match(r"^\d{4}-\d{2}-\d{2}", rev["timestamp"]):
            raise ValueError("Invalid tactics revision")
        url = _SITE + "index.php?" + urlencode({"title": title.replace(" ", "_"), "oldid": revision})
        sections = _sections(rev["slots"]["main"]["content"])
        if not sections:
            raise ValueError(f"No tactics sections found for {faction}")
        for chapter, blocks in sections.items():
            section = chapter.replace(" ", "_")
            result.append(Source(
                kind="guide", key=f"body:tactics:{faction}:{section}", title=f"{faction} / {chapter}",
                url=f"{url}#{section}", author="2d4chan contributors (CC BY-NC-SA 3.0)",
                updated=rev["timestamp"][:10], passages=_passages(blocks), aliases=[faction, alias],
            ))
    return result


def _checked_tactics(raw: str, previous: list[Source]) -> list[Source]:
    chapters = parse_tactics(raw)
    revisions = {s.key: s for s in chapters}
    for old in previous:
        new = revisions.get(old.key)
        if not new or new.updated < old.updated or (
            int(parse_qs(urlsplit(new.url).query)["oldid"][0])
            < int(parse_qs(urlsplit(old.url).query)["oldid"][0])
        ):
            raise ValueError("Tactics response would remove or downgrade a chapter")
    return chapters


def _tactics(previous: list[Source], warnings: list[str], host: Path | None) -> list[Source]:
    # Windows and Docker Desktop can have different TLS/connectivity. A recent host
    # response must pass exactly the same license, revision and chapter checks.
    if host is not None and host.is_file():
        try:
            if host.is_symlink() or not 0 <= time.time() - host.stat().st_mtime <= 26 * 3600:
                raise ValueError("Expired or invalid host tactics file")
            with host.open("rb") as stream:
                data = stream.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024:
                raise ValueError("Oversized host tactics response")
            chapters = _checked_tactics(data.decode("utf-8"), previous)
            warnings.append("tactics-host")
            return chapters
        except _FETCH_ERRORS as error:
            logger.warning("Cannot use host tactics snapshot: %s", error)
    return _checked_tactics(tactics_response(), previous)


def fetch_guides(previous: dict[str, Source], warnings: list[str], steam_guides: list[Source], *,
                 steam_cache_dir: Path | None = None, steam_export_dir: Path | None = None,
                 steam_api_key: str = "", tactics_file: Path | None = None) -> list[Source]:
    """Keep complete, dated local chapters on remote failure. Never substitute an intro."""
    cached = [s for s in previous.values() if s.key.startswith("body:tactics:")]
    try:
        guides = _tactics(cached, warnings, tactics_file)
    except _FETCH_ERRORS as error:
        logger.warning("Community tactics unavailable: %s", error)
        warnings.append("tactics")
        guides = cached
    return guides + _steam(previous, warnings, steam_guides, cache_dir=steam_cache_dir,
                           export_dir=steam_export_dir, api_key=steam_api_key)
