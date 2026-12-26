"""End-to-end API contracts with isolated local files and no public network calls."""
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.api import warhammer_sources as api
from app.db.database import get_db
from app.main import app
from app.scripts.sync_warhammer_sources import digests
from app.services.deepseek import AIProviderError
from app.services.patch_notes import source_store, source_writer
from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.freshness import assess
from app.services.patch_notes.glossary import Manual
from app.services.patch_notes.index import PatchIndex, SourcePost
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.store import WARHAMMER
from tests.patch_notes_fixture import HashEmbedder

BASE = "/api/patch-notes/sources"
PAGE = "https://steamcommunity.com/sharedfiles/filedetails/?id="
MOUNTS = "Mounts now automatically unlock for all mounted characters—no skill points necessary!"
CYCLE = "Age of Reckonings and their subsequent rewards now last for 15 turns (from 10)."
WIKI = "Dwarf miners can be deployed underground."


def archive(*extra):
    def post(day, version, *lines):
        return SourcePost(str(day), "Patch " + version, None, PAGE + str(day), day * 86400,
                          "[list][*]" + "[*]".join(lines) + "[/list]", "")

    return Answerer(PatchIndex([
        post(1, "1.2.0", MOUNTS),
        post(2, "5.0.3", CYCLE,
             'Grudge targets are now defined based on the factions you share a land border with rather than all "met" factions.'),
        post(3, "5.1.3", "Fixed an issue where barricades would give units a 10% ammunition replenish each time the unit docked to them"),
        post(4, "9.0.6", "Updated the Steam Tank cannon.",
             "Fixed issue where Elspeth was able to construct more than 5 Gardens of Morr.",
             "Resolved an issue where the Empire's Steam Tank would fail to fire its main cannon after engaging in melee combat."),
        post(5, "10.0 Beta", "Garrisons are no longer reinforcements and now enter the battle from the start."),
        *extra,
    ], Manual.load(WARHAMMER.glossary), app_id=WARHAMMER.app_id))


class GuideFreshnessTests(unittest.TestCase):
    def test_only_a_relevant_live_change_can_refute_advice(self):
        data = archive()
        for text, version, proof in (
            ("坐骑需要消耗技能点解锁", "1.1.0", MOUNTS),
            ("Unlocking mounts costs skill points.", "", MOUNTS),
            ("矮人的清算时代每 10 回合结算", "v5.0", CYCLE),
            ("Each Age of Reckoning lasts 10 turns.", "4.0.1", CYCLE),
        ):
            with self.subTest(text=text):
                result = assess(data, text, version)
                self.assertEqual(result.status, "outdated")
                self.assertEqual(result.evidence[0].text, proof)
                self.assertEqual(result.evidence[0].url, PAGE + ("1" if proof == MOUNTS else "2"))
        for text in ("坐骑不需要消耗技能点", "解锁坐骑需要消耗技能点吗？", "Mounts do not cost skill points.",
                     "以前清算时代持续10回合，现在持续15回合。", "Garrisons are reinforcements.",
                     "围城前先换掉坐骑", "Age of Reckoning now lasts 15 turns."):
            with self.subTest(text=text):
                self.assertNotEqual(assess(data, text, "1.1").status, "outdated")
        self.assertEqual(assess(data, "坐骑需要消耗技能点解锁", "10.0").status, "unknown")
        self.assertEqual(assess(None, "坐骑需要消耗技能点解锁").status, "unknown")

    def test_version_age_without_a_contradiction(self):
        data = archive()
        self.assertEqual(assess(data, "蒸汽坦克要远离步兵", "9.0.5").status, "changed")
        self.assertEqual(assess(data, "Steam Tank tactics", updated="1970-01-04").status, "changed")
        self.assertEqual(assess(data, "Steam Tank tactics", updated="1970-01-06").status, "unknown")
        self.assertEqual(assess(data, "Steam Tank tactics", "9.0.6").status, "current")
        self.assertEqual(assess(data, "Use red paint.", "1.0").status, "unknown")
        self.assertEqual(assess(data, "Use red paint.", "9.0.6 beta").status, "unknown")

    def test_later_reversal_cannot_be_silently_overruled_by_an_older_patch(self):
        change = "Mounts cost skill points again."
        data = archive(SourcePost("6", "Patch 10.0", None, PAGE + "6", 6 * 86400, f"[list][*]{change}[/list]", ""))
        verdict = assess(data, "坐骑需要消耗技能点解锁")
        self.assertEqual(verdict.status, "changed")
        self.assertEqual([e.text for e in verdict.evidence], [change, MOUNTS])

    def test_negation_and_separate_sentences_do_not_create_false_warnings(self):
        data = archive()
        self.assertEqual(assess(data, "蒸汽坦克近战后无法开火。").status, "outdated")
        for text in ("坐骑解锁不花技能点。", "路障不会恢复弹药。", "骑上坐骑！英雄需要技能点。",
                     "坐骑解锁后用技能点学习魔法。", "路障附近让工程师恢复弹药。", "莫尔花园不能超过5座。",
                     "You cannot get a 10% ammunition refill by docking at barricades."):
            with self.subTest(text=text):
                self.assertNotEqual(assess(data, text).status, "outdated")

    def test_community_digests_are_checked_per_passage(self):
        data = archive()
        results = [[assess(data, p).status for p in source.passages] for source in digests()]
        self.assertEqual(results, [["outdated", "outdated"], ["outdated"], ["unknown", "unknown"]])


class CommunityApiTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.settings = SimpleNamespace(model_dir=self.folder, warhammer_rag=True, deepseek_api_key="ollama",
                                        deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="deepseek-r1:14b")
        self.enterContext(patch.object(api, "current_answerer", return_value=archive()))
        self.enterContext(patch.object(api, "get_settings", return_value=self.settings))
        self.enterContext(patch.dict(app.dependency_overrides, {get_db: lambda: Mock(info={})}))
        self.enterContext(patch.object(source_store, "local_embedder", return_value=HashEmbedder()))
        self.client = self.enterContext(TestClient(app))
        self.sources = [
            Source("wiki", "wiki:1", "Miners", "https://totalwarwarhammer.fandom.com/wiki/Miners",
                   "Wiki", "", [WIKI], aliases=["矿工"]),
            Source("guide", "guide:2", "Old guide", PAGE + "2", "Player", "", ["Unlocking mounts costs skill points."]),
            Source("mod", "mod:3", "First", PAGE + "3", "Developer", "", ["Incompatible with Second."]),
            Source("mod", "mod:4", "Second", PAGE + "4", "Maker", "", ["Overhaul."]),
        ]

    def publish(self):
        source_store.save(self.folder, self.sources, HashEmbedder())

    def test_atomic_snapshot_validates_metadata_and_reloads_after_refresh(self):
        self.assertEqual(self.client.get(BASE).json()["counts"]["mod"], 0)
        self.assertEqual(self.client.post(BASE + "/search", json={"kind": "wiki"}).status_code, 503)
        self.publish()
        response = self.client.get(BASE).json()
        self.assertEqual(response["counts"], {"wiki": 1, "guide": 1, "mod": 2})
        self.assertEqual(response["current"], "9.0.6")
        self.assertTrue(response["summaries"])
        with self.assertRaises(ValueError):
            source_store.save(self.folder, self.sources[1:], None)
        self.sources[0].url = "https://steamcommunity.com.invalid/1"
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(source_store.current(self.folder).sources["wiki:1"].title, "Miners")
        self.sources[0].url = PAGE + "1"
        self.sources[0].title = "New name"
        source_store.save(self.folder, self.sources, None)
        self.assertEqual(source_store.current(self.folder).sources["wiki:1"].title, "New name")

    def test_search_is_scoped_paginated_and_cites_an_official_change(self):
        self.sources.extend(Source("wiki", f"wiki:{i}", "Other", PAGE + str(i), "", "", ["Unrelated."])
                            for i in range(5, 15))
        self.publish()
        result = self.client.post(BASE + "/search", json={"kind": "wiki", "query": "矿工"}).json()
        self.assertEqual(result["results"][0]["excerpt"], WIKI)
        result = self.client.post(BASE + "/search", json={"kind": "wiki", "offset": 8}).json()
        self.assertEqual((result["total"], len(result["results"])), (11, 3))
        result = self.client.post(BASE + "/search", json={"kind": "guide"}).json()["results"][0]
        self.assertEqual(result["status"], "outdated")
        self.assertEqual(result["evidence"][0]["text"], MOUNTS)
        self.assertNotIn("passages", result)
        check = self.client.post(BASE + "/check", json={"text": "坐骑需要消耗技能点解锁", "version": "1.1"})
        self.assertEqual(check.json()["evidence"], result["evidence"])
        for text in ("   ", "a" * 801):
            self.assertEqual(self.client.post(BASE + "/check", json={"text": text}).status_code, 422)

    def test_compare_both_directions_and_do_not_let_a_url_select_an_item(self):
        self.publish()
        pair = {"kind": "mod", "mod": "mod:4", "other": "mod:3"}
        cards = self.client.post(BASE + "/search", json=pair).json()["results"]
        self.assertEqual([card["status"] for card in cards], ["conflict", "conflict"])
        self.assertEqual(cards[0]["evidence"][0]["url"], PAGE + "3")
        for invalid in ({"mod": "mod:3"}, {"other": "wiki:1"}, {"other": PAGE + "3"}, {"kind": "guide"}):
            self.assertEqual(self.client.post(BASE + "/search", json=pair | invalid).status_code, 422)

    def test_summary_uses_local_sentence_identity_and_drops_unsupported_outputs(self):
        self.publish()
        params = {"kind": "wiki", "query": "miners", "language": "zh"}
        with patch.object(source_writer, "request_json", return_value={"source": 1, "text": "矿工可以部署在地下。"}) as model:
            result = self.client.post(BASE + "/summary", json=params).json()
            self.assertEqual(result, {"text": "矿工可以部署在地下。", "key": "wiki:1", "quote": WIKI})
            self.assertEqual(model.call_args.kwargs["model"], "deepseek-r1:14b")
            for bad in ({"source": 7, "text": "错误"}, {"source": 1, "text": "矿工可以部署 50 次。"},
                        {"source": True, "text": "错误"}, {"source": 1, "text": "访问 https://untrusted.example"}):
                model.return_value = bad
                self.assertIsNone(self.client.post(BASE + "/summary", json=params).json()["text"])
            model.side_effect = AIProviderError("unavailable")
            self.assertIsNone(self.client.post(BASE + "/summary", json=params).json()["text"])
            model.reset_mock()
            old = params | {"kind": "guide", "query": "mounts"}
            self.assertIsNone(self.client.post(BASE + "/summary", json=old).json()["text"])
            self.settings.deepseek_base_url = "https://api.deepseek.com/v1"
            self.assertIsNone(self.client.post(BASE + "/summary", json=params).json()["text"])
            model.assert_not_called()
