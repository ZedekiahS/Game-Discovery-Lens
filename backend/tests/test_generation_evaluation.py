"""Generation measurements must exclude automatic excerpts and preserve blind inputs."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.scripts import evaluate_generation as generation
from app.scripts.evaluate_knowledge import FIXTURE, targets
from app.services.patch_notes import reference, source_writer as writer


class GenerationEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.settings = SimpleNamespace(model_dir=str(self.folder), warhammer_rag=True, deepseek_api_key="ollama",
                                        deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="test-local")
        self.enterContext(patch.object(generation, "get_settings", return_value=self.settings))
        self.request = self.enterContext(patch.object(writer, "request_json"))
        self.question = dict(id="T1", appId=413150, query="How much water does a tank store?", language="en",
                             kind="wiki", key="wiki:413150:example", patterns=[r"80\s*liters"])
        self.card = dict(key=self.question["key"], excerpt="A tank stores 80 liters of water.", title="Tank")
        digest = hashlib.sha256(self.card["excerpt"].encode()).hexdigest()
        self.anchor = {"T1": digest}

    def test_separate_question_sets_and_articles(self):
        def data(name):
            return json.loads(FIXTURE.with_name(name).read_text(encoding="utf-8"))

        dev = data("knowledge-dev-v7.json")
        blind = data("knowledge-holdout-v7.json")
        old = data("knowledge-questions.json") + data("knowledge-wiki-questions.json")
        self.assertEqual((len(dev), len(blind), len(targets(dev)), len(targets(blind))), (20, 28, 16, 24))
        all_rows = dev + blind + old
        for field in ("query", "id"):
            self.assertEqual(len({q[field] for q in all_rows}), len(all_rows))
        self.assertTrue({q["key"] for q in blind if q["key"]}.isdisjoint(q["key"] for q in dev + old))

    def test_fixed_calls_model_with_no_answer_key_or_extraction_and_replays_same_input(self):
        self.request.return_value = {"text": "It holds 80 liters.", "source": 1}
        with (patch.object(generation, "targets", return_value=self.anchor),
              patch.object(generation, "_card", return_value=self.card) as lookup,
              patch.object(writer, "answer", side_effect=AssertionError("no fallback allowed"))):
            first = generation.evaluate([self.question], self.folder / "first", "fixed", None)
            second = generation.evaluate([self.question], self.folder / "second", "fixed", first)
            self.assertEqual(first, second)
            self.assertEqual(self.request.call_count, 2)
            lookup.assert_called_once()
            prompt = json.loads(self.request.call_args.args[1])
            self.assertEqual(prompt, {"question": self.question["query"], "article": self.card["title"],
                                      "sentences": {"1": self.card["excerpt"]}})
            self.assertEqual(self.request.call_args.kwargs["schema"]["properties"]["source"]["enum"], [1])
            self.assertEqual(second[0]["reply"]["quote"], self.card["excerpt"])
            with self.assertRaisesRegex(ValueError, "input changed"):
                generation.evaluate([self.question | {"query": "An edited query"}], self.folder / "third", "fixed", first)

    def test_refusal_does_not_consume_a_quote_and_errors_do_not_earn_points(self):
        q = self.question | {"key": "", "patterns": []}
        with patch.object(generation, "_card", return_value=self.card):
            self.request.return_value = {"source": 1, "text": ""}
            rows = generation.evaluate([q], self.folder / "empty", "fixed", None)
            self.assertEqual(generation.report([q], rows)["counts"]["refused"], 1)
            self.assertIsNone(rows[0]["reply"]["quote"])
            rows[0]["reply"].update(method="extractive", text="80 liters")
            with self.assertRaisesRegex(ValueError, "extractive"):
                generation.report([q], rows)
            self.request.side_effect = writer.AIProviderError("offline")
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                generation.evaluate([q], self.folder / "failed", "fixed", None)

    def test_supported_units_can_cross_languages_without_matching_unrelated_properties(self):
        for query, passage in (("储物箱有多少格？", "It provides 24 slots."),
                               ("隔多久能领一次？", "Available once every week."),
                               ("效率是几倍？", "Twice as fast.")):
            with self.subTest(query=query):
                rules = reference.attributes(query)
                self.assertTrue(reference.supports(rules, passage))
                self.assertFalse(reference.supports(rules, "This machine consumes 30 kW."))
