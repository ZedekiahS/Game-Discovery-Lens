"""Official releases for games configured with a Steam title pattern and a glossary."""
from __future__ import annotations

import re

from app.services.patch_notes.knowledge_catalog import Profile
from app.services.patch_notes.parse import Change, Release, changes


def release_of(profile: Profile, title: str) -> Release | None:
    title = title.replace("\u200b", "").strip()
    if re.search(r"\b(?:preview|upcoming|planned|coming soon|release date|sneak peek)\b", title, re.I):
        return None
    match = re.match(profile.release_pattern, title, re.I)
    if not match or not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", match[1] or ""):
        return None
    beta = profile.beta_pattern and re.search(profile.beta_pattern, title, re.I)
    return Release(match[1], "beta" if beta else "main", title)


def passages(body: str) -> list[Change]:
    """Normalise plain-text changelogs and Markdown before using the Steam BBCode parser."""
    body = re.sub(r"\[strike].*?\[/strike]", "", body, flags=re.S | re.I)
    body = re.sub(r"\[url=[^]]+]more\[/url]|(?<!\S)https?://[^\s\[]+", "", body, flags=re.I)
    body = re.sub(r"^[ \t]*#{1,5}[ \t]+(.+)$", r"[h2]\1[/h2]", body, flags=re.M)
    body = re.sub(r"^[ \t]*(?:\*[ \t]+|-(?=[A-Za-z]))", "- ", body, flags=re.M)
    return changes(body)
