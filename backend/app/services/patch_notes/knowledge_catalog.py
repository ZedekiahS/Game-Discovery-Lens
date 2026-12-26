"""Read game profiles and their source lists without network, database or model access."""
from datetime import date
import json
from pathlib import Path
import re
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter
from pydantic.alias_generators import to_camel

CATALOG = Path(__file__).resolve().parents[4] / "catalog" / "patch-notes"
# These two games have dedicated release parsers and are registered separately.
RESERVED = {2868840, 1142710}
NOTE_BOUNDARY = re.compile(r"(?<=[。！？])\s+(?=[A-Z0-9])")
Text = Annotated[str, StringConstraints(min_length=1, pattern=r"^\S(.*\S)?$")]
Strings = Annotated[list[Text], Field(min_length=1)]


class _Record(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, strict=True, extra="forbid", frozen=True)


class _Example(_Record):
    zh: Text
    en: Text


Questions = Annotated[list[_Example], Field(min_length=1)]


class _Examples(_Record):
    official: Questions
    wiki: Questions
    guide: Questions


class Profile(_Record):
    app_id: int = Field(gt=0, le=2147483647)
    name: Text
    name_zh: Text
    release_pattern: Text
    beta_pattern: str
    aliases: dict[Text, Strings]
    domains: Strings
    examples: _Examples


class _Page(_Record):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,119}$")
    kind: Literal["wiki", "guide"]
    title: Text
    aliases: list[Text]


class _Note(_Page):
    url: Text
    updated: Text
    passages: Strings


class _Snapshot(_Record):
    pages: list[_Page] = Field(min_length=1)


class _MediaWiki(_Snapshot):
    domain: Text
    credit: Text
    api_path: Literal["/api.php", "/mediawiki/api.php"] = "/api.php"


class _Sources(_Record):
    notes: list[_Note]
    mediawiki: _MediaWiki | None = None
    snapshot: _Snapshot | None = None


def _unique(pairs: list[tuple]) -> dict:
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"duplicate JSON field {key!r}")
        data[key] = value
    return data


def _read(path: Path, schema):
    try:
        return TypeAdapter(schema).validate_python(json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique))
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def load_profiles(catalog: Path) -> dict[int, Profile]:
    profiles = {}
    for game in _read(catalog / "knowledge-games.json", list[Profile]):
        if game.app_id in profiles or game.app_id in RESERVED:
            raise ValueError(f"{game.app_id}: duplicate or reserved appId")
        for domain in game.domains:
            if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}", domain):
                raise ValueError(f"{game.app_id}: expected a hostname, got {domain!r}")
        try:
            release = re.compile(game.release_pattern, re.I)
            re.compile(game.beta_pattern, re.I)
        except re.error as error:
            raise ValueError(f"{game.app_id}: invalid release or beta pattern: {error}") from error
        if release.groups < 1 or release.match(""):
            raise ValueError(f"{game.app_id}: releasePattern must capture the version in group 1")
        names = {}
        for term, aliases in game.aliases.items():
            for name in [term, *aliases]:
                if names.setdefault(name.casefold(), term) != term:
                    raise ValueError(f"{game.app_id}: ambiguous alias {name!r}")
        profiles[game.app_id] = game
    if not profiles:
        raise ValueError("knowledge-games.json: no game profiles")
    return profiles


def load_sources(catalog: Path, game: Profile) -> dict:
    path = catalog / "knowledge" / f"{game.app_id}.json"
    data = _read(path, _Sources)
    if data.snapshot and data.mediawiki:
        raise ValueError(f"{path}: choose either snapshot or mediawiki")
    if data.snapshot and (game.app_id != 413150 or "stardewvalleywiki.com" not in game.domains):
        raise ValueError(f"{path}: snapshot is specific to the Stardew Valley Wiki mirror")
    if data.mediawiki and data.mediawiki.domain not in game.domains:
        raise ValueError(f"{path}: unlisted MediaWiki domain")
    remote = data.mediawiki or data.snapshot
    pages = remote.pages if remote else []
    if len({p.title for p in pages}) != len(pages):
        raise ValueError(f"{path}: duplicate remote page title")
    keys = set()
    for entry in [*data.notes, *pages]:
        key = entry.kind, entry.id
        if key in keys:
            raise ValueError(f"{path}: duplicate source {key}")
        keys.add(key)
    if {kind for kind, _ in keys} != {"wiki", "guide"}:
        raise ValueError(f"{path}: include both wiki and guide material")
    for note in data.notes:
        try:
            if date.fromisoformat(note.updated).isoformat() != note.updated:
                raise ValueError("expected ISO date YYYY-MM-DD")
            url = urlsplit(note.url)
            if url.scheme != "https" or url.netloc not in game.domains or "\\" in note.url:
                raise ValueError("expected HTTPS on a listed domain")
            revisions = parse_qs(url.query, keep_blank_values=True).get("oldid")
            if revisions and (len(revisions) != 1 or not re.fullmatch(r"[1-9][0-9]*", revisions[0])):
                raise ValueError("invalid revision oldid")
            for line in note.passages:
                halves = NOTE_BOUNDARY.split(line, maxsplit=1)
                if len(halves) != 2 or not re.search(r"[\u4e00-\u9fff]", halves[0]) or not re.search("[A-Za-z]", halves[1]):
                    raise ValueError("each note needs Chinese followed by English")
        except ValueError as error:
            raise ValueError(f"{path}: {note.id}: {error}") from error
    return data.model_dump(by_alias=True, exclude_none=True)
