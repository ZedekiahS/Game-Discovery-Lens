"""The review search stays local. Only a separate request can ask for recommendations."""
from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.api import review_search
from app.db.database import get_db
from app.main import app
from app.schemas import ReviewReasonOut
from app.services.deepseek import AIProviderError
from app.services.reviews.store import Match, Stored
from tests.patch_notes_fixture import HashEmbedder
from tests.review_fixture import FETCHED_ON, SENTENCES, STARDEW

SEARCH = "/api/review-search"
REASONS = f"{SEARCH}/reasons"
QUESTION = {"query": "下班后安静钓鱼", "language": "zh"}
QUOTE = SENTENCES[STARDEW][0][2]


class ReviewReasonsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.release = Mock()
        self.db = Mock(info={"release_turn": self.release})
        self.enterContext(patch.dict(app.dependency_overrides, {get_db: lambda: self.db}))
        self.writer = self.enterContext(patch.object(review_search, "writer"))
        self.writer.is_enabled.return_value = True
        self.embedder = self.enterContext(patch.object(review_search, "review_embedder", return_value=HashEmbedder()))
        self.stored = self.enterContext(patch.object(review_search, "stored", return_value=Stored(1, 1, 1, FETCHED_ON)))
        self.nearest = self.enterContext(patch.object(review_search, "nearest", return_value=[
            Match(STARDEW, 1, True, QUOTE, 0.9),
        ]))
        self.client = self.enterContext(TestClient(app))

    def test_only_the_separate_request_writes_from_the_same_local_matches(self) -> None:
        search = self.client.post(SEARCH, json={"query": QUESTION["query"]}).json()
        self.assertTrue(search["reasonsEnabled"])
        self.writer.write.assert_not_called()

        def write(results, language, settings):
            self.db.close.assert_called_once()
            self.release.assert_called_once()
            self.assertEqual(language, "zh")
            self.assertEqual([game.model_dump(by_alias=True) for game in results], search["results"])
            return [ReviewReasonOut(app_id=STARDEW, reason="适合下班后安静钓鱼。", sources=[QUOTE])]

        self.writer.write.side_effect = write
        response = self.client.post(REASONS, json=QUESTION)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"reasons": [
            {"appId": STARDEW, "reason": "适合下班后安静钓鱼。", "sources": [QUOTE]},
        ]})
        self.assertEqual(self.nearest.call_count, 2)

    def test_disabled_or_blank_requests_skip_retrieval_and_generation(self) -> None:
        self.assertEqual(self.client.post(REASONS, json={**QUESTION, "query": "  "}).json(), {"reasons": []})
        self.writer.is_enabled.return_value = False
        self.assertEqual(self.client.post(REASONS, json=QUESTION).json(), {"reasons": []})
        self.embedder.assert_not_called()
        search = self.client.post(SEARCH, json={"query": "fishing"}).json()
        self.assertFalse(search["reasonsEnabled"])
        self.assertTrue(search["results"])
        self.writer.write.assert_not_called()

    def test_missing_model_import_or_matches_never_calls_the_writer(self) -> None:
        self.nearest.return_value = []
        self.assertEqual(self.client.post(REASONS, json=QUESTION).json(), {"reasons": []})
        self.stored.return_value = None
        self.assertEqual(self.client.post(REASONS, json=QUESTION).json(), {"reasons": []})
        self.embedder.return_value = None
        self.assertEqual(self.client.post(REASONS, json=QUESTION).json(), {"reasons": []})
        self.assertEqual(self.client.post(SEARCH, json={"query": "fishing"}).json(),
                         {"ready": False, "results": [], "source": None})
        self.writer.write.assert_not_called()

    def test_rejects_client_evidence_and_invalid_requests(self) -> None:
        for field in ({"sources": ["fake"]}, {"results": []}, {"language": "fr"}, {"query": "x" * 501}):
            with self.subTest(field=field):
                self.assertEqual(self.client.post(REASONS, json={**QUESTION, **field}).status_code, 422)
        self.embedder.assert_not_called()
        self.writer.write.assert_not_called()

    def test_no_verified_reason_returns_an_empty_list(self) -> None:
        self.writer.write.return_value = []
        response = self.client.post(REASONS, json={"query": "fishing", "language": "en"})
        self.assertEqual(response.json(), {"reasons": []})
        self.assertEqual(self.writer.write.call_args.args[1], "en")

    def test_provider_outage_does_not_take_down_local_search(self) -> None:
        self.writer.write.side_effect = AIProviderError("offline")
        self.assertEqual(self.client.post(REASONS, json=QUESTION).status_code, 503)
        self.assertTrue(self.client.post(SEARCH, json={"query": QUESTION["query"]}).json()["results"])
