"""Exercise the documentation example without registering a fictitious Steam game."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from app.services.patch_notes import knowledge, knowledge_import, source_store, store, warhammer
from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.index import PatchIndex, SourcePost

CATALOG = Path(__file__).resolve().parents[2] / "docs" / "examples" / "knowledge"
GAME = 900001


def announcement(number, title, change):
    return SourcePost(str(number), title, None, f"https://store.steampowered.com/news/app/{GAME}/view/{number}",
                      1768000000 + number, f"[list][*]{change}[/list]", "")


class KnowledgeOnboardingTests(unittest.TestCase):
    def setUp(self):
        self.assertNotIn(GAME, knowledge.PROFILES)
        self.assertNotIn(GAME, store.GAMES)
        profiles = knowledge.load_profiles(CATALOG)
        self.assertEqual(set(profiles), {GAME})
        self.enterContext(patch.dict(knowledge.PROFILES, profiles))
        self.enterContext(patch.object(knowledge_import, "CATALOG", CATALOG))
        profile = profiles[GAME]
        game = store.PatchGame(GAME, profile.name, profile.name_zh)
        self.enterContext(patch.dict(store.GAMES, {GAME: game}))
        self.examples = profile.examples.model_dump()
        self.index = PatchIndex([
            announcement(1, "Lantern Valley 1.2.3 Update", "Increased the glow lantern radius from 3 to 5 tiles."),
            announcement(2, "Lantern Valley 1.2.4 Beta", "The wooden bridge now requires 6 cedar planks."),
            announcement(3, "Lantern Valley 1.2.5 Preview", "The wooden bridge will require 9 cedar planks."),
        ], game.manual(), app_id=GAME)

    def test_english_announcements_are_searchable_in_both_languages(self):
        latest = Answerer(self.index).latest
        self.assertEqual({branch: post.version for branch, post in latest.items()}, {"main": "1.2.3", "beta": "1.2.4"})
        expected = [("main", "5 tiles"), ("beta", "6 cedar planks")]
        for example, (branch, detail) in zip(self.examples["official"], expected, strict=True):
            for language in ("zh", "en"):
                with self.subTest(branch=branch, language=language):
                    hit, = warhammer.search(self.index, example[language])
                    self.assertEqual(hit.post.branch, branch)
                    self.assertIn(detail, hit.text)

    def test_offline_notes_are_searchable_only_in_their_own_game(self):
        request = Mock(side_effect=AssertionError("The example should work offline"))
        warnings = []
        folder = self.enterContext(TemporaryDirectory())
        sources = knowledge_import.fetch_sources(GAME, {}, warnings, cache_dir=Path(folder), request=request)
        request.assert_not_called()
        self.assertEqual(warnings, [])
        self.assertEqual(knowledge_import.coverage(GAME, sources)["notes"], 2)
        source_store.save(folder, sources, None, app_id=GAME)
        with patch.object(source_store.reranker, "local", return_value=None):
            community = source_store.current(folder, app_id=GAME)
        for kind, expected, detail in (("wiki", "wiki:900001:glow-lantern", "5 tiles"),
                                       ("guide", "body:900001:wooden-bridge", "8 cedar planks")):
            for language in ("zh", "en"):
                with self.subTest(kind=kind, language=language):
                    query = self.examples[kind][0][language]
                    source, text = community.search(kind, query, warhammer._terms(self.index, query))[0]
                    self.assertEqual(source.key, expected)
                    self.assertIn(detail, text)
                    self.assertRegex(source.url, r"^https://wiki\.example\.org/[^?]+\?oldid=\d+$")
        with self.assertRaises(ValueError):
            source_store.save(folder, sources, None, app_id=413150)
        self.assertIsNone(source_store.current(folder, app_id=413150))
