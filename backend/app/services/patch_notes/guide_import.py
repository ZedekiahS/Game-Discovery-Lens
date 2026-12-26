"""Fetch attributed tactics and Steam guide chapters separately from guide descriptions."""
from __future__ import annotations

from dataclasses import replace
import gzip
from html import unescape
from html.parser import HTMLParser
from io import BytesIO
import json
import logging
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request
import zlib

from app.services.patch_notes.community_import import STEAM_GUIDES, _ERRORS, _http, _passages
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.workshop import PAGE

logger = logging.getLogger(__name__)
_FETCH_ERRORS = (*_ERRORS, EOFError, zlib.error)


def _read(url: str) -> str:
    limit = 4 * 1024 * 1024
    request = Request(url, headers={
        "User-Agent": "GameDiscoveryLens/1.0 (Warhammer III community reference importer)",
        "Accept-Encoding": "gzip",
    })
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
        self.depth = 0
        self.ignored = ""
        self.title = self.author = self.heading = self.text = self.field = ""

    def handle_starttag(self, tag, attrs):
        if self.ignored:
            return
        if tag in {"script", "style", "s", "strike", "del"}:
            self.ignored = tag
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


def _steam_body(summary: Source) -> Source | None:
    item = summary.key.removeprefix("guide:")
    if item not in STEAM_GUIDES or summary.url != PAGE + item:
        raise ValueError("Unexpected guide identifier")
    parser = _SteamBody()
    parser.feed(_read(PAGE + item))
    parser.close()
    title = " ".join(summary.title.removeprefix("[Steam 指南简介] ").split())
    if parser.title != title or parser.depth:
        raise ValueError(f"Unexpected or incomplete Steam guide page: {item}")
    if sum(len(content) for _, content in parser.blocks) < 150:
        return None  # Some map guides contain only images.
    return replace(summary, key=f"body:steam:{item}", title=title, author=parser.author or summary.author,
                   passages=_passages(parser.blocks))


def _steam(previous: dict[str, Source], warnings: list[str], summaries: list[Source]) -> list[Source]:
    result = []
    paused = False
    for summary in summaries:
        key = "body:steam:" + summary.key.removeprefix("guide:")
        saved = previous.get(key)
        if not paused and (not saved or saved.updated != summary.updated):
            try:
                saved = _steam_body(summary)
                time.sleep(1)
            except _FETCH_ERRORS as error:
                logger.warning("Steam guide %s unavailable: %s", key, error)
                paused = not isinstance(error, HTTPError) or error.code != 404
                if "steam-body" not in warnings:
                    warnings.append("steam-body")
        if saved:
            result.append(saved)
    return result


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


def _tactics() -> list[Source]:
    # The site's rightsinfo is empty. Check its published license notice in
    # the same MediaWiki request as the revision-linked articles.
    titles = [_RIGHTS, *(_PREFIX + faction for faction in _FACTIONS)]
    query = urlencode(dict(action="query", titles="|".join(titles), prop="revisions", rvslots="main",
                           rvprop="timestamp|ids|content", format="json", formatversion=2))
    pages = json.loads(_read(_SITE + "api.php?" + query))["query"]["pages"]
    revisions = {p["title"]: p["revisions"][0] for p in pages}
    if _LICENSE not in revisions[_RIGHTS]["slots"]["main"]["content"]:
        raise ValueError("Unverified tactics reuse license")
    result = []
    for faction, alias in _FACTIONS.items():
        title = _PREFIX + faction
        rev = revisions[title]
        url = _SITE + "index.php?" + urlencode({"title": title.replace(" ", "_"), "oldid": int(rev["revid"])})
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


def fetch_guides(previous: dict[str, Source], warnings: list[str], steam_guides: list[Source]) -> list[Source]:
    """Keep complete, dated local chapters on remote failure. Never substitute an intro."""
    try:
        guides = _tactics()
    except _FETCH_ERRORS as error:
        logger.warning("Community tactics unavailable: %s", error)
        warnings.append("tactics")
        guides = [s for s in previous.values() if s.key.startswith("body:tactics:")]
    return guides + _steam(previous, warnings, steam_guides)
