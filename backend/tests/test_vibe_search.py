from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.vibe_search import CATALOG, VibeIndex, get_vibe_index

ROOT = Path(__file__).resolve().parents[2]


class VibeSearchContractTests(unittest.TestCase):
    """The browser demo runs the same cases in frontend/tests/vibe-search.test.ts."""

    @classmethod
    def setUpClass(cls) -> None:
        fixture = json.loads((ROOT / "tests/fixtures/vibe-search.json").read_text(encoding="utf-8"))
        vocabulary = json.loads((CATALOG / "vibe-vocabulary.json").read_text(encoding="utf-8"))
        cls.index = VibeIndex(fixture["index"], vocabulary)
        cls.cases = fixture["cases"]

    def test_shared_cases(self) -> None:
        for case in self.cases:
            with self.subTest(query=case["query"]):
                self.assertEqual(self.index.search(case["query"]), case["expected"])

    def test_route_returns_the_same_answers(self) -> None:
        with TestClient(app) as client, patch("app.api.vibe_search.get_vibe_index", return_value=self.index):
            for case in self.cases:
                with self.subTest(query=case["query"]):
                    response = client.post("/api/vibe-search", json={"query": case["query"]})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json(), case["expected"])

    def test_route_limits_the_query_length(self) -> None:
        with TestClient(app) as client:
            self.assertEqual(client.post("/api/vibe-search", json={"query": "像" * 501}).status_code, 422)


class VibeSnapshotTests(unittest.TestCase):
    """The published snapshot must be usable without running the offline pipeline."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.index = get_vibe_index()

    def test_every_catalog_game_can_be_a_reference(self) -> None:
        catalog = json.loads((CATALOG / "demo-catalog.json").read_text(encoding="utf-8"))
        missing = [game["name"] for game in catalog if game["artwork"]["appId"] not in self.index.games]
        self.assertEqual(missing, [])

    def test_both_languages_reach_the_same_answer(self) -> None:
        chinese, english = self.index.search("像星露谷，但更阴暗一点"), self.index.search("Like Stardew Valley, but darker")
        self.assertEqual(chinese, english)
        self.assertEqual(chinese["reference"]["name"], "Stardew Valley")
        self.assertEqual(chinese["direction"], {"axis": "dark", "sign": 1})
        self.assertIsNone(chinese["unrecognized"])

    def test_directed_answers_move_the_way_the_player_asked(self) -> None:
        for query, side, sign in (("like Stardew Valley but darker", 0, 1), ("like Dark Souls III but easier", 0, -1)):
            with self.subTest(query=query):
                answer = self.index.search(query)
                self.assertTrue(answer["results"])
                reference = self.index.games[answer["reference"]["appId"]]
                axis = answer["direction"]["axis"]
                for result in answer["results"]:
                    game = self.index.games[result["appId"]]
                    gap = game.counts[axis][side] / game.reviews - reference.counts[axis][side] / reference.reviews
                    self.assertGreater(gap * sign, 0, game.name)

    def test_records_are_complete(self) -> None:
        self.assertEqual(self.index.source["games"], len(self.index.games))
        self.assertEqual(self.index.source["reviews"], sum(game.reviews for game in self.index.games.values()))
        for game in self.index.games.values():
            with self.subTest(game=game.name):
                self.assertEqual(len(game.profile), 384)
                self.assertLessEqual(set(game.concepts), set(self.index.concepts))
                self.assertLessEqual(set(game.mentions) | set(game.compared), set(self.index.games))
                self.assertTrue(all(0 <= count <= game.reviews for pair in game.counts.values() for count in pair))
                quotes = [*game.quotes.values(), *(text for pair in game.compared.values() for text in pair.values())]
                self.assertTrue(all(text == text.strip() and "\r" not in text and "http" not in text for text in quotes))


if __name__ == "__main__":
    unittest.main()
