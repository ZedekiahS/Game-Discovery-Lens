from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Literal, TypedDict
from app.services.tag_semantics import available_tag_choices, conflicts_with_exclusions

SearchSortBy = Literal["name", "price", "rating", "review_count", "release_year", "revenue", "ownership"]
SearchSortDirection = Literal["asc", "desc"]

BUDGET_PRICE = 35
HIGH_RATING = 4.4
FREE_PRICE_PATTERN = r"(?<![a-z0-9])free(?:-to-play|\s+to\s+play)?(?![a-z0-9])|免费"

PRICE_PATTERNS = [
    r"(?<![a-z0-9])(?:under|below|less than|cheaper than|no more than|at most|up to|within)\s+\$?(\d+(?:\.\d+)?)(?!\.?\d)",
    r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:美元|美金|刀)\s*(?:以下|以内|之内|内)",
    r"\$\s*(\d+(?:\.\d+)?)\s*(?:以下|以内|之内|内)",
    r"(?:低于|不超过|不到|少于|最多)\s*\$?(\d+(?:\.\d+)?)(?!\.?\d)\s*(?:美元|美金|刀)?",
]
# The catalog has US dollar prices only; never reinterpret a yuan amount as dollars.
OTHER_CURRENCY_PATTERN = r"\d\s*(?:元|块)|[¥￥]\s*\d|人民币|(?<![a-z0-9])(?:rmb|cny)(?![a-z0-9])"

HIGH_RATING_ZH = r"(?<!最)高评?分|评分高"
# Same semantics as "highest rated" and "most reviews" in the English rules.
RANKING_ZH: list[tuple[str, SearchSortBy, SearchSortDirection]] = [
    (r"(?:评分|评价|口碑)最[高好]|最高评?分|最受好评|最好玩|最好的", "rating", "desc"),
    (r"(?:评价|评论|好评)最多", "review_count", "desc"),
    (r"最新", "release_year", "desc"),
    (r"最[老早]", "release_year", "asc"),
    (r"(?:收入|营收)最高", "revenue", "desc"),
    (r"拥有量最高|拥有最多", "ownership", "desc"),
]

# Shared with frontend/src/lib/search.ts so both parsers recognize the same words.
VOCABULARY = json.loads(
    (Path(__file__).resolve().parents[3] / "catalog" / "search-vocabulary.json").read_text(encoding="utf-8")
)
TITLE_ALIASES: dict[str, list[str]] = VOCABULARY["titleAliases"]
TAG_ALIASES: dict[str, list[str]] = VOCABULARY["tagAliases"]
CONVERSATION_ZH = re.compile("|".join(sorted(VOCABULARY["conversation"]["zh"], key=lambda word: (-len(word), word))))
CONVERSATION_EN = frozenset(VOCABULARY["conversation"]["en"])
# Chinese text touches Latin words without spaces (best解谜), so \b must use ASCII letters as in JavaScript.
ASCII_WORDS = re.IGNORECASE | re.ASCII
SEPARATORS = r"\s,，。、？！?!；;"


class SearchIntent(TypedDict):
    title_query: str | None
    max_price: float | None
    min_rating: float
    has_reviews: bool
    tags: list[str]
    excluded_tags: list[str]
    mode: Literal["player", "developer"]
    sort_by: SearchSortBy | None
    sort_direction: SearchSortDirection
    limit: int | None
    offset: int


def default_search_intent() -> SearchIntent:
    return {
        "title_query": None,
        "max_price": None,
        "min_rating": 0,
        "has_reviews": False,
        "tags": [],
        "mode": "player",
        "sort_by": None,
        "sort_direction": "asc",
        "limit": None,
        "offset": 0,
    }


def parse_search_intent(
    query: str, available_tags: list[str], available_titles: list[str] | None = None,
) -> SearchIntent:
    available_tags = available_tag_choices(available_tags)
    title, remainder = extract_title(query, available_titles or [])
    excluded, remainder = extract_excluded_tags(remainder, available_tags)
    original_text = remainder.lower()
    matched_tags, remainder = extract_positive_tags(original_text, available_tags)
    text = remainder
    if re.search(OTHER_CURRENCY_PATTERN, text, re.IGNORECASE):
        raise SearchQueryError("Prices are in US dollars. Enter a US dollar budget, such as under $20.")
    intent = default_search_intent()

    apply_product_constraints(text, intent)
    for pattern in PRICE_PATTERNS:
        remainder = re.sub(pattern, " ", remainder, flags=re.IGNORECASE)

    if has_any(text, ["developer", "catalog", "revenue", "开发者"]):
        intent["mode"] = "developer"

    apply_ranking_intent(text, intent)

    intent["tags"] = prioritize_tags(sorted(matched_tags), original_text)
    if excluded:
        if any(conflicts_with_exclusions(tag, excluded) for tag in intent["tags"]):
            raise SearchQueryError("A type cannot be both required and excluded. Revise the query.")
        intent["excluded_tags"] = excluded
    remainder = remove_filter_words(remainder, intent)
    remainder = remove_conversation(
        remainder, title is not None or has_conditions(intent), re.search(r"game|游戏", original_text) is not None,
    )
    intent["title_query"] = normalize_title(f"{title or ''} {remainder}")
    return intent


def extract_positive_tags(text: str, available_tags: list[str]) -> tuple[set[str], str]:
    # Consume complete phrases longest first, so nested words cannot add constraints
    # or ordinals (e.g. 第一 in 第一人称射击). Separate repeated terms still count.
    phrases = {tag.lower(): tag for tag in available_tags}
    for tag in available_tags:
        for alias in TAG_ALIASES.get(tag, []):
            phrases[alias] = tag
    for alias, tag in (("story", "Story Rich"), ("horror", "Horror")):
        if tag in available_tags:
            phrases[alias] = tag
    matched = set()
    for phrase in sorted(phrases, key=lambda p: (-len(p), p)):
        pattern = phrase_pattern(phrase, allow_game_suffix=True) if re.search(r"[a-z0-9]", phrase) else re.escape(phrase)
        if re.search(pattern, text, re.IGNORECASE):
            matched.add(phrases[phrase])
            text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    return matched, text


class SearchQueryError(ValueError):
    pass


NEGATION = r"(?<![a-z0-9])(?:but\s+)?(?:without|excluding|exclude|not|no(?!\s+more\s+than))(?![a-z0-9])\s*|(?:但是|但)?(?:不想玩|不想要|不要|不含|排除|非)\s*"


def extract_excluded_tags(text: str, available_tags: list[str]) -> tuple[list[str], str]:
    # Consume only supported type clauses. Titles have already been protected.
    phrases = {tag.lower(): tag for tag in available_tags}
    for tag in available_tags:
        for alias in TAG_ALIASES.get(tag, []):
            phrases[alias] = tag
    for alias, tag in (("story", "Story Rich"), ("horror", "Survival Horror")):
        if tag in available_tags:
            phrases[alias] = tag
    if "Horror" in available_tags:
        phrases.setdefault("恐怖", "Horror")
    choices = "|".join(re.escape(p) for p in sorted(phrases, key=lambda p: (-len(p), p))) or r"(?!)"
    term = re.compile(rf"(?:{choices})(?![a-z0-9])", re.IGNORECASE)
    # Bare 不/没有 also occur in ordinary wording (不错, 有没有), so they need a type right after them.
    negation = re.compile(rf"{NEGATION}|(?:不|(?<!有)没有)(?=(?:{choices})(?![a-z0-9]))", re.IGNORECASE)
    excluded = set()
    while match := negation.search(text):
        end = match.end()
        found = term.match(text, end)
        if not found:
            raise SearchQueryError("Only game-type exclusions are supported. Try 'without multiplayer' or edit Filters.")
        while found:
            excluded.add(phrases[found.group().lower()])
            if found.group().lower() in {"horror", "恐怖"}:
                excluded.update(tag for tag in ("Horror", "Survival Horror") if tag in available_tags)
            end = found.end()
            separator = re.match(r"\s*(?:and\b|or\b|、|和|或)\s*", text[end:], ASCII_WORDS)
            found = term.match(text, end + separator.end()) if separator else None
        text = text[:match.start()] + " " + text[end:]
    return sorted(excluded), text


def apply_product_constraints(text: str, intent: SearchIntent) -> None:
    """Apply recognized product conditions to text with quoted/known titles removed."""
    explicit_price = next((match for pattern in PRICE_PATTERNS if (match := re.search(pattern, text))), None)
    if re.search(FREE_PRICE_PATTERN, text, re.IGNORECASE):
        intent["max_price"] = 0
    elif explicit_price:
        intent["max_price"] = float(explicit_price.group(1))
    elif is_budget_price_query(text):
        intent["max_price"] = BUDGET_PRICE

    if has_any(text, ["highly rated", "top rated"]) or re.search(HIGH_RATING_ZH, text):
        intent["min_rating"] = HIGH_RATING
        intent["has_reviews"] = True
    elif has_any(text, ["good reviews", "review", "reviews", "rated", "有评价", "好评"]) or (chinese_ranking(text) or ("",))[0] in {"rating", "review_count"}:
        intent["has_reviews"] = True


def phrase_pattern(phrase: str, *, allow_game_suffix: bool = False) -> str:
    suffix = r"(?=$|[^a-z0-9]|games?(?![a-z0-9]))" if allow_game_suffix else r"(?![a-z0-9])"
    return rf"(?<![a-z0-9]){re.escape(phrase)}{suffix}"


def extract_title(query: str, available_titles: list[str]) -> tuple[str | None, str]:
    # Protect titles before interpreting words such as Space, First, or Survival.
    quoted = re.search(r'"([^"\n]+)"|“([^”\n]+)”|(?<![a-zA-Z0-9])\x27([^\x27\n]+)\x27(?![a-zA-Z0-9])', query)
    if quoted:
        title = next(group for group in quoted.groups() if group is not None)
        return canonical_title(title, available_titles), query[:quoted.start()] + " " + query[quoted.end():]
    phrases = [(title, title) for title in available_titles if title.strip()]
    phrases += [(alias, title) for title in available_titles for alias in TITLE_ALIASES.get(title, [])]
    for phrase, title in sorted(phrases, key=lambda item: (-len(item[0]), item[0].lower())):
        match = re.search(title_pattern(phrase), query, flags=re.IGNORECASE)
        if match:
            # "most expensive FPS" is a ranking even if a title is "Expensive FPS".
            if re.search(r"\b(?:most|least|highest|lowest)\s+$", query[:match.start()], ASCII_WORDS):
                continue
            return normalize_title(title), query[:match.start()] + " " + query[match.end():]
    # "age of empires" abbreviates one known title; do not strip its connecting words.
    partial = normalize_title(query)
    if partial and " " in partial and any(re.search(phrase_pattern(partial), title.lower()) for title in available_titles):
        return partial, " "
    return None, query


def title_pattern(phrase: str) -> str:
    # Chinese names may touch Latin words, but 哈迪斯3 is not 哈迪斯. Sequel numbers may follow a space.
    numbered = re.fullmatch(r"(.*[^\x00-\x7f])([a-z0-9]+)", phrase)
    source = rf"{re.escape(numbered[1])}\s*{re.escape(numbered[2])}" if numbered else re.escape(phrase)
    before = r"(?<![a-z0-9])" if phrase[0].isascii() else ""
    after = r"(?![a-z0-9])" if phrase[-1].isascii() else r"(?!\d)"
    return f"{before}{source}{after}"


def canonical_title(value: str | None, available_titles: list[str]) -> str | None:
    """Map a complete Chinese or alternate name to its catalog title; keep other text literal."""
    title = normalize_title(value)
    for name in available_titles:
        if title and any(re.fullmatch(title_pattern(alias), title) for alias in TITLE_ALIASES.get(name, [])):
            return normalize_title(name)
    return title


def normalize_title(value: object | None) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.lower().split()) or None


def remove_filter_words(text: str, intent: SearchIntent) -> str:
    text = re.sub(FREE_PRICE_PATTERN, " ", text, flags=re.IGNORECASE)
    phrases = [
        "most expensive", "highest price", "priciest", "cheapest", "lowest price", "least expensive",
        "cheap", "deal", "highest rated", "top rated", "best rated", "highly rated", "best",
        "most reviewed", "review volume", "most reviews", "newest", "latest", "most recent", "oldest",
        "highest revenue", "most revenue", "top revenue", "most owned", "highest ownership",
        "good reviews", "reviews", "review", "rated",
    ]
    for phrase in sorted(phrases, key=len, reverse=True):
        text = re.sub(phrase_pattern(phrase), " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\btop\s+\d{1,2}\b|\b(?:show|find|give me|list)\s+(?:the\s+)?\d{1,2}\b", " ", text, flags=ASCII_WORDS)
    text = re.sub(r"\b(?:first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th)\b", " ", text, flags=ASCII_WORDS)
    if intent["mode"] == "developer":
        text = re.sub(r"\b(?:developer|catalog|revenue|market|analysis)\b|开发者|分析", " ", text, flags=ASCII_WORDS)
    if intent["has_reviews"]:
        text = re.sub(rf"{HIGH_RATING_ZH}|有评价", " ", text)
    for pattern, _, _ in RANKING_ZH:
        text = re.sub(pattern, " ", text)
    if intent["has_reviews"]:
        text = re.sub(r"好评", " ", text)
    text = re.sub(r"第[一二三四五]\s*贵|最便宜|最贵|便宜|第[一二三四五]", " ", text)
    text = re.sub(r"\b(?:show|find|give\s+me|list|all|the|a|an|me|games?|please|with|and|for|of|dollars?|usd|premium)\b", " ", text, flags=ASCII_WORDS)
    return trim_punctuation(text)


def trim_punctuation(text: str) -> str:
    return text.strip(" \t\r\n,;:!?.，；：！？。、")


def has_conditions(intent: SearchIntent) -> bool:
    return bool(
        intent["tags"] or intent.get("excluded_tags") or intent["sort_by"] is not None
        or intent["max_price"] is not None or intent["has_reviews"] or intent["mode"] == "developer"
    )


def remove_conversation(text: str, recognized: bool, mentions_games: bool) -> str:
    """Drop polite or connecting words around recognized titles/conditions, but keep every unknown word.

    A segment is dropped only when it consists entirely of listed words, so 未知的星球 stays a
    literal title. If nothing was recognized, only a wholly conversational request for games is dropped.
    """
    segments = [part for part in re.split(rf"[{SEPARATORS}]+", text) if part]
    unknown = [part for part in segments if CONVERSATION_ZH.sub("", part)]
    if all(part.lower() in CONVERSATION_EN for part in unknown):
        return "" if recognized or mentions_games else text
    if not recognized or len(unknown) == len(segments):
        return text
    kept = re.sub(
        rf"[^{SEPARATORS}]+", lambda match: match.group() if CONVERSATION_ZH.sub("", match.group()) else " ", text,
    )
    return trim_punctuation(kept)


def normalize_search_intent(raw_intent: dict[str, object], available_tags: list[str]) -> SearchIntent:
    intent = default_search_intent()
    available_tag_lookup = {tag.lower(): tag for tag in available_tags}

    intent["title_query"] = normalize_title(get_first(raw_intent, "titleQuery", "title_query"))
    raw_price = get_first(raw_intent, "maxPrice", "max_price")
    intent["max_price"] = None if raw_price is None else clamp_number(raw_price, default=None, minimum=0, maximum=500)
    intent["min_rating"] = clamp_number(get_first(raw_intent, "minRating", "min_rating"), default=0, minimum=0, maximum=5)
    intent["has_reviews"] = coerce_bool(get_first(raw_intent, "hasReviews", "has_reviews"), default=False)

    raw_mode = str(raw_intent.get("mode", "player")).lower()
    intent["mode"] = "developer" if raw_mode == "developer" else "player"

    sort_by = normalize_sort_by(get_first(raw_intent, "sortBy", "sort_by"))
    if sort_by is not None:
        intent["sort_by"] = sort_by

    raw_sort_direction = str(get_first(raw_intent, "sortDirection", "sort_direction") or "").strip().lower()
    if raw_sort_direction in {"desc", "descending"}:
        intent["sort_direction"] = "desc"
    elif raw_sort_direction in {"asc", "ascending"}:
        intent["sort_direction"] = "asc"

    intent["limit"] = clamp_integer(get_first(raw_intent, "limit"), default=None, minimum=1, maximum=50)
    intent["offset"] = clamp_integer(get_first(raw_intent, "offset"), default=0, minimum=0, maximum=100) or 0

    raw_tags = raw_intent.get("tags", [])
    if isinstance(raw_tags, list):
        tags: list[str] = []
        for raw_tag in raw_tags:
            normalized_tag = str(raw_tag).strip().lower()
            tag = available_tag_lookup.get(normalized_tag)
            if tag and tag not in tags:
                tags.append(tag)
        intent["tags"] = tags[:3]

    raw_excluded = get_first(raw_intent, "excludedTags", "excluded_tags")
    if isinstance(raw_excluded, list):
        excluded = sorted({available_tag_lookup[str(tag).strip().lower()] for tag in raw_excluded if str(tag).strip().lower() in available_tag_lookup})
        if excluded:
            intent["excluded_tags"] = excluded
            intent["tags"] = [tag for tag in intent["tags"] if not conflicts_with_exclusions(tag, excluded)]

    return intent


def apply_ranking_intent(text: str, intent: SearchIntent) -> None:
    if has_any(text, ["most expensive", "highest price", "priciest"]) or "最贵" in text or re.search(r"第[一二三四五]\s*贵", text):
        intent["sort_by"] = "price"
        intent["sort_direction"] = "desc"
        if should_limit_superlative(text):
            intent["limit"] = 1
    elif has_any(text, ["cheapest", "lowest price", "least expensive"]) or "最便宜" in text:
        intent["sort_by"] = "price"
        intent["sort_direction"] = "asc"
        if should_limit_superlative(text):
            intent["limit"] = 1
    elif has_any(text, ["cheap", "deal"]) or "便宜" in text:
        intent["sort_by"] = "price"
        intent["sort_direction"] = "asc"
    elif ranking := chinese_ranking(text):
        intent["sort_by"], intent["sort_direction"] = ranking
    elif has_any(text, ["highest rated", "top rated", "best rated", "highly rated"]) or re.search(r"\bbest\b", text, ASCII_WORDS) or re.search(HIGH_RATING_ZH, text):
        intent["sort_by"] = "rating"
        intent["sort_direction"] = "desc"
    elif has_any(text, ["most reviewed", "review volume", "most reviews"]):
        intent["sort_by"] = "review_count"
        intent["sort_direction"] = "desc"
    elif has_any(text, ["newest", "latest", "most recent"]):
        intent["sort_by"] = "release_year"
        intent["sort_direction"] = "desc"
    elif has_any(text, ["oldest"]):
        intent["sort_by"] = "release_year"
        intent["sort_direction"] = "asc"
    elif has_any(text, ["highest revenue", "most revenue", "top revenue"]):
        intent["sort_by"] = "revenue"
        intent["sort_direction"] = "desc"
    elif has_any(text, ["most owned", "highest ownership"]):
        intent["sort_by"] = "ownership"
        intent["sort_direction"] = "desc"

    limit = parse_requested_limit(text)
    if limit is not None:
        intent["limit"] = limit
        if intent["sort_by"] is None:
            intent["sort_by"] = "rating"
            intent["sort_direction"] = "desc"

    ordinal_rank = parse_ordinal_rank(text)
    if ordinal_rank is not None:
        intent["offset"] = ordinal_rank - 1
        intent["limit"] = 1


def chinese_ranking(text: str) -> tuple[SearchSortBy, SearchSortDirection] | None:
    return next(((sort_by, direction) for pattern, sort_by, direction in RANKING_ZH if re.search(pattern, text)), None)


def is_budget_price_query(text: str) -> bool:
    if has_any(text, ["cheapest", "lowest price", "least expensive"]) or "最便宜" in text:
        return False
    return has_any(text, ["cheap", "deal"]) or "便宜" in text


def should_limit_superlative(text: str) -> bool:
    if parse_requested_limit(text) is not None:
        return False
    if re.search(r"\b(?:all|list)\b", text, ASCII_WORDS):
        return False
    if re.search(r"\bgames\b", text, ASCII_WORDS) and not re.search(r"\bgame\b", text, ASCII_WORDS):
        return False
    return True


def parse_requested_limit(text: str) -> int | None:
    patterns = [
        r"\btop\s+(\d{1,2})\b",
        r"\b(?:show|find|give me|list)\s+(?:the\s+)?(\d{1,2})\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, ASCII_WORDS)
        if match:
            return max(1, min(int(match.group(1)), 50))
    return None


def parse_ordinal_rank(text: str) -> int | None:
    ordinal_words = {
        "first": 1,
        "1st": 1,
        "second": 2,
        "2nd": 2,
        "third": 3,
        "3rd": 3,
        "fourth": 4,
        "4th": 4,
        "fifth": 5,
        "5th": 5,
    }
    chinese_ordinals = {
        "第一": 1,
        "第二": 2,
        "第三": 3,
        "第四": 4,
        "第五": 5,
    }
    for token, rank in chinese_ordinals.items():
        if token in text:
            return rank
    for token, rank in ordinal_words.items():
        if re.search(rf"\b{re.escape(token)}\b", text, ASCII_WORDS):
            return rank
    return None


def has_any(text: str, phrases: list[str]) -> bool:
    return any(re.search(phrase_pattern(phrase), text, re.IGNORECASE) for phrase in phrases)


def normalize_sort_by(value: object | None) -> SearchSortBy | None:
    if value is None:
        return None
    normalized = str(value).strip().lower().replace("-", "_")
    aliases: dict[str, SearchSortBy] = {
        "name": "name",
        "price": "price",
        "rating": "rating",
        "review_count": "review_count",
        "reviewcount": "review_count",
        "reviews": "review_count",
        "release_year": "release_year",
        "releaseyear": "release_year",
        "year": "release_year",
        "revenue": "revenue",
        "ownership": "ownership",
        "owners": "ownership",
    }
    return aliases.get(normalized)


def prioritize_tags(tags: list[str], text: str) -> list[str]:
    priority: list[str] = []

    def push(tag: str) -> None:
        if tag in tags and tag not in priority:
            priority.append(tag)

    if "multiplayer" in text:
        push("Multiplayer")
    if "survival" in text:
        push("Survival")
    if "story" in text:
        push("Story Rich")
    if "exploration" in text:
        push("Exploration")
    if "puzzle" in text:
        push("Puzzle")

    for tag in tags:
        push(tag)

    return priority[:3]


def get_first(values: dict[str, object], *keys: str) -> object | None:
    for key in keys:
        if key in values:
            return values[key]
    return None


def clamp_number(value: object | None, *, default: float | None, minimum: float, maximum: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default

    return min(max(number, minimum), maximum) if math.isfinite(number) else default


def clamp_integer(value: object | None, *, default: int | None, minimum: int, maximum: int) -> int | None:
    if value is None or value == "":
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default

    return min(max(number, minimum), maximum)


def coerce_bool(value: object | None, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes"}:
            return True
        if normalized in {"false", "0", "no"}:
            return False
    return default
