"""Chinese compound answers must keep source attribution across languages and steps."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from app.services.patch_notes import facts, reference, source_store, source_writer as writer
from app.services.patch_notes.source_types import Source
from tests.test_grounded_claims import card


class StepAnswers(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama", model_dir="unused",
                                        deepseek_base_url="http://localhost:11434/v1", warhammer_model="local")
        self.query = "怎么启动磨坊？启动之后，它每天能处理多少袋面粉？"
        self.cards = [card("Mill", "Open the sluice to start the mill.", aliases=["磨坊"]),
                      card("Milling", "The mill processes 25 bags of flour per day.")]
        self.model = self.enterContext(patch.object(writer, "request_json"))
        self.first = dict(source=1, text="打开水闸。")
        self.second = dict(source=1, text="每天能处理25袋面粉。")
        self.yes = dict(check="Both facts.", question_answered=True, claims_supported=True)

    def ask(self):
        return writer.answer_cards(427520, self.query, "zh", self.cards, self.settings)

    def test_reselect_in_order_then_verify_all_the_original_quotes(self):
        self.model.side_effect = [dict(claims=[]), self.first, self.second, self.yes]
        reply, method = self.ask()
        self.assertEqual(method, "deepseek")
        self.assertEqual([c["quote"] for c in reply.citations], [c.excerpt for c in self.cards])
        _, first, second, verify = (json.loads(call.args[1]) for call in self.model.call_args_list)
        self.assertEqual(first["上文"], [])
        self.assertEqual(second["上文"], [self.first["text"]])
        self.assertNotIn(self.cards[0].excerpt, str(second["原文"]))
        self.assertEqual(second["当前子问"], reference.questions(self.query)[1])
        self.assertEqual(verify["question"], self.query)
        self.assertEqual([c["title"] for c in verify["evidence"]], ["Mill", "Milling"])
        self.assertEqual([c["claim"] for c in verify["evidence"]], [self.first["text"], self.second["text"]])

    def test_facts_must_come_from_the_current_steps_own_sentence(self):
        self.cards[0].excerpt = "Open the sluice for 75 minutes to start the mill."
        for invalid in (dict(source=2, text="每天25袋。"), dict(source=1, text="每天75袋。"),
                        dict(source=1, text="每天能处理面粉。"), dict(source=1, text="25 bags.")):
            with self.subTest(invalid=invalid):
                self.model.side_effect = [dict(claims=[]), self.first, invalid]
                self.assertEqual(self.ask(), (writer.Summary(), None))

    def test_followup_cannot_borrow_hours_from_an_unrelated_shop(self):
        self.query = "怎么启动磨坊？然后去购物，杂货铺几点打烊？"
        self.cards[1:] = [card("Blacksmith", "The shop closes at 4pm."),
                          card("General Store", "The store closes at 6pm.", aliases=["杂货铺"])]
        self.model.side_effect = [dict(claims=[]), self.first, dict(source=1, text="下午4点。"), self.yes]
        self.assertEqual(self.ask(), (writer.Summary(), None))
        self.model.side_effect = [dict(claims=[]), self.first, dict(source=2, text="下午6点。"), self.yes]
        reply, _ = self.ask()
        self.assertEqual(reply.citations[-1]["title"], "General Store")

    def test_unverified_conditional_answer_is_withheld(self):
        self.model.side_effect = [dict(claims=[]), self.first, self.second, self.yes | {"question_answered": False}]
        self.assertEqual(self.ask(), (writer.Summary(), None))

    def test_provider_failure_propagates_and_no_followup_after_deadline(self):
        self.model.side_effect = [dict(claims=[]), self.first, writer.AIProviderError("offline")]
        with self.assertLogs(writer.logger, "WARNING"), self.assertRaises(writer.AIProviderError):
            self.ask()
        self.model.reset_mock()
        self.model.side_effect = [dict(claims=[]), self.first]
        with patch.object(writer, "monotonic", side_effect=[0, 1, 1, 2, 70, 71]):
            self.assertEqual(self.ask(), (writer.Summary(), None))
        self.assertEqual(self.model.call_count, 2)

    def test_reranker_local_numbers_remain_bound_to_the_original_passage(self):
        self.cards = [card("Storage", f"Box {i} stores 50 bags.") for i in range(4)] + self.cards
        ranker = Mock()
        ranker.score.side_effect = lambda q, texts: np.array([
            10 if ("Open the sluice" if "怎么" in q else "25 bags") in t else 0 for t in texts])
        self.model.side_effect = [dict(claims=[]), self.first, self.second, self.yes]
        with patch.object(writer.reranker, "local", return_value=ranker):
            reply, _ = self.ask()
        self.assertEqual(ranker.score.call_count, 2)
        self.assertEqual([c["key"] for c in reply.citations], [c.key for c in self.cards[-2:]])

    def test_question_or_bad_source_is_not_evidence(self):
        self.cards = [card("Mill", "Where is the mill?"), card("Store", "Store 30 bags.", stale=True),
                      card("Granary", "Open the sluice to start the mill.", status="outdated")]
        self.model.side_effect = [dict(claims=[])]
        self.assertEqual(self.ask(), (writer.Summary(), None))
        self.assertEqual(self.model.call_count, 1)

    def test_heading_can_identify_subject_but_never_supply_the_answer_quantity(self):
        chapter = card("Machines", "Machines / Mill — Other equipment. Open the sluice.")
        mill = card("Mill", "The mill processes 25 bags of flour per day.", aliases=["磨坊"])
        self.cards = [chapter, mill]
        self.model.side_effect = [dict(claims=[]), dict(source=2, text="磨坊要打开水闸。"),
                                  dict(source=2, text="每天能处理25袋面粉。"), self.yes]
        reply, _ = self.ask()
        self.assertEqual(reply.citations[0]["quote"], "Open the sluice.")
        self.assertEqual(reply.citations[0]["title"], "Machines")
        self.assertFalse(facts.faithful("要用25袋面粉。", reply.citations[0]["quote"]))

    def test_amount_and_color_require_specific_evidence(self):
        self.assertFalse(facts.quantity_answered("会增加多少惩罚", "会增加一些惩罚"))
        self.assertTrue(facts.quantity_answered("会增加多少惩罚", "增加两百点。"))
        self.assertFalse(facts.color_supported("边界什么颜色？", "是蓝色。", "The border is visible."))
        self.assertTrue(facts.color_supported("边界什么颜色？", "是蓝色。", "Look for a blue line."))

    def test_distinct_chinese_subquestions_keep_prerequisites(self):
        self.assertEqual(reference.questions("拿到钥匙后，谁能开门，开门后能不能进去？"),
                         ["拿到钥匙后，谁能开门", "开门后能不能进去"])
        self.assertEqual(reference.questions("走哪条路才能到车站？"), [])


class StepRetrieval(unittest.TestCase):
    def test_subquestion_retrieval_recovers_alias_suppressed_by_whole_query(self):
        source = Source("wiki", "a", "Plant", "", "Wiki", "", [f"Plant number {n}." for n in range(12)],
                        aliases=["工厂"])
        secondary = Source("wiki", "b", "Generator", "", "Wiki", "", ["It needs electric power."],
                           aliases=["供电线路"])
        ranker, encoder = Mock(), Mock()
        ranker.score.side_effect = lambda q, texts: np.array([30 if "Plant" in t else -30 for t in texts])
        encoder.encode.side_effect = lambda inputs: np.array([[0, 1] if text.startswith("怎么供电") else [1, 0]
                                                             for text in inputs])
        index = source_store.CommunityIndex([source, secondary], "", np.array([[1, 0]] * 12 + [[0, 1]]),
                                            encoder, app_id=427520, ranker=ranker)
        part = index.search("wiki", "怎么供电给工厂", [], passages=True, mode="hybrid")
        self.assertTrue(all(src is source for src, _ in part[:3]))
        hits = index.search("wiki", "工厂需要什么？怎么供电给工厂？", [], passages=True)
        self.assertTrue(all(src is source for src, _ in hits[:6]))
        self.assertIn((secondary, secondary.passages[0]), hits[:8])
        self.assertEqual(len(hits), 13)
