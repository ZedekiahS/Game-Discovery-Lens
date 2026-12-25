"""Answer any sentence with the games whose players wrote something close to it."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.services.embeddings import Embedder
from app.services.reviews.clean import quotable, quote
from app.services.reviews.store import Match, nearest
from app.services.vibe_search import VibeIndex, describe

# How many sentences are taken from the index, and how many of them can count for one game.
NEAREST = 200
PER_GAME = 8
GAMES = 5
# Sentences below this have little to do with the question, even when nothing closer exists.
CLOSE_ENOUGH = 0.45
QUOTES = 3


@dataclass(frozen=True)
class RankedGame:
    app_id: int
    matches: list[Match]


def rank(matches: list[Match]) -> list[RankedGame]:
    """Games by how many of the closest sentences are theirs, and how close those are."""
    matches = [match for match in matches if match.similarity >= CLOSE_ENOUGH]
    if not matches:
        return []
    by_game = defaultdict(list)
    for match in sorted(matches, key=lambda match: -match.similarity):
        by_game[match.app_id].append(match)
    # Measured from the last sentence that counts, so that one good sentence beats several middling ones.
    floor = min(match.similarity for match in matches)
    score = {app_id: sum(match.similarity - floor for match in found[:PER_GAME]) for app_id, found in by_game.items()}
    return [RankedGame(app_id, by_game[app_id]) for app_id in sorted(score, key=lambda app_id: (-score[app_id], app_id))]


def quotes(matches: list[Match]) -> list[dict]:
    """The closest sentences that can be shown, one per review."""
    shown, reviews = [], set()
    for match in matches:
        text = quote(match.text)
        if match.review_id in reviews or not quotable(text):
            continue
        reviews.add(match.review_id)
        shown.append({"text": text, "positive": match.positive})
        if len(shown) == QUOTES:
            break
    return shown


def search_reviews(db: Session, embedder: Embedder, games: VibeIndex, sentence: str) -> list[dict]:
    return pick_games(nearest(db, embedder.encode([sentence])[0], NEAREST), games)


def pick_games(matches: list[Match], games: VibeIndex) -> list[dict]:
    results = []
    for game in rank(matches):
        shown = quotes(game.matches)
        if game.app_id in games.games and shown:
            results.append({**describe(games.games[game.app_id]), "mentions": len({m.review_id for m in game.matches}), "quotes": shown})
        if len(results) == GAMES:
            break
    return results
