"""Regression tests for compound questions, selective recovery and citation checks."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from app.services.patch_notes import facts, reference, source_store, source_writer as writer
from app.services.patch_notes.source_types import Source
from tests.test_grounded_claims import card


class CompoundRetrievalTests(unittest.TestCase):
    def test_preserve_conditions_and_split_only_separate_questions(self):
        for query, expected in (
            ("养一只动物要多少钱？如果每天喂，过多少晚才成年？", ["养一只动物要多少钱", "如果每天喂，过多少晚才成年"]),
            ("增加多少格，价格是多少？", ["增加多少格", "价格是多少"]),
            ("Where are the inputs, and how many outputs does it have?", ["Where are the inputs", "how many outputs does it have"]),
            ("How long? And what does it cost?", ["How long", "what does it cost"]),
            ("How many rows and columns?", []),
            ("在夏天，应该去哪里钓鱼？", []),
            ("比较铁矿和煤矿的产量。", []),
        ):
            with self.subTest(query=query):
                self.assertEqual(reference.questions(query), expected)

    def test_subquestion_can_recover_an_article_outside_the_first_page(self):
        long = Source("wiki", "wiki:413150:apple", "Apple", "", "Wiki", "",
                      [f"Apple price and harvest, part {i}." for i in range(12)])
        short = Source("wiki", "wiki:413150:pear", "Pear", "", "Wiki", "", ["Pear harvest in autumn."])
        guide = Source("guide", "body:413150:pear", "Pear", "", "Guide", "", ["Pear harvest rumor."])
        ranker = Mock()
        ranker.score.side_effect = lambda q, texts: np.array([20.0 if "Apple" in t else -20.0 for t in texts])
        index = source_store.CommunityIndex([long, short, guide], "", np.array([]), None,
                                            app_id=413150, ranker=ranker)
        query = "What is the Apple price, and when can I harvest a Pear?"
        results = index.search("wiki", query, [], passages=True)
        self.assertTrue(all(s is long for s, _ in results[:6]))
        self.assertIn((short, short.passages[0]), results[:8])
        self.assertEqual(len(results), 13)
        self.assertNotIn(guide, [s for s, _ in results])
        ranker.score.assert_called_once()

    def test_distinguish_units_even_if_the_topic_matches(self):
        self.assertFalse(facts.topical("要几分钟？", "The effect lasts 12 seconds."))
        self.assertFalse(facts.topical("How many hours does it take?", "20 分钟。"))
        self.assertTrue(facts.topical("需要几小时？", "Requires three hours."))

    def test_purchase_and_resale_are_distinct_properties(self):
        purchase, resale = "You can buy a cow for 100g.", "A cow can be sold for 60g."
        self.assertFalse(facts.transaction_matches("买一头牛要多少钱？", resale))
        self.assertFalse(facts.transaction_matches("How much can I sell a cow for?", purchase))
        self.assertTrue(facts.transaction_matches("买入和卖出价格分别是多少？", resale))
        self.assertTrue(facts.transaction_matches("What does each cow cost?", purchase))

    def test_multiplier_requires_a_ratio_not_just_the_same_digit(self):
        self.assertFalse(facts.faithful("产量翻倍。", "The machine has two input slots."))
        self.assertFalse(facts.faithful("能获得双倍产量。", "Enhanced output is more valuable."))
        self.assertFalse(facts.faithful("Produces triple yield.", "A plot of 3×3 tiles."))
        self.assertTrue(facts.faithful("产量变为两倍。", "It produces twice as much."))
        self.assertTrue(facts.faithful("产量变为3倍。", "Produces triple yield."))
        self.assertTrue(facts.faithful("Output doubles.", "产量翻倍。"))


class CompoundAnswerTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama",
                                        deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="local")
        self.cards = [card("Depot", "A depot is built on the coast."),
                      card("Depot", "The depot warehouse stores 40 crates."),
                      card("Depot", "Historic depots are red.", stale=True)]
        self.query = "Where is the depot built, and how many crates does it store?"
        self.model = self.enterContext(patch.object(writer, "request_json"))
        self.one = dict(source=1, text="It is built on the coast.")
        self.two = dict(source=2, text="It stores 40 crates.")
        self.first = dict(claims=[self.one])
        self.complete = dict(claims=[self.one, self.two])
        self.no = dict(check="Missing capacity.", question_answered=False, claims_supported=True)
        self.yes = dict(check="Both facets covered.", question_answered=True, claims_supported=True)

    def ask(self):
        return writer.answer_cards(427520, self.query, "en", self.cards, self.settings)

    def test_missing_fact_can_be_recovered_only_after_fresh_verification(self):
        self.model.side_effect = [self.first, self.no, self.complete, self.yes]
        summary, method = self.ask()
        self.assertEqual(method, "deepseek")
        self.assertEqual([s["quote"] for s in summary.citations], [c.excerpt for c in self.cards[:2]])
        self.assertEqual([s["claim"] for s in summary.citations], [self.one["text"], self.two["text"]])
        prompt = json.loads(self.model.call_args_list[2].args[1])
        self.assertEqual(prompt["parts"], reference.questions(self.query))
        self.assertNotIn("red", str(prompt))
        self.assertEqual(len(json.loads(self.model.call_args.args[1])["evidence"]), 2)

    def test_second_attempt_may_not_override_a_failed_audit_or_borrow_a_quantity(self):
        for reply, audit in ((self.complete, self.no), (self.complete, self.yes | {"claims_supported": False}),
                             (dict(claims=[self.one, self.two | {"source": 1}]), self.yes),
                             (self.first, self.yes)):
            with self.subTest(reply=reply, audit=audit):
                self.model.side_effect = [self.first, self.no, reply, audit]
                self.assertEqual(self.ask(), (writer.Summary(), None))

    def test_dont_issue_more_calls_after_the_time_budget(self):
        self.model.side_effect = [self.first, self.no]
        with patch.object(writer, "monotonic", side_effect=[0, 110]):
            self.assertEqual(self.ask(), (writer.Summary(), None))
        self.assertEqual(self.model.call_count, 2)

    def test_detail_selection_keeps_each_part_and_falls_back_for_translation(self):
        choices = [(self.cards[0], text) for text in ("A depot is red.", "The wall is blue.", "It stores crates.")]
        self.assertEqual(writer._focus_sentences(choices, ["What color is the wall?", "How many crates?"]), choices[1:])
        self.assertEqual(writer._focus_sentences(choices, ["仓库在哪？", "How many crates?"]), choices)

    def test_unrelated_wiki_entries_do_not_displace_the_leading_note(self):
        note = card("Depot layout", "仓库布局。 Depot layout.", author=writer.NOTES)
        cards = [note, card("Fuel", "It burns."), card("Cargo", "Freight.")]
        self.assertIs(writer._context(cards, "两种布局分别有几行？", True)[0], note)

    def test_reversed_short_values_are_labeled_using_their_own_articles(self):
        self.cards = [card("Red dye", "Red dye uses berries."), card("Blue dye", "Blue dye uses flowers.")]
        self.query = "What do I need for red dye, and what do I need for blue dye?"
        self.model.side_effect = [dict(claims=[dict(source=2, text="Flowers"), dict(source=1, text="Berries")]), self.yes]
        summary, method = self.ask()
        self.assertEqual(method, "deepseek")
        self.assertEqual(summary.text, "Blue dye — Flowers\nRed dye — Berries")
        self.assertEqual(summary.citations[0]["quote"], self.cards[1].excerpt)
        self.assertEqual(summary.citations[1]["claim"], "Berries")

    def test_incompatible_sale_sentences_do_not_reach_the_model_or_single_excerpt(self):
        self.query = "How much to buy an oak, and how much to buy a pine?"
        self.cards = [card("Oak", "Buy an oak for 80g. An oak sells for 60g."),
                      card("Pine", "A pine can be purchased for 50g. A pine can be sold for 25g.")]
        self.model.side_effect = [dict(claims=[dict(source=1, text="Oak costs 80g."),
                                               dict(source=2, text="Pine costs 50g.")]), self.yes]
        summary, method = self.ask()
        self.assertEqual(method, "deepseek")
        self.assertEqual([c["quote"] for c in summary.citations], ["Buy an oak for 80g.", "A pine can be purchased for 50g."])
        self.assertNotIn("60g", self.model.call_args_list[0].args[1])
        self.settings.warhammer_rag = False
        quote = "An oak sells for 60g."
        self.assertFalse(writer.verified(self.query, self.cards, writer.Summary(quote, self.cards[0].key, quote), self.settings))
