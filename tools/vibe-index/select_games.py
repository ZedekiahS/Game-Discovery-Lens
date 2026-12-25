"""Choose which games to read reviews for and write games.json.

Always includes the app's own catalog. The rest are the most-reviewed games of each gameplay tag,
taken in turn so that no genre crowds out the others.
"""

import argparse
import json
import re
from pathlib import Path

from fetch_reviews import call

HERE = Path(__file__).parent
CATALOG = HERE.parents[1] / "catalog"
GAMEPLAY_TAGS = {
    "Farming Sim": 87918, "Life Sim": 10235, "City Builder": 4328, "Colony Sim": 220585, "Survival": 1662,
    "Survival Horror": 3978, "Horror": 1667, "Psychological Horror": 1721, "Roguelike": 1716, "Roguelite": 3959,
    "Deckbuilding": 32322, "Metroidvania": 1628, "Souls-like": 29482, "Platformer": 1625, "Puzzle": 1664,
    "Walking Simulator": 5900, "Visual Novel": 3799, "Point & Click": 1698, "Adventure": 21, "Exploration": 3834,
    "Cozy": 97376, "Relaxing": 1654, "Management": 12472, "Automation": 255534, "Base Building": 7332,
    "Open World Survival Craft": 1100689, "Turn-Based Strategy": 1741, "Tactical RPG": 21725, "CRPG": 4474,
    "JRPG": 4434, "Action RPG": 4231, "Hack and Slash": 1646, "Grand Strategy": 4364, "Tower Defense": 1645,
    "FPS": 1663, "Stealth": 1687, "Racing": 699, "Rhythm": 1752, "Detective": 5613, "Choices Matter": 6426,
}
SEXUAL_CONTENT = {3, 4}  # Steam's "adult only" and "frequent nudity or sexual content" descriptors
NOT_A_GAME = re.compile(r"\b(?:demo|playtest|soundtrack|benchmark|dedicated server|wallpaper engine|vr supported)\b", re.I)


def query(tag: int, count: int) -> list[dict]:
    response = call("IStoreQueryService/Query", {
        "query": {"start": 0, "count": count, "sort": 10, "filters": {
            "released_only": True,
            "type_filters": {"include_apps": True, "include_games": True},
            "tagids_must_match": [{"tagids": [str(tag)]}],
        }},
        "context": {"language": "english", "country_code": "US"},
        "data_request": {"include_reviews": True},
    })
    return response.get("store_items", [])


def usable(item: dict, minimum: int) -> bool:
    reviews = item.get("reviews", {}).get("summary_filtered", {}).get("review_count", 0)
    return (item.get("type") == 0 and item.get("visible") and reviews >= minimum
            and not SEXUAL_CONTENT & set(item.get("content_descriptorids", []))
            and not NOT_A_GAME.search(item.get("name", "")))


def chinese_names(appids: list[int]) -> dict[int, str]:
    names = {}
    for start in range(0, len(appids), 50):
        response = call("IStoreBrowseService/GetItems", {
            "ids": [{"appid": appid} for appid in appids[start:start + 50]],
            "context": {"language": "schinese", "country_code": "US"}, "data_request": {},
        })
        for item in response["store_items"]:
            if re.search(r"[\u3400-\u9fff]", item.get("name") or ""):
                names[item["appid"]] = item["name"]
    return names


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--total", type=int, default=500)
    parser.add_argument("--min-reviews", type=int, default=2000)
    args = parser.parse_args()

    catalog = json.loads((CATALOG / "demo-catalog.json").read_text(encoding="utf-8"))
    chosen = {record["artwork"]["appId"]: record["name"] for record in catalog}
    for appid, name in json.loads((HERE / "seed_games.json").read_text(encoding="utf-8")).items():
        chosen.setdefault(int(appid), name)

    ranked = {}
    for name, tag in GAMEPLAY_TAGS.items():
        items = [item for item in query(tag, 200) if usable(item, args.min_reviews)]
        items.sort(key=lambda item: -item["reviews"]["summary_filtered"]["review_count"])
        ranked[name] = items
        print(f"{name}: {len(items)}")
    while len(chosen) < args.total and any(ranked.values()):
        for items in ranked.values():
            while items and items[0]["appid"] in chosen:
                items.pop(0)
            if items and len(chosen) < args.total:
                item = items.pop(0)
                chosen[item["appid"]] = item["name"]

    localized = chinese_names(list(chosen))
    games = [{"appId": appid, "name": name, **({"nameZh": localized[appid]} if appid in localized else {})}
             for appid, name in chosen.items()]
    rows = ",\n".join("  " + json.dumps(game, ensure_ascii=False) for game in games)
    (HERE / "games.json").write_text(f"[\n{rows}\n]\n", encoding="utf-8")
    print(f"{len(games)} games, {len(localized)} with a Chinese store name")


if __name__ == "__main__":
    main()
