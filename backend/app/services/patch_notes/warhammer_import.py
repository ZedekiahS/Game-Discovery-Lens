"""Extract numbered Warhammer III releases and their evidence from official announcements."""
from __future__ import annotations

from collections.abc import Iterable
from html.parser import HTMLParser
import http.client
import logging
import re
from urllib.request import HTTPRedirectHandler, build_opener

from app.services.patch_notes.parse import Change, Release, kind_of
from app.services.patch_notes.steam import Announcement

APP_ID = 1142710
logger = logging.getLogger(__name__)
VERSION = r"\d+\.\d+(?:\.\d+)?"
RELEASE = re.compile(
    rf"^(?:Total War: WARHAMMER III\s*[-–—]?\s*)?(?:Compatibility |Crossplay )?"
    rf"(?:(?:Patch(?: Notes)?|Hotfix|Update)\s+({VERSION})|({VERSION}) Patch Notes)\b", re.I)
EXCLUDED = re.compile(r"\b(?:preview|dev blog|developer|scheduled|macOS|Linux|next week|content additions|coming soon)\b", re.I)


def release_of(title: str, body: str = "") -> Release | None:
    """Some expansions ship a free numbered update under the expansion's own title."""
    title = title.replace("\u200b", "").strip()
    if EXCLUDED.search(title):
        return None
    match = RELEASE.search(title)
    if match:
        version = match.group(1) or match.group(2)
    elif "out now" in title.lower():
        intro = re.sub(r"\[[^\]]*]", "", body[:800])
        bundled = re.search(rf"\balongside (?:patch|update) ({VERSION})\b", intro, re.I)
        if not bundled:
            return None
        version = bundled.group(1)
    else:
        return None
    return Release(version, "beta" if re.search(r"\bbeta\b", title, re.I) else "main", title)


def confirms_release(body: str) -> bool:
    return bool(re.search(r"out of beta|releasing in full following our initial beta|"
                          r"rolled this hotfix out to all players", body, re.I))


FOOTER = re.compile(r"^\W*(?:important|mod warning|up next|next steps|what.s next|looking forward|have fun|"
                    r"a reminder about mods|how to download the beta branch|for the latest news and announcements|"
                    r"if you experience any issues after downloading|verify the integrity of)\b", re.I)
SKIP = re.compile(r"^(?:https?://|[^\w]*(?:read|check out|watch|join|discuss|find the full|please report|"
                  r"thanks|thank you|see you|as always|if you run into|we look forward|if the issues persist|"
                  r"our next planned|this will be our last update|the total war team|steam discussions|"
                  r"you can find (?:full instructions|the full)|for the full details|without further ado|chat|"
                  r"that.s (?:it|all) for|until next time|we.ll be back|we expect our next|after this, hotfix|"
                  r"we plan to release|our original plan|barring any hotfixes|following the release of update|"
                  r"unfortunately this fix|next (?:monday|tuesday|wednesday|thursday|friday)|for a deep dive|"
                  r"phew|for a complete look|we.d (?:also )?like to say|we hope you enjoyed|below you can find|"
                  r"our teams will now|we.ve also listed|if you encounter any|apologies for the last minute|"
                  r"we aim to be back|our primary goal|following today.s build|our top priority|once again|"
                  r"we are trying to get viable fixes|please do keep|we hope this whets|we.re also working on|"
                  r"if you (?:continue to )?experience any|we are otherwise aware|on monday we.ll)\b|"
                  r"hotfix [\d.]+ \[|.*(?:pick up the bundle|steam discussions|// (?:senior |lead )?\w+ \w+))", re.I)
UNRELEASED = re.compile(r"(?:known issues?|still cooking|looking ahead|fix incoming)", re.I)
# A few faction headings use the level of the enclosing balance section instead of their peers.
FACTIONS = set(("Beastmen|Chaos Dwarfs|Daemons of Chaos|Dark Elves|Dwarfs|Empire|The Empire|Grand Cathay|"
                "Greenskins|High Elves|Khorne|Kislev|Lizardmen|Norsca|Nurgle|Ogre Kingdoms|Skaven|Slaanesh|"
                "Tomb Kings|Tzeentch|Vampire Coast|Vampire Counts|Warriors of Chaos|Wood Elves").split("|"))


def changes(body: str) -> list[Change]:
    """One bullet or paragraph per record, with the heading path and any enclosing bullet."""
    body = re.sub(r"\[(img|previewyoutube|dynamiclink|strike)\b[^\]]*].*?\[/\1]", "", body, flags=re.S | re.I)
    body = re.sub(r"\[h(\d)]\s*(.*?)\s*\[/h\d]", r"\n#\1 \2\n", body, flags=re.S | re.I)
    body = re.sub(r"\[(/?)o?list]", r"\n[\1list]\n", body)
    body = body.replace("[*]", "\n[*]").replace("[/*]", "\n").replace("[/p]", "\n")
    body = re.sub(r"\[/?(?:p|url|i|u|code|quote|hr|strike|expand|table|tr|td|th)\b[^\]]*]", "", body)
    body = body.replace("\u200b", "").replace("\r", "")
    headings: dict[int, str] = {}
    parents: list[str] = []
    skip_section = False
    group = ""
    out = []
    lines = [" ".join(raw.split()) for raw in body.splitlines() if raw.strip()]
    for pos, line in enumerate(lines):
        if line == "[list]":
            parents.append("")
            continue
        if line == "[/list]":
            if parents:
                parents.pop()
            continue
        heading = re.match(r"#(\d) ", line)
        bullet = line.startswith(("[*]", "- ", "• "))
        label = line.startswith("[b]") and line.endswith("[/b]")
        text = re.sub(r"^(?:#\d |\[\*]|[-•] )", "", line).replace("[b]", "").replace("[/b]", "").strip()
        if not text:
            continue
        if FOOTER.match(text):
            break
        if heading or (not bullet and (UNRELEASED.fullmatch(text.strip(":")) or text == "Complex stat changes:")):
            skip_section = bool(UNRELEASED.search(text))
        if skip_section or SKIP.match(text) or "{STEAM_CLAN_IMAGE}" in text:
            continue
        if re.search(r"we intend to change this in|our next planned release|our next hotfix|"
                     r"this fix does not seem to be appearing|what.s next video", text, re.I):
            continue
        if heading:
            level = int(heading[1])
            title = text.rstrip(":")
            headings = {n: h for n, h in headings.items() if n < level and not (title in FACTIONS and h in FACTIONS)}
            headings[level] = title
            group = ""
            continue
        # Some releases use a bare unit name above the list of its stat changes.
        above_list = pos + 1 < len(lines) and lines[pos + 1] == "[list]"
        unit = (headings or above_list) and not parents and text[0].isupper() and text[-1] not in ".,!?…"
        if not bullet and len(text) <= 95 and (label or unit or text.endswith(":")) and not confirms_release(text):
            group = text.rstrip(":")
            continue
        if bullet and parents:
            parents[-1] = text if len(text) <= 140 else ""
            if above_list and len(text) <= 85 and text[-1] not in ".!?":
                continue  # The children will carry this unit name as context.
        if not bullet and len(text) < 35 and not text.lower().startswith("dev note"):
            continue
        context = " / ".join(filter(None, [*headings.values(), group, *parents[:-1]]))
        section = "balance" if "balance" in context.lower() else "intro"
        kind = kind_of(text, section) if bullet else "note"
        out.append(Change(section, context, kind, text))
    return out


# Some Steam posts are only highlights. Follow the publisher's release links, never links
# from the resulting article, and keep each additional source separate from the Steam post.
OFFICIAL = re.compile(r"https://community\.creative-assembly\.com/total-war/total-war-warhammer/"
                      r"(?:blogs|forums/7-patch-notes-amp-announcements/threads)/\d+[-a-z0-9%]*/?")
SHORT = re.compile(r"https://(?:news|community)\.totalwar\.com/wh3-(?:patch|hotfix|update)-(\d+)")


def detail_link(post: Announcement, version: str) -> str | None:
    for url, caption in re.findall(r'\[url="?([^"\s\]]+).*?](.*?)\[/url]', post.content, re.S):
        url = url.removesuffix("=button")
        if re.search(r"dev blog|bug reporting|known issues", caption, re.I):
            continue
        short = SHORT.fullmatch(url)
        if short and short[1] == version.replace(".", "").ljust(3, "0"):
            return url
        if OFFICIAL.fullmatch(url) and (re.search(r"notes", caption, re.I) or re.search(r"/blogs/\d+$", url)):
            return url
    return None


class _OfficialRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not OFFICIAL.fullmatch(newurl):
            raise ValueError(f"Unexpected release note redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _Article(HTMLParser):
    """Only the original published post. The same pages also contain player replies."""

    def __init__(self, forum: bool):
        super().__init__()
        self.content_class = "post-list-item-message-content" if forum else "blogs-details-content-message-post"
        self.depth = 0
        self.complete = False
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if self.complete:
            return
        if tag == "div":
            classes = dict(attrs).get("class", "").split()
            if self.depth or self.content_class in classes:
                self.depth += 1
        if self.depth:
            if re.fullmatch("h[1-6]", tag):
                self.parts.append(f"[{tag}]")
            else:
                self.parts.append({"ul": "[list]", "ol": "[list]", "li": "[*]", "br": "\n"}.get(tag, ""))

    def handle_data(self, data):
        if self.depth:
            # Newlines copied from Word are spaces inside a paragraph or list item.
            self.parts.append(re.sub(r"\s+", " ", data))

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag == "div":
            self.depth -= 1
            self.complete = self.depth == 0
        elif re.fullmatch("h[1-6]", tag):
            self.parts.append(f"[/{tag}]")
        else:
            self.parts.append({"ul": "[/list]", "ol": "[/list]", "p": "\n", "li": "\n", "td": " ", "tr": "\n"}.get(tag, ""))


def article_body(html: str, version: str, *, forum: bool = False) -> str:
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    number = re.search(VERSION, title[1]) if title else None
    if not number or number[0] not in {version, version + ".0"}:
        raise ValueError(f"Expected notes for {version} in the page title")
    article = _Article(forum)
    article.feed(html)
    body = "".join(article.parts)
    if not article.complete or not changes(body):
        raise ValueError("Missing or incomplete release notes")
    return body


def fetch_details(posts: Iterable[Announcement]) -> list[Announcement]:
    """An unavailable supplement never replaces a previous copy or blocks the Steam import."""
    details = []
    opener = build_opener(_OfficialRedirects())
    for post in posts:
        release = release_of(post.title, post.content)
        # Steam beta and main posts may link to the same, subsequently revised article.
        if not release or release.branch != "main":
            continue
        link = detail_link(post, release.version)
        if not link:
            continue
        try:
            with opener.open(link, timeout=20) as response:
                if not OFFICIAL.fullmatch(response.url):
                    raise ValueError("No publisher article at this address")
                body = article_body(response.read(5_000_000).decode("utf-8"), release.version,
                                    forum="/forums/" in response.url)
                details.append(Announcement(f"ca:{post.gid}", post.title, None, response.url, post.timestamp, body, ""))
        except (OSError, http.client.HTTPException, ValueError) as error:
            logger.warning("Unavailable Warhammer III %s release notes at %s: %s", release.version, link, error)
    return details
