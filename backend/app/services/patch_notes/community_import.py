"""Read selected public WARHAMMER III references. No user-supplied or embedded URLs."""
from __future__ import annotations

from datetime import UTC, datetime
from dataclasses import replace
from html import unescape
from html.parser import HTMLParser
import http.client
import json
import re
import time
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.services.patch_notes import workshop
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.steam import SteamError
from app.services.patch_notes.store import CATALOG

WIKI = "https://totalwarwarhammer.fandom.com"
WIKI_TITLES = (
    "The Great Book of Grudges (mechanic)", "Grudge Settler", "Dwarfs", "Malakai Makaisson",
    "Gyrocopters", "Gyrobombers", "Thunderbarge", "Mounts", "Ironbreakers",
    "Platform Barricade", "Blocker Barricade", "Siege battles", "Ammunition", "Immortal Empires",
    "Nagash", "Skulltaker", "Kairos Fateweaver", "Tomb Kings", "Lizardmen", "Tzeentch", "Khorne",
    "Slaanesh", "Warriors of Chaos (Total War: Warhammer III)", "High Elves", "Nurgle", "Bretonnia", "Vampire Counts",
    "Grand Cathay", "Kislev", "The Empire", "Ogre Kingdoms", "Chaos Dwarfs", "Wood Elves",
    "Skaven", "Greenskins", "Beastmen", "Norsca", "Dark Elves", "Vampire Coast", "Daemons of Chaos",
    "Grudge Throwers (Grudge Settlers)", "Hammerers", "Cult of Pleasure/Strategy",
    "Longbeards", "Claws of the White Tiger/Strategy", "Host of Nagash/Strategy",
    "Warhost of the Apocalypse/Strategy", "Harmony", "Great Bastion", "The Ivory Road",
)
ALIASES = {
    "The Great Book of Grudges (mechanic)": ["Age of Reckoning", "矮人仇恨", "仇恨之书", "清算时代"],
    "Thunderbarge": ["雷霆驳船", "雷霆巨舰"],
    "Mounts": ["坐骑", "坐骑解锁"],
    "Platform Barricade": ["平台路障", "街垒"],
    "Blocker Barricade": ["阻挡路障", "街垒"],
    "Siege battles": ["围城战", "攻城战"],
    "The Ivory Road": ["商队", "震旦商队"],
    "Caravan Master": ["商队领队", "震旦商队", "商队主管"],
    "Miao Ying, the Storm Dragon": ["妙影", "飙龙", "Miao Ying"],
    "Zhao Ming, the Iron Dragon": ["昭明", "镔龙", "Zhao Ming"],
    "Yuan Bo, the Jade Dragon": ["元伯", "玉龙", "Yuan Bo"],
    "Emperor Karl Franz": ["卡尔弗兰兹", "卡尔·弗兰兹", "帝国皇帝", "Karl Franz"],
    "Elspeth von Draken": ["埃尔斯佩思", "墓园玫瑰", "Elspeth"],
    "Balthasar Gelt": ["盖尔特", "金属脸", "Gelt"],
    "Ikit Claw": ["伊克特", "伊克特利爪", "Ikit"],
    "Tzarina Katarin": ["卡捷琳", "冰雪女王", "Katarin"],
    "Steam Tank": ["蒸坦", "蒸汽坦克"],
    "Helstorm Rocket Battery": ["地狱风暴火箭炮", "地狱风暴火箭连发炮"],
    "Iron Hail Gunners": ["铁雹铳手"],
    "Celestial Dragon Crossbows": ["天廷龙弩手", "龙弩"],
    "Celestial Dragon Guard": ["天廷龙卫", "龙卫"],
    "Terracotta Sentinel": ["俑士禁卫", "兵马俑"],
    "Jade Warriors": ["玉勇"],
    "Crane Gunners": ["鹤铳手"],
    "Ratling Guns": ["次元机枪", "鼠特林"],
    "Sisters of Avelorn": ["阿瓦隆姐妹", "阿瓦隆姐妹会"],
    "Organ Guns": ["风琴炮"],
    "Chaos Dwarf Blunderbusses": ["混沌矮人火枪手", "雷铳手"],
    "Dreadquake Mortar": ["恐震臼炮", "震惧臼炮"],
    "Hell-Forge": ["地狱熔炉"],
    "Tower of Zharr": ["扎尔之塔"],
    "Elector Counts": ["选帝侯"],
    "Imperial Authority": ["帝国权威"],
    "Forbidden Workshop": ["禁忌工坊"],
    "Gardens of Morr": ["莫尔花园", "魔尔花园"],
    "Wu Xing Compass": ["五行罗盘", "五行指南针"],
    "The Deeps": ["深层地穴", "矮人地底"],
    "The Ice Court (mechanic)": ["冰雪宫廷", "冰雪王庭"],
    "Books of Nagash": ["纳迦什之书"],
}


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_http = build_opener(_NoRedirects())
_ERRORS = (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, IndexError, OverflowError)


def _wiki(**params) -> dict:
    query = urlencode(dict(format="json", formatversion=2, **params))
    request = Request(f"{WIKI}/api.php?{query}", headers={
        "User-Agent": "GameDiscoveryLens/1.0 (Warhammer III community reference importer)"})
    limit = 5 * 1024 * 1024
    with _http.open(request, timeout=18) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError("community response too large")
    payload = json.loads(body)
    if "error" in payload:
        raise ValueError(payload["error"].get("code", "Wiki API error"))
    return payload[params["action"]]


def _passages(blocks: list[tuple[str, str]]) -> list[str]:
    """Preserve the section on each excerpt, never mash adjacent sections together."""
    result: list[str] = []
    previous = None
    for heading, text in blocks:
        prefix = f"{heading[:140]} — " if heading else ""
        text = " ".join(text.replace("\u200b", "").split())
        if not text:
            continue
        if previous == heading and len(result[-1]) + len(text) < 800:
            result[-1] += " " + text
            continue
        previous = heading
        room = 800 - len(prefix)
        while len(text) > room:
            end = max(text.rfind(mark, 0, room) + 1 for mark in (". ", "。", "！", "？"))
            if end < room // 2:
                end = text.rfind(" ", 0, room)
            if end <= 0:
                end = room
            result.append(prefix + text[:end].rstrip())
            text = text[end:].lstrip()
        if text:
            result.append(prefix + text)
    return result


_IGNORE_HEADINGS = re.compile(
    r"^(?:see also|gallery|trivia|references|videos|sources|links|external links|background|lore|"
    r"warhammer 1 and 2|eye of the vortex|mortal empires|downloadable content)\b", re.I)


class _WikiText(HTMLParser):
    """Take article prose and labelled unit statistics, excluding navigation and edit controls."""
    def __init__(self):
        super().__init__()
        self.blocks: list[tuple[str, str]] = []
        self.credits: list[str] = []
        self.headings: dict[int, str] = {}
        self.skip: list[str] = []
        self.box = False
        self.block = ""
        self.text = ""

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "img", "hr", "input", "link", "meta", "wbr", "source"}:
            if tag == "br" and not self.skip:
                self.text += " "
            return
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.append(tag)
            return
        classes = set((dict(attrs).get("class") or "").split())
        if (tag in {"script", "style", "sup", "figure", "nav", "s", "del"}
                or classes & {"mw-editsection", "toc", "navbox", "references", "thumb", "ambox", "caption"}
                or tag == "table" and not self.box and "article-table" not in classes):
            self.skip.append(tag)
            return
        if tag == "aside":
            self.box = True
        elif tag in {"h2", "h3", "h4", "h5"} and "pi-data-label" not in classes:
            self.block, self.text = tag, ""
        elif (self.box and tag == "tr") or (not self.box and tag in {"p", "li", "dd", "td"}):
            self.block, self.text = tag, ""
        elif tag in {"th", "td"}:
            self.text += " "

    def handle_data(self, data):
        if self.block and not self.skip:
            self.text += data

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if tag == "aside":
            self.box = False
            self.headings.clear()
        if tag != self.block:
            return
        text = " ".join(self.text.split())
        self.block = self.text = ""
        if tag.startswith("h"):
            level = int(tag[1])
            self.headings = {n: h for n, h in self.headings.items() if n < level}
            self.headings[level] = text
            return
        if any(_IGNORE_HEADINGS.match(h) for h in self.headings.values()):
            return
        if tag == "tr":
            if not re.search(r":\s*\S", text):
                return
            text += "."
        elif match := re.search(r"strategy has been written by wiki user: ([^.]{1,80})", text, re.I):
            self.credits.append(match[1])
            return
        elif ((len(text) < 18 and not re.search(r":\s*[-+]?\d", text)) or text.endswith(":")
              or text.startswith(("This article is a stub", "Not to be confused", "This page is dedicated",
                                  "Please help improve", "This page lists", "See also:", "Click here to add",
                                  "https://", "http://"))):
            return
        self.blocks.append((" / ".join(self.headings.values()), text))


def _wiki_page(page: dict, license_name: str) -> list[Source]:
    revision = page["revisions"][0]
    oldid = int(revision["revid"])
    parsed = _wiki(action="parse", oldid=oldid, prop="text|revid")
    if parsed["pageid"] != page["pageid"] or parsed["revid"] != oldid:
        raise ValueError("Wiki revision mismatch")
    parser = _WikiText()
    parser.feed(parsed["text"])
    parser.close()
    title = page["title"]
    path = quote(title.replace(" ", "_"))
    byline = f"Total War: WARHAMMER Wiki contributors ({license_name})"
    guide = title.endswith("/Strategy")
    article, strategy = [], []
    for heading, text in parser.blocks:
        if not guide and heading.split(" / ")[0] == "Strategy":
            strategy.append((heading, text))
        else:
            article.append((heading, text))
    result = []
    for separate, blocks in ((False, article), (True, strategy)):
        passages = _passages(blocks)
        if not passages or ((guide or separate) and sum(map(len, passages)) < 100):
            continue
        result.append(Source(
            kind="guide" if guide or separate else "wiki",
            key=f"wiki:{page['pageid']}" + (":strategy" if separate else ""),
            title=title + (" / Strategy" if separate else ""),
            url=f"{WIKI}/wiki/{path}?oldid={oldid}" + ("#Strategy" if separate else ""),
            author=", ".join(dict.fromkeys([*parser.credits, byline])),
            updated=revision["timestamp"][:10], passages=passages, aliases=ALIASES.get(title, []),
        ))
    if not result:
        raise ValueError(f"No article text for {title}")
    return result


def _wiki_sources(previous: dict[str, Source] | None = None) -> list[Source]:
    titles = [*WIKI_TITLES, *json.loads((CATALOG / "warhammer-wiki.json").read_text("utf-8"))]
    previous = previous or {}
    result = []
    for start in range(0, len(titles), 35):
        batch = titles[start:start + 35]
        data = _wiki(action="query", titles="|".join(batch), redirects=1, prop="revisions",
                     rvprop="timestamp|ids", meta="siteinfo", siprop="rightsinfo")
        license_name = data["rightsinfo"]["text"]
        if license_name != "CC BY-NC-SA":
            raise ValueError("unexpected Wiki license")
        if len(data["pages"]) != len(batch):
            raise ValueError("incomplete Wiki page list")
        for page in data["pages"]:
            if "missing" in page:
                raise ValueError(f"Missing Wiki page: {page['title']}")
            key = f"wiki:{page['pageid']}"
            revision = page["revisions"][0]["revid"]
            cached = previous.get(key)
            if (cached and cached.title == page["title"] and cached.url.endswith(f"?oldid={revision}")):
                # A Strategy section shares its article's revision. Never mix editions.
                for item in (cached, previous.get(key + ":strategy")):
                    if item:
                        result.append(replace(item, aliases=ALIASES.get(cached.title, [])))
            else:
                result.extend(_wiki_page(page, license_name))
                time.sleep(0.35)
    return result


# Curated from the English and Chinese guides tabs of Steam app 1142710.
# GetPublishedFileDetails exposes the author's summary, not the guide chapter text.
STEAM_GUIDES = (
    "2762591480", "2984241371", "3249889122", "2974979976", "3808576418", "3808697138",
    "3274025515", "3389803303", "2764261650", "3407237647", "3033644298", "3239603718",
    "3509338669", "3576220499", "2941805225", "2955194442",
)
_VERSION = r"(\d+\.\d+(?:\.\d+)?)(?!\w|\.\d)"


def _guide_version(title: str, summary: str) -> str:
    """Do not interpret dates or mentions of historical patches as target versions."""
    if not re.search(r"\b(?:before|prior|pre|until|after|future|next|not|outdated|upcoming)\b", title, re.I):
        direct = re.search(rf"(?:^|[ (])(?:Update |Patch |v){_VERSION}", title, re.I)
        if direct:
            return direct[1]
    claims = re.finditer(
        rf"(?:\b(?:updated|reviewed)(?: again)? (?:for|during) (?:patch |update )?|"
        rf"\bImmortal Empires (?:map [^.]*? )?patch |适用于(?:游戏)?版本\s*)v?{_VERSION}",
        summary, re.I)
    target = ""
    for match in claims:
        before = summary[max(0, match.start() - 36):match.start()]
        if not re.search(r"\b(?:not|never|will|isn't|wasn't|to be)\b[^.]*$|[不未]$", before, re.I):
            target = match[1]
    return target


def _steam_guides() -> list[Source]:
    rows = workshop.public_items(list(STEAM_GUIDES))
    result = []
    for item in STEAM_GUIDES:
        row = rows[item]
        title = row["title"].strip()
        text = re.sub(r"\[(img|previewyoutube|strike)\b[^\]]*].*?\[/\1]", "", row["description"], flags=re.I | re.S)
        text = re.sub(r"\[/?(?:url|h\d|list|b|i|u|spoiler|quote|code|\*)(?:=[^]]*)?]", " ", text, flags=re.I)
        summary = " ".join(re.sub(r"https?://\S+", "", unescape(text)).split())
        if not summary:
            raise ValueError(f"Empty Steam guide summary: {item}")
        result.append(Source(
            kind="guide", key=f"guide:{item}", title=f"[Steam 指南简介] {title}",
            url=workshop.PAGE + item, author="Steam Community Guides",
            updated=datetime.fromtimestamp(row["time_updated"], UTC).date().isoformat(),
            passages=_passages([("", summary)]), version=_guide_version(title, summary), aliases=[title],
        ))
    return result


def fetch_community(previous: dict[str, Source] | None = None) -> list[Source]:
    """Refresh as a unit. A failed upstream request must not replace a working local snapshot."""
    try:
        return _wiki_sources(previous) + _steam_guides()
    except _ERRORS as error:
        raise SteamError(f"Community import failed: {error}") from error
