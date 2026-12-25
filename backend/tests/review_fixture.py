"""A few invented reviews of real games, for tests that need stored review sentences."""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.services.reviews import store
from tests.patch_notes_fixture import HashEmbedder

FETCHED_ON = date(2026, 12, 25)
STARDEW, TERRARIA, SUBNAUTICA = 413150, 105600, 264710
# (review, recommended, sentence)
SENTENCES = {
    STARDEW: [
        (1, True, "Quiet fishing after work is the most relaxing thing here."),
        (1, True, "I love the fishing and the quiet mornings after work."),
        (2, False, "The fishing after work gets boring."),
    ],
    TERRARIA: [
        (3, True, "Digging down and finding a new boss never gets old."),
        (4, True, "This fucking fishing quest again."),
    ],
    SUBNAUTICA: [(5, True, "The deep ocean is beautiful and terrifying.")],
}


def save_reviews(db: Session, sentences: dict = SENTENCES) -> None:
    for app_id, rows in sentences.items():
        rows = [{"review": str(review), "positive": positive, "text": text} for review, positive, text in rows]
        vectors = HashEmbedder().encode([row["text"] for row in rows])
        store.save_game(db, app_id, len({row["review"] for row in rows}), FETCHED_ON, rows, vectors)
