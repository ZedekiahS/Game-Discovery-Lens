"""Questions and citations are isolated by game, release, branch and source."""
from __future__ import annotations

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.api import patch_notes
from app.db.database import get_db
from app.main import app
from app.services.deepseek import AIProviderError
from app.services.patch_notes import writer
from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.glossary import Manual
from app.services.patch_notes.index import PatchIndex, SourcePost
from app.services.patch_notes.store import GAME, WARHAMMER

BASE = "/api/patch-notes"
QUESTION = {"appId": WARHAMMER.app_id, "question": "6.0.1 蒸汽坦克改了什么？"}
CANNON = "Fixed the Steam Tank cannon after melee combat."
CLAIM = {"source": 1, "quote": CANNON, "text": "修复了蒸汽坦克近战后的火炮问题。"}


def make_answerer():
    def post(day, title, content, gid=""):
        return SourcePost(gid or str(day), title, None, f"https://example.org/{gid or day}", day * 86400, content, "")

    posts = [
        post(1, "Hotfix 6.0.1", f"[list][*]{CANNON}[*]Fixed a problem with the siege towers.[/list]"),
        post(1, "Hotfix 6.0.1", "[h2]Armour[/h2][list][*]Medusa armour increased to 30.[/list]", "ca:1"),
        post(2, "Hotfix 6.0.3 available as opt-in Beta", "[list][*]Adjusted the Steam Tank charge.[/list]"),
        post(3, "Hotfix 6.0.3", "[list][*]Restored the Steam Tank charge.[/list]"),
        post(4, "Patch 6.1", "[list][*]Updated the Steam Tank visuals.[/list]"),
    ]
    return Answerer(PatchIndex(posts, Manual.load(WARHAMMER.glossary), app_id=WARHAMMER.app_id))


class WarhammerKnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.answerer = make_answerer()

    def test_versions_branches_and_latest_are_filtered_before_ranking(self):
        for query, expected in (
            ("v6.0.3", [("v6.0.3", "main")]),
            ("6.0.3 测试版什么时候转正？", [("v6.0.3", "main"), ("v6.0.3", "beta")]),
            ("v6.0.3 beta", [("v6.0.3", "beta")]),
            ("6.0.3 正式版蒸坦", [("v6.0.3", "main")]),
            ("6.1.0 蒸汽坦克", [("v6.1", "main")]),
            ("最新版本的蒸汽坦克", [("v6.1", "main")]),
            ("从 6.0.1 到 6.0.3 的蒸汽坦克", [("v6.0.1", "main"), ("v6.0.3", "beta"), ("v6.0.3", "main")]),
            ("6.0.3 之后蒸汽坦克", [("v6.1", "main")]),
        ):
            with self.subTest(query=query):
                answer = self.answerer.answer(query)
                self.assertCountEqual([(i.version, i.branch) for i in answer.items], expected)

    def test_no_claim_of_promotion_for_a_different_main_text(self):
        answer = self.answerer.answer("6.0.3 测试版和正式版蒸汽坦克")
        self.assertEqual({r.branch for r in answer.items}, {"main", "beta"})
        self.assertTrue(all(r.shipped_version is None for r in answer.items))

    def test_citation_links_to_the_actual_article(self):
        answer = self.answerer.answer("6.0.1 美杜莎")
        self.assertEqual(answer.items[0].url, "https://example.org/ca:1")
        self.assertEqual(answer.items[0].text, "Medusa armour increased to 30.")

    def test_unknown_versions_and_recommendations_do_not_imply_patch_evidence(self):
        for question in ("99.2 蒸汽坦克", "哪个阵容最强", "6.0.3 Steam Tank tier list"):
            answer = self.answerer.answer(question)
            self.assertEqual((answer.status, answer.items), ("not_found", []))


class KnowledgeApiTests(unittest.TestCase):
    def setUp(self):
        self.db = Mock(info={"release_turn": Mock()})
        self.settings = SimpleNamespace(model_dir="unused", warhammer_rag=True, warhammer_model="deepseek-r1:14b",
                                        deepseek_base_url="http://host.docker.internal:11434/v1",
                                        deepseek_api_key="ollama", ai_timeout_seconds=26, ai_enabled=False)
        self.enterContext(patch.dict(app.dependency_overrides, {get_db: lambda: self.db}))
        self.enterContext(patch.object(patch_notes, "get_settings", return_value=self.settings))
        self.current = self.enterContext(patch.object(patch_notes, "current_answerer", return_value=make_answerer()))
        self.model = self.enterContext(patch.object(writer, "request_json", return_value=CLAIM))
        self.client = self.enterContext(TestClient(app))

    def test_timeline_and_default_game(self):
        status = self.client.get(BASE, params={"appId": WARHAMMER.app_id}).json()
        self.assertTrue(status["summaries"])
        self.assertEqual([p["version"] for p in status["timeline"]], ["v6.1", "v6.0.3", "v6.0.3", "v6.0.1"])
        self.assertEqual(self.current.call_args.args[2], WARHAMMER)
        self.client.get(BASE)
        self.assertEqual(self.current.call_args.args[2], GAME)
        self.model.assert_not_called()

    def test_unknown_app_never_falls_back_to_the_other_game(self):
        self.assertEqual(self.client.get(BASE, params={"appId": 1}).status_code, 422)
        for path in ("/ask", "/summary"):
            self.assertEqual(self.client.post(BASE + path, json={**QUESTION, "appId": 1}).status_code, 422)
        self.current.assert_not_called()

    def test_generation_uses_only_visible_evidence_and_releases_db(self):
        answer = self.client.post(BASE + "/ask", json=QUESTION).json()
        self.model.assert_not_called()
        def generate(*args, **kwargs):
            self.db.close.assert_called_once()
            self.assertIn(CANNON, args[1])
            self.assertNotIn("6.0.3", args[1])
            self.assertEqual(kwargs["model"], "deepseek-r1:14b")
            return CLAIM
        self.model.side_effect = generate
        body = self.client.post(BASE + "/summary", json=QUESTION).json()
        self.assertEqual(body["sources"], [answer["answerId"]])
        self.assertIn("v6.0.1 正式版", body["text"])
        self.assertIn("[1]", body["text"])

    def test_unmatched_quotes_wrong_language_fake_numbers_or_provider_errors_return_no_summary(self):
        answer = make_answerer().answer(QUESTION["question"])
        for invalid in ({"source": 0}, {"source": "1"}, {"quote": "Made up."}, {"text": "强化了45点。"},
                        {"text": "In English."}, {"text": "不在原文[5]"}, {"text": QUESTION["question"]}):
            self.model.return_value = {**CLAIM, **invalid}
            self.assertIsNone(writer.write_local(answer, "zh", self.settings))
        self.model.side_effect = AIProviderError("offline")
        self.assertIsNone(writer.write_local(answer, "zh", self.settings))

    def test_citation_uses_the_actual_quote_only_within_the_same_release(self):
        answer = make_answerer().answer("v6.0.1")
        self.model.return_value = {**CLAIM, "source": 2}
        result = writer.write_local(answer, "zh", self.settings)
        self.assertEqual(result.sources, [answer.items[0].id])
        answer.items[1].branch = "beta"
        self.assertIsNone(writer.write_local(answer, "zh", self.settings))
        answer.items[1].branch, answer.items[1].version = "main", "v7.1"
        self.assertIsNone(writer.write_local(answer, "zh", self.settings))

    def test_refused_questions_and_nonlocal_endpoint_do_not_call_llm(self):
        self.client.post(BASE + "/summary", json={**QUESTION, "question": "v99.9"})
        self.settings.deepseek_base_url = "https://api.deepseek.com"
        self.client.post(BASE + "/summary", json=QUESTION)
        self.assertFalse(self.client.get(BASE, params={"appId": WARHAMMER.app_id}).json()["summaries"])
        self.model.assert_not_called()
