"""A real number in a sentence still needs to belong to the requested subject."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.services.patch_notes import facts, source_writer as writer
from tests.test_grounded_claims import card


class SubjectGroundingTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama", model_dir="unused",
                                        deepseek_base_url="http://localhost:11434/v1", warhammer_model="local")
        self.model = self.enterContext(patch.object(writer, "request_json"))
        self.yes = dict(check="Accepted", question_answered=True, claims_supported=True)

    def steps(self, query, rows, answers):
        self.model.side_effect = [dict(claims=[]), *[dict(source=i, text=t) for i, t in answers], self.yes]
        return writer.answer_cards(427520, query, "zh", rows, self.settings)[0]

    def test_first_step_cannot_substitute_the_second_subject(self):
        rows = [card("Fluid recipes", "2级组装机能处理有流体输出的配方。", aliases=["组装机"]),
                card("Fluid recipes", "接收流体原料至少需要2级组装机。", aliases=["组装机"]),
                card("Main bus", "从总线引入硫酸。", aliases=["总线"])]
        query = "按攻略搭生产线，应该从总线引入哪种酸？接收流体原料最低得用几级组装机？"
        wrong = self.steps(query, rows, [(1, "2级组装机"), (1, "至少2级组装机")])
        self.assertIsNone(wrong.text)
        correct = self.steps(query, rows, [(3, "硫酸"), (2, "至少2级组装机")])
        self.assertIn("硫酸", correct.text)

    def test_numbered_variants_in_the_same_sentence_have_different_uses(self):
        quote = ("Uranium-235 is used to produce uranium fuel cells, but processing can lead to "
                 "slow production of uranium-235 and a surplus of uranium-238.")
        self.assertFalse(facts.faithful("铀-238用于生产燃料组件。", quote))
        self.assertTrue(facts.faithful("铀-235用于生产燃料组件。", quote))
        self.assertTrue(facts.faithful("铀-238会有剩余。", quote))
        self.assertTrue(facts.faithful("Model-42 is used to make tiles.",
                                      "Model-41 is used for bricks, but Model-42 is used to make tiles."))

    def test_incompatible_use_is_filtered_before_the_model_selects_a_sentence(self):
        rows = [card("Parts", "Alloy-12 is used for wheels, unlike Alloy-13."),
                card("Frames", "Alloy-13 is an ingredient of frames."),
                card("Assembly", "Assemble them in the factory.")]
        reply = self.steps("合金-13用于做什么？在哪里组装？", rows, [(1, "合金-13用于制造框架。"), (2, "在工厂组装。")])
        self.assertEqual([c["title"] for c in reply.citations], ["Frames", "Assembly"])
        self.assertNotIn("wheels", self.model.call_args_list[1].args[1])

    def test_one_article_cannot_occupy_the_entire_shortlist(self):
        rows = [card("Factory", " ".join(f"Production costs {i} gold." for i in range(6))),
                card("Ore", "Smelt the ore into plates.")]
        ranker = Mock()
        ranker.score.side_effect = lambda q, texts: list(range(len(texts), 0, -1))
        with patch.object(writer.reranker, "local", return_value=ranker):
            reply = self.steps("要怎样加工原料？第一批花费多少？", rows, [(4, "熔成板材。"), (1, "花费0金币。")])
        self.assertEqual([c["title"] for c in reply.citations], ["Ore", "Factory"])
        self.assertEqual(reply.citations[0]["quote"], rows[1].excerpt)

    def test_a_bare_duration_from_an_unrelated_note_is_not_an_answer(self):
        query = "我刚买了一头小牛，每天都喂的话要过多少晚才成年？压酪机用大壶牛奶能做出什么品质的奶酪？"
        rows = [card("杨桃 · Starfruit", "杨桃需要13天，每天要浇水。 Water daily for 13 days.",
                     aliases=["杨桃"], author=writer.NOTES),
                card("Cheese Press", "Large Milk produces gold quality cheese.", aliases=["压酪机"])]
        wrong = self.steps(query, rows, [(1, "13 天"), (1, "金色奶酪")])
        self.assertIsNone(wrong.text)
        rows.append(card("Cow", "When fed daily, calves mature after 5 nights.", aliases=["小牛"]))
        correct = self.steps(query, rows, [(3, "5晚"), (2, "金色奶酪")])
        self.assertIn("5晚", correct.text)

    def test_introductory_condition_does_not_override_the_subject(self):
        query = "我想去河边钓鱼。做图腾的配方要几级？之后下雨，钓到鱼的概率是多少？"
        rows = [card("River", "At the river, the chance is 32%.", aliases=["河边"]),
                card("Rain Totem", "The recipe unlocks at level 9.")]
        correct = self.steps(query, rows, [(2, "9级"), (1, "32%的概率")])
        self.assertIn("9级", correct.text)

    def test_early_closing_does_not_supply_the_requested_clock_time(self):
        self.model.return_value = self.yes
        rows = [card("Shop", "The shop closes early on Fridays.")]
        reply = writer.Summary("It closes early.", rows[0].key, rows[0].excerpt)
        self.assertFalse(writer.verified("What time does the shop close on Friday?", rows, reply, self.settings))
        self.assertTrue(writer.verified("Does it close early?", rows, reply, self.settings))
