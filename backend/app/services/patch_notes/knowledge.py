"""Data-driven profiles shared by release ingestion, community indexing and the UI."""
from dataclasses import dataclass
import json
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[4] / "catalog" / "patch-notes"


@dataclass(frozen=True)
class Profile:
    app_id: int
    name: str
    name_zh: str
    release_pattern: str
    beta_pattern: str
    aliases: dict[str, list[str]]
    domains: tuple[str, ...]


PROFILES = {
    row["appId"]: Profile(row["appId"], row["name"], row["nameZh"], row["releasePattern"],
                          row["betaPattern"], row["aliases"], tuple(row["domains"]))
    for row in json.loads((CATALOG / "knowledge-games.json").read_text(encoding="utf-8"))
}
