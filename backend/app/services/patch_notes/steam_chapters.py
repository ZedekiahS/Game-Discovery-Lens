"""Per-origin Steam guide throttling. Successful chapters live in the community index."""
from __future__ import annotations

from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
import json
import logging
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time
from urllib.error import HTTPError

from app.services.patch_notes.source_types import Source
from app.services.patch_notes.workshop import _plain

logger = logging.getLogger(__name__)
SUB_SECTIONS = "https://api.steampowered.com/IPublishedFileService/GetSubSectionData/v1/?"


def api_sections(payload: str) -> list[tuple[str, str]]:
    """Read PublishedFileSubSection records, never the item description or just a TOC."""
    sections = json.loads(payload)["response"]["sub_sections"]
    if not isinstance(sections, list) or not sections or not all(
        isinstance(row, dict) and str(row.get("sectionid", "")).isdigit()
        and isinstance(row.get("title", ""), str) and isinstance(row.get("description_text", ""), str)
        for row in sections
    ) or not any(row.get("description_text") for row in sections):
        raise ValueError("Missing Steam guide sections")
    blocks = []
    for row in sorted(sections, key=lambda row: int(row.get("sort_order", 0))):
        text = re.sub(r"\[(img|previewyoutube|strike)\b[^]]*].*?\[/\1]", "",
                      row.get("description_text", ""), flags=re.I | re.S)
        blocks.append((_plain(row.get("title", "")), _plain(text.replace("[*]", " "))))
    return blocks


def _retry_time(header: str, now: int) -> int:
    """Respect either form of Retry-After. Do not re-probe an unqualified 429 every sync."""
    try:
        value = header.strip()
        deadline = now + int(value) if value.isdecimal() else int(parsedate_to_datetime(value).timestamp())
        return max(now + 60, deadline)
    except (TypeError, ValueError, OverflowError, OSError):
        return now + 86400


@dataclass
class SteamQueue:
    path: Path | None
    retry_at: int = 0
    next_id: str = ""
    empty: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, directory: Path | None, *, authenticated: bool) -> SteamQueue:
        if directory is None:
            return cls(None)
        path = directory / ("api.json" if authenticated else "web.json")
        try:
            state = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(state, dict) or not isinstance(state.get("empty", {}), dict):
                raise ValueError("Invalid Steam guide queue")
            return cls(path, int(state.get("retry_at", 0)), state.get("next_id", ""), state.get("empty", {}))
        except FileNotFoundError:
            return cls(path)
        except (OSError, TypeError, ValueError, OverflowError) as error:
            logger.warning("Unreadable Steam guide queue, delaying requests (%s)", type(error).__name__)
            return cls(path, int(time.time()) + 86400)

    def ordered(self, summaries: list[Source]) -> list[Source]:
        for index, source in enumerate(summaries):
            if source.key == f"guide:{self.next_id}":
                return summaries[index:] + summaries[:index]
        return summaries

    def pause(self, next_id: str, error: Exception) -> None:
        self.next_id = next_id
        if isinstance(error, HTTPError) and error.code in (429, 503):
            self.retry_at = _retry_time((error.headers or {}).get("Retry-After", ""), int(time.time()))
            logger.warning("Steam guide requests paused until unix time %d", self.retry_at)

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            state = {"next_id": self.next_id, "retry_at": self.retry_at, "empty": self.empty}
            with NamedTemporaryFile("w", dir=self.path.parent, delete=False, encoding="utf-8") as stream:
                json.dump(state, stream)
            Path(stream.name).replace(self.path)
