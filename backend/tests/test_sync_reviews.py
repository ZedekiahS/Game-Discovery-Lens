"""Review imports must preserve existing data and indexes when a refresh fails."""
from __future__ import annotations

from concurrent.futures import Future
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np

from app.scripts import sync_reviews
from app.services.embeddings import DIMENSIONS
from app.services.reviews import steam, store
from tests.review_fixture import FETCHED_ON, STARDEW


class ReviewImportTests(unittest.TestCase):
    def test_missing_review_list_cannot_turn_into_a_partial_refresh(self) -> None:
        first = {"reviews": [{"recommendationid": "1"}], "cursor": "next"}
        with patch.object(steam, "call", side_effect=[first, {}]):
            with self.assertRaisesRegex(ValueError, f"{STARDEW} on page 2"):
                steam.fetch_reviews(STARDEW, pause=0)

    def test_an_empty_page_ends_pagination(self) -> None:
        first = {"reviews": [{"recommendationid": "1"}], "cursor": "next"}
        for last in ({"reviews": []}, {"query_summary": {"num_reviews": 0}}):
            with self.subTest(last=last), patch.object(steam, "call", side_effect=[first, last]):
                found = steam.fetch_reviews(STARDEW, pause=0)
                self.assertEqual([row["recommendationid"] for row in found], ["1"])

    def test_empty_import_never_deletes_or_marks_a_game_as_complete(self) -> None:
        db = Mock()
        with self.assertRaisesRegex(ValueError, str(STARDEW)):
            store.save_game(db, STARDEW, FETCHED_ON, [], np.empty((0, DIMENSIONS)))
        self.assertEqual(db.mock_calls, [])

    def test_failed_bulk_refresh_leaves_the_index_in_place(self) -> None:
        failed = Future()
        failed.set_exception(FileNotFoundError("missing reviews"))
        with (
            patch.object(sys, "argv", ["sync_reviews", "--refresh", "--games", "60"]),
            patch.object(sync_reviews, "LocalEmbedder"),
            patch.object(sync_reviews, "SessionLocal"),
            patch.object(sync_reviews, "engine") as engine,
            patch.object(sync_reviews, "ProcessPoolExecutor") as pool,
        ):
            pool.return_value.__enter__.return_value.submit.return_value = failed
            with self.assertRaisesRegex(FileNotFoundError, "missing reviews"):
                sync_reviews.main()
        self.assertEqual(engine.mock_calls, [])
