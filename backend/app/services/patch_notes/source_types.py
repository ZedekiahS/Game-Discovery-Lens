"""Public community material kept separate from developer release notes."""
from dataclasses import dataclass, field
from typing import Literal

SourceKind = Literal["wiki", "guide", "mod"]


@dataclass
class Source:
    kind: SourceKind
    key: str
    title: str
    url: str
    author: str
    updated: str
    passages: list[str]
    version: str = ""
    aliases: list[str] = field(default_factory=list)
    requirements: dict[str, str] = field(default_factory=dict)
    stale: bool = False
    snapshot_date: str = ""

    @property
    def has_body(self) -> bool:
        return self.kind == "wiki" or (self.kind == "guide" and self.key.startswith(("wiki:", "body:")))
