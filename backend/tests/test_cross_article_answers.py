"""Cross-article retrieval, selection and joint verification."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from app.services.patch_notes import facts, reference, source_store, source_writer as writer
from app.services.patch_notes.source_types import Source
from tests.test_grounded_claims import card


class CrossArticleTests(unittest.TestCase):
    def test_direction_and_schedule_are_part_of_the_fact(self):
        self.assertFalse(facts.faithful("It discharges last.", "It is charged last."))
        self.assertFalse(facts.faithful("列车在上午9点离开。", "The train arrives at 9."))
        self.assertTrue(facts.faithful("电池在最后放电。", "The battery discharges last."))
        self.assertTrue(facts.faithful("The train leaves at 5.", "It arrives at 2 and departs at 5."))

    def test_normal_hours_exclude_special_events_but_allow_explicit_exceptions(self):
        question = "平时几点打烊？"
        special = "On her birthday the shop closes at 2pm."
        self.assertFalse(facts.action_matches(question, special))
        self.assertTrue(facts.action_matches("店主生日那天会几点打烊？", special))
        self.assertTrue(facts.action_matches(question, "Open until 5pm except on holidays."))
        self.assertTrue(facts.action_matches("How often does it discharge?", "It is discharged weekly."))
        self.assertFalse(facts.action_matches("How often does it discharge?", "It is charged weekly."))

    def test_split_questions_after_shared_conditions(self):
        self.assertEqual(reference.questions("雨天不出门，做围栏要几块木头，做木箱要几块石头？"),
                         ["雨天不出门，做围栏要几块木头", "做木箱要几块石头"])
        self.assertEqual(reference.questions("Where is the depot, and at what time does the port open?"),
                         ["Where is the depot", "at what time does the port open"])
        self.assertTrue(reference.parallel("What ingredients do I need for each?"))
        self.assertTrue(reference.parallel("How much can a cart and a truck each carry?"))
        self.assertFalse(reference.parallel("How many coins are in each chest?"))

    def test_implicit_subject_gets_its_own_retrieval_without_an_unrelated_title(self):
        long = Source("wiki", "a", "Depot", "", "Wiki", "", [f"Depot with platform {i}." for i in range(10)])
        short = Source("wiki", "b", "Trains", "", "Wiki", "", ["A signal turns green."])
        ranker = Mock()
        ranker.score.side_effect = lambda q, texts: np.array([20.0 if "Depot" in t else -20.0 for t in texts])
        index = source_store.CommunityIndex([long, short], "", np.array([]), None, app_id=427520, ranker=ranker)
        query = "Where is the Depot platform? What turns green?"
        results = index.search("wiki", query, [], passages=True)
        self.assertIn((short, short.passages[0]), results[:8])
        self.assertEqual(len(set(p for _, p in results)), 11)
        ranker.score.assert_called_once()

    def test_keep_implicit_secondary_subject_even_when_last_on_the_page(self):
        depot = [card("Depot", f"Depot platform {i}") for i in range(6)]
        port = [card("Port", "Ships depart here."), card("Port", "The ferry leaves at noon.")]
        selected = writer._context([*depot, card("Lost", "Old", stale=True), *port],
                                   "Where is the Depot? When does the ferry leave?", True)
        self.assertEqual(selected, depot + port)
        self.assertEqual(writer._context(depot + port, "Where is the Depot?", False), depot[:5])

    def test_equal_answers_still_have_separate_subjects_and_evidence(self):
        rows = [card("Amber", "Amber is yellow."), card("Citrine", "Citrine is yellow.")]
        settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama",
                                   deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="local")
        claims = dict(claims=[dict(source=i, text="Yellow") for i in (1, 2)])
        with patch.object(writer, "request_json") as model:
            model.side_effect = [claims, dict(check="Both colors match.", question_answered=True,
                                              claims_supported=True)]
            result, _ = writer.answer_cards(427520, "What color are Amber and Citrine respectively?",
                                            "en", rows, settings)
            self.assertEqual(result.text, "Amber — Yellow\nCitrine — Yellow")
            self.assertEqual([c["quote"] for c in result.citations], [c.excerpt for c in rows])

    def test_retry_can_leave_the_first_article_without_losing_its_evidence(self):
        rows = [card("Depot", "The depot is near the coast."), card("Depot", "It sells tickets."),
                card("Harbor", "The ferry leaves at noon.")]
        settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama",
                                   deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="local")
        claims = dict(claims=[dict(source=1, text="The depot is near the coast."),
                              dict(source=3, text="The ferry leaves at noon.")])
        with patch.object(writer, "request_json") as model:
            model.side_effect = [dict(claims=[]), claims, dict(check="Both facts.", question_answered=True,
                                                               claims_supported=True)]
            result, _ = writer.answer_cards(427520, "Where is the Depot? When does the ferry leave?",
                                            "en", rows, settings)
            first, retry, audit = model.call_args_list
            self.assertEqual(len(json.loads(first.args[1])["articles"]["Depot"]), 2)
            self.assertNotIn("Harbor", first.args[1])
            self.assertIn("Harbor", retry.args[1])
            self.assertEqual(len(json.loads(audit.args[1])["evidence"]), 2)
            self.assertEqual([c["key"] for c in result.citations], [rows[0].key, rows[2].key])

    def test_shared_property_uses_two_sources_and_a_joint_verdict(self):
        rows = [card("Ruby", "A ruby costs 20 gold."), card("Ruby", "Unrelated fact."),
                card("Opal", "An opal costs 50 gold.")]
        settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama",
                                   deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="local")
        query = "What do a ruby and an opal each cost?"
        claims = dict(claims=[dict(source=1, text="A ruby costs 20 gold."),
                              dict(source=2, text="An opal costs 50 gold.")])
        with patch.object(writer, "request_json") as model:
            model.side_effect = [claims, dict(check="Each amount matches.", question_answered=True,
                                              claims_supported=True)]
            result, method = writer.answer_cards(427520, query, "en", rows, settings)
            self.assertEqual(method, "deepseek")
            self.assertEqual([c["title"] for c in result.citations], ["Ruby", "Opal"])
            generate, verify = model.call_args_list
            self.assertNotIn("Unrelated", generate.args[1])
            evidence = json.loads(verify.args[1])["evidence"]
            self.assertEqual([e["quote"] for e in evidence], [rows[0].excerpt, rows[2].excerpt])
