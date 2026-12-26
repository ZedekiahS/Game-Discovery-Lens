"""Regression checks for cited answers and the local benchmark scorer."""
from dataclasses import replace
import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from app.scripts import evaluate_knowledge as benchmark
from app.services.patch_notes import source_writer as writer
from app.services.patch_notes.knowledge_import import NOTES
from app.services.patch_notes.source_store import CommunityIndex
from app.services.patch_notes.source_types import Source


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama",
                                        deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="local")
        self.model = self.enterContext(patch.object(writer, "request_json"))

    def test_subject_and_evidence_unit_outweigh_an_incidental_match(self):
        panel = Source("wiki", "wiki:427520:panel", "Panel", "", "Author", "",
                       ["The first model fits here.", "The peak is 30 kW."], aliases=["面板"])
        other = replace(panel, key="wiki:427520:different", title="Storage", author=NOTES,
                        passages=["面板的峰值功率是储能的影响因素。 Panels provide power."], aliases=["储能"])
        index = CommunityIndex([other, panel], "", np.array([]), None, app_id=427520)
        first = index.search("wiki", "面板的峰值功率是多少？", [])[0]
        self.assertEqual(first, (panel, panel.passages[1]))

    def test_same_language_exact_excerpt_without_model(self):
        card = SimpleNamespace(author=NOTES, title="测试设备 · Device", key="wiki:item",
                               excerpt="测试设备峰值为 8 kW。 A device peaks at 8 kW.")
        reply, method = writer.answer(427520, "测试设备的峰值功率是多少？", "zh", [card], self.settings)
        self.assertEqual((reply.text, reply.quote, method), ("测试设备峰值为 8 kW。", reply.text, "extractive"))
        self.model.assert_not_called()

    def test_no_cross_article_or_unverified_number(self):
        card = SimpleNamespace(author="Wiki", title="Generator", key="wiki:1",
                               excerpt="It was invented in 2018. It produces 300 kW.")
        other = SimpleNamespace(author="Wiki", title="Pump", key="wiki:2", excerpt="A pump uses 10 kW.")
        self.model.return_value = {"source": 1, "text": "输出功率为 10 kW。"}
        result = writer.answer(427520, "发电机的功率？", "zh", [card, other], self.settings)
        self.assertEqual(result, (writer.Summary(), None))
        self.assertNotIn("2018", self.model.call_args.args[1])
        self.assertNotIn("Pump", self.model.call_args.args[1])
        self.model.return_value = {"source": 1, "text": "输出功率为 300 kW。"}
        reply, method = writer.answer(427520, "发电机的功率？", "zh", [card, other], self.settings)
        self.assertEqual((method, reply.key, reply.quote), ("deepseek", "wiki:1", "It produces 300 kW."))

    def test_english_thousands_separator_does_not_change_the_amount(self):
        card = SimpleNamespace(author="Wiki", key="wiki:cost", title="Price", excerpt="The price is 2,500g.")
        for amount, valid in ((2500, True), (500, False)):
            self.model.return_value = {"source": 1, "text": f"花费 {amount} 金。"}
            reply, _ = writer.answer(413150, "要花费多少金？", "zh", [card], self.settings)
            self.assertEqual(bool(reply.text), valid)

    def test_irrelevant_quantity_and_unreleased_content_abstain(self):
        card = SimpleNamespace(author=NOTES, key="wiki:item", title="箱子 · Chest",
                               excerpt="箱子有 12 格。 A chest has 12 slots.")
        for query in ("箱子消耗多少千瓦？", "明年箱子有多少格？", "星露谷物语的箱子有多少格？"):
            with self.subTest(query=query):
                self.assertEqual(writer.answer(427520, query, "zh", [card], self.settings), (writer.Summary(), None))
        self.model.assert_not_called()


class EvaluationTests(unittest.TestCase):
    def test_fixed_sets_resolve_and_partial_runs_are_rejected(self):
        for path in (benchmark.FIXTURE, benchmark.FIXTURE.with_name("knowledge-wiki-questions.json")):
            qs = json.loads(path.read_text(encoding="utf-8"))
            benchmark.targets(qs)
            with self.assertRaises(ValueError):
                benchmark.score(qs, [])

    def test_correct_number_needs_the_actual_passage_and_fresh_source(self):
        q = {"key": "wiki:1", "patterns": ["42"]}
        card = {"key": q["key"], "excerpt": "Answer 42."}
        reply = {"key": q["key"], "quote": "Answer 42.", "text": "42"}
        anchor = hashlib.sha256(card["excerpt"].encode()).hexdigest()
        self.assertEqual(benchmark.grade(q, anchor, [card], reply)["grounded"], 1)
        for change in ({"key": "wiki:2"}, {"quote": "42 items"}, {"quote": "Answer"}, {"text": "0"}):
            self.assertFalse(benchmark.grade(q, anchor, [card], reply | change)["grounded"])
        self.assertFalse(benchmark.grade(q, anchor, [card | {"stale": True}], reply)["grounded"])
        self.assertFalse(benchmark.grade(q, anchor, [card | {"excerpt": "Not 42."}], reply)["grounded"])
        self.assertFalse(benchmark.grade({"key": ""}, "", [], reply)["refused"])
