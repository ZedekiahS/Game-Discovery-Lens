"""A four-post game, small enough to check by hand, and an embedder that needs no download."""
from __future__ import annotations

from dataclasses import fields
from datetime import UTC, datetime
import zlib

import numpy as np

from app.services.embeddings import DIMENSIONS, normalise
from app.services.patch_notes.glossary import Manual
from app.services.patch_notes.steam import Announcement
from app.services.patch_notes.tokens import tokens


class HashEmbedder:
    """Bag of words. Enough to exercise the pipeline; says nothing about search quality."""

    name = "hash"

    def encode(self, texts):
        rows = np.zeros((len(texts), DIMENSIONS))
        for row, text in zip(rows, texts, strict=True):
            for token in tokens(text):
                row[zlib.crc32(token.encode()) % DIMENSIONS] += 1
        return normalise(rows)


MANUAL = Manual(**{
    field.name: value for field in fields(Manual)
    for value in [{
        "pools": {"Silent": ["静默猎手", "猎人"]},
        "terms": {"伤害": "damage", "格挡": "block"},
        "drop": frozenset(), "distinct": frozenset(),
    }.get(field.name, {})]
})


def announcement(gid: str, title: str, date: str, content: str, content_zh: str) -> Announcement:
    return Announcement(
        gid=gid, title=title, title_zh=title if content_zh else None,
        url=f"https://store.steampowered.com/news/app/1/view/{gid}",
        timestamp=int(datetime.fromisoformat(date).replace(tzinfo=UTC).timestamp()),
        content=content, content_zh=content_zh,
    )


ANNOUNCEMENTS = [
    announcement("1", "Neowsletter - April", "2026-03-30", "[b]Fan Dance[/b] plush on sale!", ""),
    announcement(
        "2", "Beta Patch Notes - v0.101.0", "2026-04-01",
        """[h2]BALANCE[/h2]
[b]Silent:[/b]
[list]
[*]Buffed [b]Fan Dance[/b] card: damage increased from 9(12) -> 12(15)
[*]Nerfed [b]Iron Wall[/b] card: [b]Block[/b] decreased from 14 -> 11
[/list]
[h2]USER INTERFACE & EXPERIENCE[/h2]
[list]
[*]Added a keyboard-only mode
[/list]""",
        """[h2]平衡[/h2]
[b]静默猎手：[/b]
[list]
[*]增强卡牌[b]扇舞[/b]：伤害由 9(12) 提高至 12(15)
[*]削弱卡牌[b]铁壁[/b]：[b]格挡[/b]由 14 降低至 11
[/list]
[h2]界面与体验[/h2]
[list]
[*]新增纯键盘模式
[/list]""",
    ),
    announcement(
        "3", "Major Update #1 - v0.102.0", "2026-04-10",
        """[h2]BALANCE[/h2]
[b]Silent:[/b]
[list]
[*]Buffed [b]Fan Dance[/b] card: damage increased from 9(12) -> 12(15)
[/list]""",
        """[h2]平衡[/h2]
[b]静默猎手：[/b]
[list]
[*]增强卡牌[b]扇舞[/b]：伤害由 9(12) 提高至 12(15)
[/list]""",
    ),
    announcement(
        "4", "Beta Patch Notes - v0.103.0", "2026-04-20",
        """[h2]BALANCE[/h2]
[b]Silent:[/b]
[list]
[*]Nerfed [b]Fan Dance[/b] card: damage decreased from 12(15) -> 10(13)
[*]Reworked [b]Iron Wall[/b] card: now gives [b]Block[/b] at the end of your turn
[/list]""",
        """[h2]平衡[/h2]
[b]静默猎手：[/b]
[list]
[*]削弱卡牌[b]扇舞[/b]：伤害由 12(15) 降低至 10(13)
[*]重做卡牌[b]铁壁[/b]：现在会在你的回合结束时给予[b]格挡[/b]
[/list]""",
    ),
]
