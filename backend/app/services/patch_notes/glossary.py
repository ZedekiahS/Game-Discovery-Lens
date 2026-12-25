"""Names of cards, relics, enemies and so on, in English and Chinese.

Names come from the bold text in the posts; Chinese names from the developers' own
translations (see align.py). The hand-written file only adds nicknames and general terms.
"""

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ANCIENTS = r"(?:Neow|Tezcatara|Orobas|Orobos|Pael|Tanx|Nonupeipe|Vakuu|Darv)"
_HAN = re.compile(r"[\u4e00-\u9fff]")


@dataclass
class Entity:
    name: str
    zh: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)  # other English spellings in the posts


@dataclass
class Manual:
    pools: dict[str, list[str]]
    nicknames: dict[str, list[str]]
    corrections: dict[str, list[str]]  # Chinese names the automatic pairing got wrong
    misspellings: dict[str, str]  # typos in the posts themselves
    terms: dict[str, str]
    drop: list[str]
    distinct: list[str]  # "Neow's Sacrifice" is a relic, "Sacrifice" a card: never merge

    @classmethod
    def load(cls, path: Path) -> "Manual":
        return cls(**json.loads(path.read_text("utf-8")))


def is_name(text: str, manual: Manual) -> bool:
    """Bold is occasionally used for emphasis; names are short and capitalised."""
    return (
        text[:1].isupper()
        and len(text) > 2
        and len(text.split()) <= 5
        and not re.search(r"[,.:]|\bv?\d+\.\d+", text)
        and not any(text.startswith(d) for d in manual.drop)
        and text not in manual.pools
    )


def _key(name: str) -> str:
    key = name.lower().replace("’", "'").replace("-", " ").rstrip("+")
    key = re.sub(r"^the ", "", key)
    return re.sub(r"'s$", "", key).strip()


def build_entities(
    names: list[str], mined: dict[str, dict[str, int]], manual: Manual
) -> tuple[list[Entity], dict[str, int]]:
    """Merge spelling variants. Returns entities and the map from any spelling to its index.

    `names` must list every occurrence, so that the most used spelling becomes the name.
    """
    counts: dict[str, int] = defaultdict(int)
    for name in names:
        if is_name(name, manual):
            counts[name] += 1

    def key_of(name: str) -> str:
        return _key(manual.misspellings.get(name, name))

    keys = {key_of(n) for n in counts}
    groups: dict[str, list[str]] = defaultdict(list)
    for name in counts:
        key = key_of(name)
        # "Neow's Silken Tress" and "Silken Tress", "Exoskeletons" and "Exoskeleton"
        bare = re.sub(rf"^{ANCIENTS.lower()}'s ", "", key)
        if bare != key and bare in keys and name not in manual.distinct:
            key = bare
        if key.endswith("s") and key[:-1] in keys:
            key = key[:-1]
        groups[key].append(name)
    entities, index = [], {}
    for spellings in groups.values():
        spellings.sort(
            key=lambda n: (n.endswith("+"), n in manual.misspellings, -counts[n], len(n))
        )
        entity = Entity(spellings[0], aliases=spellings[1:])
        zh: Counter = Counter()
        for name in spellings:
            for z, votes in mined.get(name, {}).items():
                z = z.rstrip("+").strip()
                if len(z) <= 12 and not re.search(r"[，。：]", z):
                    zh[z] += votes
        fixed = [z for name in spellings for z in manual.corrections.get(name, [])]
        official = fixed or [z for z, _ in zh.most_common()]
        extra = [z for name in spellings for z in manual.nicknames.get(name, [])]
        entity.zh = list(dict.fromkeys(official + extra))
        for name in spellings:
            index[name] = len(entities)
        entities.append(entity)
    _add_short_names(entities)
    return entities, index


def _add_short_names(entities: list[Entity]) -> None:
    """特兹卡塔拉的玩具盒 is usually just called 玩具盒, and Tezcatara's Seal of Gold Seal of Gold."""
    spelled = {n.lower() for entity in entities for n in [entity.name, *entity.aliases]}
    for entity in entities:
        thing = re.sub(rf"^{ANCIENTS}'s ", "", entity.name)
        if thing != entity.name and " " in thing and thing.lower() not in spelled:
            entity.aliases.append(thing)
    short: dict[str, list[Entity]] = defaultdict(list)
    for entity in entities:
        for zh in entity.zh:
            owner, _, thing = zh.partition("的")
            if len(owner) >= 2 and len(thing) >= 2:
                short[thing].append(entity)
    taken = {zh for entity in entities for zh in entity.zh}
    for thing, owners in short.items():
        if len(owners) == 1 and thing not in taken:
            owners[0].zh.append(thing)


def has_han(text: str) -> bool:
    return bool(_HAN.search(text))
