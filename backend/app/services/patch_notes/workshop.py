"""Author statements from a curated list of public Warhammer III Workshop items.

GetPublishedFileDetails returns descriptions, creator IDs and dates. Display names and
required items not linked in the description come from the corresponding Workshop
pages, recorded in the catalog. No comments, files or linked pages are fetched.
"""
from __future__ import annotations

from datetime import UTC, datetime
import html
import http.client
import json
import logging
from pathlib import Path
import re
import urllib.parse
import urllib.request

from app.services.patch_notes.source_types import Source
from app.services.patch_notes.steam import SteamError
from app.services.patch_notes.warhammer_import import APP_ID

logger = logging.getLogger(__name__)

CATALOG = Path(__file__).resolve().parents[4] / "catalog/patch-notes/warhammer-workshop.json"
DETAILS = "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
PAGE = "https://steamcommunity.com/sharedfiles/filedetails/?id="
LINK = re.compile(r"\[url=https?://steamcommunity\.com/(?:sharedfiles|workshop)/filedetails/?\?id=(\d+)]", re.I)
REQUIRED = re.compile(r"^(?:(?:this )?(?:mod|patch) )?requires?\s+", re.I)
RELEVANT = re.compile(
    r"compatib|conflict|requir|need |depend|won't work|works? with|works? in|without|recommended|standalone|"
    r"start_?pos|multiplayer|submod|load order|patch|updated for|save.?game|mod adds|do not use|"
    r"load (?:this |above|below|before|after|first|last)|适配|兼容|冲突|前置|补丁|排序|加载顺序|放在", re.I)
GAME_VERSION = re.compile(
    r"(?:\b(?:warhammer (?:III|3)\s*[-–—]?\s*(?:update|patch)|"
    r"updated for(?: (?:game version|game|patch|update))?|compatible with (?:patch|game version))\s*[:：]?\s*v?|"
    r"适配(?:游戏)?版本\s*)(\d+\.\d+(?:\.(?:\d+|x))?)(?!\w|\.\d)", re.I)
PENDING = re.compile(r"needs? to be updated after (\d+\.\d+(?:\.\d+)?)", re.I)


def _declared_versions(line: str) -> list[str]:
    if re.search(r"\b(?:not|never|isn't|isn’t|wasn't|wasn’t|previously|until|will|when|before|soon|once)\b|"
                 r"不适配|未适配|计划适配|[?？]", line, re.I):
        return []
    return GAME_VERSION.findall(line)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _plain(raw: str) -> str:
    text = re.sub(r"\[/?(?:url|h\d|list|b|i|u|spoiler|quote|code|strike|\*)(?:=[^]]*)?]", "", raw, flags=re.I)
    text = re.sub(r"https?://\S+", "", text)
    return " ".join(html.unescape(text).split()).strip(" \t<>-•")


def _extract(row: dict, catalog: dict, titles: dict[str, str]) -> Source:
    item = row["publishedfileid"]
    entry = catalog[item]
    title = titles[item]
    required = dict.fromkeys(entry.get("requiredItems", []))
    body = re.sub(r"\[(img|previewyoutube|strike)\b[^]]*].*?\[/\1]", "", row["description"], flags=re.I | re.S)
    passages = []
    for raw in body.replace("[*]", "\n").splitlines():
        text = _plain(raw)
        if not text or len(text) > 800:
            continue
        if re.match(r"^\s*\[h\d]", raw, re.I) and not (GAME_VERSION.search(text) or REQUIRED.match(text)):
            continue
        if REQUIRED.match(text):
            linked = LINK.findall(raw)
            if linked:
                required.update(dict.fromkeys(linked))
            else:
                # Some authors name an item directly without linking it.
                name = REQUIRED.sub("", text).rstrip("!.").casefold()
                for target, info in catalog.items():
                    if name in {alias.casefold() for alias in [titles[target], *info["aliases"]]}:
                        required[target] = None
        if not passages or RELEVANT.search(text) or GAME_VERSION.search(text):
            passages.append(text)
    if not passages:
        raise SteamError(f"No public description for Workshop item {item}.")
    versions = {v.lower() for line in [title, *passages] for v in _declared_versions(line)}
    return Source(
        kind="mod", key=f"mod:{item}", title=title, url=PAGE + item, author=entry["author"],
        updated=datetime.fromtimestamp(row["time_updated"], UTC).date().isoformat(),
        passages=list(dict.fromkeys(passages)), version=versions.pop() if len(versions) == 1 else "",
        aliases=entry["aliases"], requirements={titles[k]: PAGE + k for k in required if k in titles and k != item},
    )


def public_items(ids: list[str], *, allow_missing: bool = False) -> dict[str, dict]:
    """One metadata request for a set of public Warhammer III Workshop items or guides."""
    data = urllib.parse.urlencode(
        {"itemcount": len(ids), **{f"publishedfileids[{i}]": key for i, key in enumerate(ids)}}
    ).encode()
    try:
        with urllib.request.build_opener(_NoRedirect).open(DETAILS, data=data, timeout=30) as response:
            rows = json.load(response)["response"]["publishedfiledetails"]
        public = {r["publishedfileid"]: r for r in rows if r["result"] == 1 and r["consumer_app_id"] == APP_ID
                  and r["visibility"] == 0 and not r["banned"] and isinstance(r["title"], str) and r["title"].strip()}
        missing = set(ids) - public.keys()
        if not public or public.keys() - set(ids) or (missing and not allow_missing):
            raise SteamError("Unexpected or unavailable Warhammer III Workshop items: "
                             + ", ".join(sorted(public.keys() ^ set(ids))))
        return public
    except (OSError, http.client.HTTPException, KeyError, ValueError, TypeError) as error:
        raise SteamError(f"Workshop metadata request failed: {error}") from error


def fetch_mods(previous: dict[str, Source] | None = None) -> list[Source]:
    """Strict by default. Automated refreshes preserve unavailable items by identity."""
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    public = public_items(list(catalog), allow_missing=previous is not None)
    titles = {key: row["title"].strip() for key, row in public.items()}
    cached = {key: s for key in catalog if (s := (previous or {}).get(f"mod:{key}"))
              and s.kind == "mod" and s.key == f"mod:{key}" and s.url == PAGE + key}
    for key, source in cached.items():
        titles.setdefault(key, source.title)
    result = []
    refreshed = False
    for key in catalog:
        try:
            result.append(_extract(public[key], catalog, titles))
            refreshed = True
        except (SteamError, OSError, OverflowError, KeyError, ValueError, TypeError) as error:
            if previous is None:
                raise SteamError(f"Invalid Workshop item metadata for {key}: {error}") from error
            if key in cached:
                result.append(cached[key])
            logger.warning("Workshop %s unavailable (%s): %s", key,
                           "retaining old entry" if key in cached else "skipping", error)
    if not refreshed:
        raise SteamError("No valid Warhammer III Workshop items refreshed.")
    return result


def find_patches(mod: Source, other: Source, sources: dict[str, Source]) -> list[Source]:
    """Suggest only explicitly catalogued patch pairs. A shared dependency isn't a patch."""
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    pair = {mod.key.removeprefix("mod:"), other.key.removeprefix("mod:")}
    if len(pair) != 2 or not pair <= catalog.keys():
        return []
    if any(s.kind != "mod" or s.url != PAGE + s.key.removeprefix("mod:") for s in (mod, other)):
        return []
    patches = []
    for key, entry in catalog.items():
        if set(entry.get("patchFor", [])) != pair:
            continue
        patch = sources.get(f"mod:{key}")
        if (patch and patch.kind == "mod" and patch.key == f"mod:{key}" and patch.url == PAGE + key
                and patch.author == entry["author"]
                and {mod.url, other.url} <= set(patch.requirements.values())):
            patches.append(patch)
    return patches


def _version_status(mod: Source, current: str) -> tuple[str, str]:
    """A patch family like 9.0.x is explicit. A bare 9.0 cannot confirm 9.0.6."""
    if not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", current):
        return "unknown", ""
    actual = tuple(map(int, current.split(".")))
    if pending := PENDING.search(mod.title):
        if actual > tuple(map(int, pending[1].split("."))):
            return "outdated", mod.title
        return "unknown", ""
    if not re.fullmatch(r"\d+\.\d+(?:\.(?:\d+|x))?", mod.version):
        return "unknown", ""
    evidence = next((line for line in [mod.title, *mod.passages] if mod.version in line.lower()), "")
    supported = tuple(map(int, mod.version.removesuffix(".x").split(".")))
    if mod.version == current or (mod.version.endswith(".x") and actual[:2] == supported):
        return "compatible", evidence
    if actual[:len(supported)] > supported:
        return "outdated", evidence
    return "unknown", evidence


# Require an explicit relation to the named item in the same sentence. In particular,
# "compatible with most mods that work with X" says nothing definite about X itself.
SUBJECT = r"^(?:(?:this mod|this patch|the mod|my mod|it)(?: is|'s)?\s+)?"
TARGET = r"(?:the )?(?:normal |original |vanilla )?@item@(?!'s|\s+(?:patch|submod|version)\b)"
PATCH = r"(?:a |the )?(?:viable |compatibility |balance )?(?:patch|submod)\b"
CONFLICT = re.compile(
    SUBJECT + r"(?:incompatible with|not compatible with|isn't compatible with|does not work with|"
    r"won't work with|conflicts with|do not use (?:this mod )?(?:with )?)\s*" + TARGET +
    rf"|^{TARGET} is incompatible(?:, do not use both together| with this mod)?[.!]?$"
    rf"|^(?:however, )?(?:please )?do not activate {TARGET} mod while using this one\b")
COMPATIBLE = re.compile(SUBJECT + r"(?:fully compatible with|compatible with|works with):?\s+")
NEEDS_PATCH = re.compile(
    rf"(?:{TARGET}\s+(?:requires|needs)\s+{PATCH}|(?:requires|needs)\s+{PATCH}\s+(?:for|with)\s+{TARGET}|"
    rf"^do not use (?:this mod )?with .*{TARGET}.* without {PATCH}|^only compatible with {TARGET} with {PATCH}|"
    rf"^you (?:absolutely )?need submods to play this with overhauls like {TARGET})")


def _explicit_list(text: str) -> bool:
    """A named entry in 'Works with: A, B and C', never an incidental mention."""
    lead = COMPATIBLE.match(text)
    if not lead or re.search(r"\b(?:not|except|excluding|nor|incompatible|requires?|needs?|unless|or)\b", text):
        return False
    items = re.split(r",\s*(?:and )?|\s+and\s+", text[lead.end():].rstrip(".!"))
    return any(re.fullmatch(TARGET + r"(?: map mod by [\w-]+)?", item) for item in items)


def compatibility(mod: Source, other: Source | None, current: str) -> tuple[str, str]:
    """One direction only. A required item is not a promise that two mods work on the latest patch."""
    if other is None:
        return _version_status(mod, current)
    names = sorted({other.title, *other.aliases}, key=len, reverse=True)
    target = re.compile(r"(?<![a-z0-9_])(?:" + "|".join(map(re.escape, names)) + r")(?![a-z0-9_])", re.I)
    if other.url and other.url in mod.requirements.values():
        line = next((s for s in mod.passages if REQUIRED.match(s) and target.search(s)), "")
        return "requires", line

    found = {}
    for line in mod.passages:
        if not target.search(line):
            continue
        for sentence in re.split(r"(?<=[.!?。！？])\s+|,\s+(?=this mod\b)", line, flags=re.I):
            text = target.sub("@item@", sentence).lower().replace("’", "'")
            if "@item@" not in text or re.search(
                r"\b(?:possibly|maybe|if|unless|might|previously|used to|except|until|may)\b|\?", text
            ):
                continue
            # Do not carry an isolated claim tied to another patch into the current game.
            versions = re.findall(r"\d+\.\d+(?:\.(?:\d+|x))?", text)
            if any(v != current and not (v.endswith(".x") and current.startswith(v[:-1])) for v in versions):
                continue
            if NEEDS_PATCH.search(text):
                found["requires_patch"] = sentence
            elif re.search(r"\b(?:without|only|patch|submod|but)\b", text):
                continue
            elif CONFLICT.match(text) or re.search(r"与@item@(?:不兼容|冲突)", text):
                found["conflict"] = sentence
            elif _explicit_list(text) or re.match(r"(?:本模组)?与@item@兼容", text):
                found["compatible"] = sentence
            elif sentence == line and re.fullmatch(SUBJECT + r"requires\s+" + TARGET + r"[.!]?", text):
                found["requires"] = sentence
    if len(found) != 1:
        return "unknown", ""
    status, evidence = found.popitem()
    if status == "compatible":
        for item in (mod, other):
            version, why = _version_status(item, current)
            if version == "outdated":
                return "outdated", why
            if item.version and version != "compatible":
                return "unknown", ""
    return status, evidence
