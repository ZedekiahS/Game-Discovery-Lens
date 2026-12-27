"""Keep the conditions and source of each answer when composing Wiki facts."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app.services.patch_notes import facts, reference, source_writer as writer
from tests.test_grounded_claims import card


class EvidenceReasoningTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama", model_dir="unused",
                                        deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="local")
        self.model = self.enterContext(patch.object(writer, "request_json"))
        self.yes = dict(check="Both answered.", question_answered=True, claims_supported=True)
        self.ranker = Mock()
        self.ranker.score.side_effect = lambda query, texts: list(reversed(range(len(texts))))
        self.enterContext(patch.object(writer.reranker, "local", return_value=self.ranker))

    def ask(self, query, cards, language="zh"):
        return writer.answer_cards(427520, query, language, cards, self.settings)[0]

    def test_wrong_upgrade_stage_rejected_before_verification(self):
        base = "The mill holds 3 bags, with two further upgrades increasing this to 9."
        rows = [card("Mill", base), card("Store", "The store opens at noon.")]
        query = "刚解锁磨坊时能装多少袋？商店几点开门？"
        late = dict(source=1, text="最多9袋。")
        time = dict(source=2, text="中午开门。")
        self.model.side_effect = [dict(claims=[late, time]), late]
        self.assertIsNone(self.ask(query, rows).text)
        self.assertNotIn("9", self.model.call_args.args[1])
        # The second step has only the unused sentence, now numbered 1.
        self.model.side_effect = [dict(claims=[]), dict(source=1, text="最多3袋。"), time | {"source": 1}, self.yes]
        reply = self.ask(query, rows)
        self.assertEqual(reply.citations[0]["quote"], base)
        self.assertEqual(facts.applicable("升级后呢？", base), base)

    def test_no_unsupported_exclusivity_and_no_swapping_energy_units(self):
        self.assertFalse(facts.faithful("只能用地图。", "The map shows the network."))
        self.assertTrue(facts.faithful("只能用地图。", "Only the map can show the network."))
        self.assertFalse(facts.faithful("容量是3GJ。", "It holds 3MJ or 9GJ with upgrades."))
        self.assertTrue(facts.faithful("容量是3MJ。", "It holds 3MJ or 9GJ with upgrades."))
        self.assertFalse(facts.faithful("It stores 5 megajoules.", "It stores 5 GJ."))
        self.assertTrue(facts.faithful("It stores 5 gigajoules.", "It stores 5 GJ."))
        self.assertTrue(reference.supports(reference.attributes("能维持多久？"), "It is permanent."))
        self.assertFalse(reference.supports(reference.attributes("How many days?"), "It is permanent."))

    def test_base_yield_does_not_establish_a_bonus(self):
        self.assertFalse(facts.topical("How many extra logs?", "Each tree drops 2 logs."))
        self.assertTrue(facts.topical("How many extra logs?", "The skill adds 2 logs."))

    def test_recipient_rate_cannot_be_borrowed_even_in_joint_answer(self):
        rows = [card("Tank", "The tank stores 2.4 GJ."),
                card("Large motor", "The large motor consumes 8 units per second."),
                card("Motor", "The motor consumes 4 units per second.", aliases=["小电机"])]
        first = dict(source=1, text="储能为2.4 GJ。")
        wrong = dict(source=2, text="每秒消耗8单位。")
        self.model.side_effect = [dict(claims=[first, wrong]), dict(source=1, text="2.4 GJ"),
                                  dict(source=1, text="每秒消耗4单位。"), self.yes]
        query = "罐子能存多少能量？把能量送给小电机，每秒消耗多少？"
        reply = self.ask(query, rows)
        self.assertEqual([c["title"] for c in reply.citations], ["Tank", "Motor"])
        self.assertNotIn("Large motor", self.model.call_args_list[-2].args[1])
        self.assertEqual(json.loads(self.model.call_args.args[1])["requests"], reference.questions(query))

    def test_term_must_be_copied_from_selected_sentence(self):
        rows = [card("Tools", "Use a hand drill."), card("Depot", "Pick up the power drill in town.")]
        for name, valid in (("hand drill", True), ("power drill", False)):
            self.model.side_effect = [dict(claims=[]), dict(source=1, text="使用手钻。", name=name),
                                      dict(source=1, text="到镇上领取。"), self.yes]
            reply = self.ask("用哪种工具？去哪领电钻？", rows)
            self.assertEqual(name in reply.citations[0]["claim"], valid)
            self.assertIn("name", self.model.call_args_list[-3].kwargs["schema"]["required"])

    def test_parallel_requests_keep_each_title_and_reject_partial_answer(self):
        rows = [card("Pump", "The pump needs 2 kW. Connect a pipe. Place it on land."),
                card("Drill", "The drill needs 5 kW. It works on ore.")]
        query = "How much power do the pump and drill each require?"
        self.model.side_effect = [dict(claims=[]), dict(source=1, text="2 kW"), dict(source=1, text="5 kW"),
                                  self.yes | {"question_answered": False}]
        self.assertIsNone(self.ask(query, rows, "en").text)
        _, first, second, verify = (json.loads(call.args[1]) for call in self.model.call_args_list)
        self.assertEqual(list(first["sources"]), ["Pump"])
        self.assertEqual(list(second["sources"]), ["Drill"])
        self.assertEqual([p["title"] for p in verify["evidence"]], ["Pump", "Drill"])

    def test_conditions_promote_matching_source_but_keep_best_semantic_result(self):
        turbine = card("Turbine", "The turbine needs 5 MW to begin running.", aliases=["风机"])
        choices = [(turbine, turbine.excerpt)] + [
            (card("Generator", ""), f"Its initial output is {i} MW.") for i in range(11, 16)]
        ranked = list(range(1, 7))
        writer._prioritize(ranked, choices, "风机启动需要多少功率？")
        self.assertIn(1, ranked[:3])

    def test_alias_used_only_for_search_does_not_block_the_right_article(self):
        rows = [card("供电 · Power", "物流系统需要供电。 Logistics needs power.", author=writer.NOTES,
                     aliases=["供电", "物流"]),
                card("Courier", "The courier delivers by drone."), card("Locker", "Items go into the locker.")]
        self.model.side_effect = [dict(claims=[]), dict(source=2, text="物流由无人机配送。"),
                                  dict(source=2, text="放进柜子里。"), self.yes]
        reply = self.ask("物流怎么配送？送到后放在哪里？", rows)
        self.assertEqual([c["title"] for c in reply.citations], ["Courier", "Locker"])
