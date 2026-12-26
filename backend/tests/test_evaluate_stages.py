"""Trace the production answer path without loading a database or local models."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.scripts import evaluate_rag as rag, evaluate_stages as stages
from app.services.patch_notes import source_writer as writer
from app.services.patch_notes.source_types import Source


class StageTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "log.jsonl"
        settings = SimpleNamespace(model_dir="unused", warhammer_rag=True, deepseek_api_key="ollama",
                                   deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="test")
        self.enterContext(patch.object(rag, "get_settings", return_value=settings))
        self.enterContext(patch("app.api.warhammer_sources._archive", return_value=None))
        self.enterContext(patch("app.db.database.SessionLocal"))
        self.model = self.enterContext(patch.object(writer, "request_json"))
        index = self.enterContext(patch.object(rag.source_store, "current")).return_value
        a, b = "Red dye uses berries.", "Blue dye uses flowers."
        index.search.return_value = [(Source("wiki", name, name, "", "Wiki", "", [text]), text)
                                     for name, text in (("Red dye", a), ("Blue dye", b))]
        self.question = dict(id="X", appId=427520, language="en", kind="wiki",
                             query="What do I need for red dye, and what do I need for blue dye?",
                             key="Red dye", sha256=rag.identity("", a)[1], patterns=["berries"],
                             second=dict(key="Blue dye", sha256=rag.identity("", b)[1], patterns=["flowers"]))
        self.negative = dict(id="N", appId=427520, language="en", kind="wiki", key="", query="Next year?")
        self.complete = dict(claims=[dict(source=1, text=a), dict(source=2, text=b)])
        self.yes = dict(check="Both claims supported", question_answered=True, claims_supported=True)

    def test_retry_and_early_refusal_are_separate_questions(self):
        self.model.side_effect = [dict(claims=[]), self.complete, self.yes]
        cases = [self.question, self.negative]
        stages.run(cases, "digest", self.path)
        rows = stages.read_log(self.path)
        trace = rows[0]["reply"]["stages"]
        self.assertNotIn("stages", rows[0]["cards"][0])
        self.assertEqual([a["accepted"] for a in trace["attempts"]], [None, True])
        self.assertEqual(rows[1]["reply"]["stages"], dict(context=[], attempts=[]))
        original = rag.score(cases, rows, "digest")
        report = stages.score(cases, rows, "digest")
        self.assertEqual(report["answers"], original["answers"])
        cross = report["stages"]["cross"]
        for field in ("n", "top8", "context", "generated", "groundedCandidate", "verified", "grounded"):
            self.assertEqual(cross[field], 1, field)
        self.assertEqual(report["stages"]["negative"]["refused"], 1)
        self.assertEqual(report["stages"]["negative"]["generated"], 0)
        with self.assertRaises(FileExistsError):
            stages.run(cases, "digest", self.path)

    def test_language_breakdown_preserves_cross_and_negative_stage_totals(self):
        self.model.side_effect = [self.complete, self.yes]
        stages.run([self.question, self.negative], "digest", self.path)
        answered, refused = stages.read_log(self.path)
        # Replay opposite outcomes under the second language to test grouping
        # by fixture metadata independently of the wording or model.
        cases = [self.question, self.negative, self.question | dict(id="Y", language="zh"),
                 self.negative | dict(id="Z", language="zh")]
        rows = [answered, refused, refused | dict(id="Y"), answered | dict(id="Z")]
        report = stages.score(cases, rows, "digest")
        split = report["stagesByLanguage"]
        self.assertEqual(set(split), {"en", "zh"})
        self.assertEqual(split["en"]["cross"]["grounded"], 1)
        self.assertEqual(split["zh"]["cross"]["grounded"], 0)
        self.assertEqual(split["en"]["negative"]["refused"], 1)
        self.assertEqual(split["zh"]["negative"]["refused"], 0)
        for group in ("cross", "negative"):
            self.assertEqual(split["en"][group] + split["zh"][group], report["stages"][group])
        self.assertEqual(report["answers"], rag.score(cases, rows, "digest")["answers"])

    def test_false_rejection_is_distinct_from_generation_and_retrieval_failures(self):
        self.model.side_effect = [self.complete, self.yes | {"claims_supported": False}]
        cases = [self.question]
        stages.run(cases, "digest", self.path)
        rows = stages.read_log(self.path)

        def losses():
            counts = stages.score(cases, rows, "digest")["stages"]["cross"]
            return [k for k, value in counts.items() if k.startswith("lost") and value]

        self.assertEqual(losses(), ["lostVerification"])
        trace = rows[0]["reply"]["stages"]
        trace["attempts"][0]["candidate"]["citations"][1]["quote"] = "Unsupported."
        self.assertEqual(losses(), ["lostGeneration"])
        trace["context"].pop()
        self.assertEqual(losses(), ["lostContext"])
        rows[0]["cards"].pop()
        rows[0]["ranking"]["reranked"].pop()
        self.assertEqual(losses(), ["lostRetrieval"])

    def test_partial_untraced_or_inconsistent_rows_are_not_scored(self):
        self.model.side_effect = [self.complete, self.yes]
        cases = [self.question]
        stages.run(cases, "digest", self.path)
        rows = stages.read_log(self.path)
        with self.assertRaises(ValueError):
            stages.score(cases, [], "digest")
        rows[0]["reply"]["stages"]["attempts"][0]["accepted"] = False
        with self.assertRaisesRegex(ValueError, "verification"):
            stages.score(cases, rows, "digest")
        rows[0]["reply"].pop("stages")
        with self.assertRaisesRegex(ValueError, "trace"):
            stages.score(cases, rows, "digest")

    def test_failure_never_counts_as_refusal_and_observers_are_removed(self):
        original = writer._generate_claims
        self.model.side_effect = writer.AIProviderError("offline")
        with self.assertRaisesRegex(RuntimeError, "unavailable"):
            stages.run([self.question], "digest", self.path)
        self.assertIs(writer._generate_claims, original)
        self.assertEqual(stages.read_log(self.path), [])
