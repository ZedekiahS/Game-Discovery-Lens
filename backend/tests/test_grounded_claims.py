"""Each model claim must have an eligible passage and its own evidence."""
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch

from app.services.patch_notes import facts, source_writer as writer


def card(title, text, **changes):
    data = dict(key=f"wiki:427520:{title}", title=title, excerpt=text, aliases=[], author="Wiki",
                stale=False, status="reference", url=f"https://wiki.factorio.com/{title}?oldid=4")
    return SimpleNamespace(**(data | changes))


class GroundedClaimTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(warhammer_rag=True, deepseek_api_key="ollama",
                                        deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="local")
        self.model = self.enterContext(patch.object(writer, "request_json"))
        self.rows = [card("Station", "A station needs 20 kW."),
                     card("Station", "A station costs 50 gold."),
                     card("Station", "Stale data.", stale=True),
                     card("Station", "Old data.", status="outdated")]
        self.model.return_value = {"claims": [{"source": 1, "text": "A station needs 20 kW."},
                                              {"source": 2, "text": "It costs 50 gold."}]}

    def ask(self, query="How much power does a station draw, and what is its price?"):
        return writer.answer_cards(427520, query, "en", self.rows, self.settings)

    def test_two_sections_of_one_article_are_individually_traceable(self):
        self.model.side_effect = [self.model.return_value, dict(check="Both facts.", question_answered=True,
                                                                 claims_supported=True)]
        result, method = self.ask()
        self.assertEqual(method, "deepseek")
        self.assertEqual([c["quote"] for c in result.citations], [c.excerpt for c in self.rows[:2]])
        self.assertEqual(result.key, result.citations[0]["key"])
        self.assertEqual(result.quote, result.citations[0]["quote"])
        generate, verify = self.model.call_args_list
        prompt = json.loads(generate.args[1])
        self.assertEqual(len(prompt["articles"]["Station"]), 2)
        self.assertNotIn("Stale data", str(prompt))
        self.assertNotIn("Old data", str(prompt))
        self.assertEqual(generate.kwargs["model"], "local")
        self.assertEqual(verify.kwargs["model"], "local")
        evidence = json.loads(verify.args[1])["evidence"]
        self.assertEqual(evidence, [{k: c[k] for k in ("title", "quote", "claim")} for c in result.citations])

    def test_incomplete_unrelated_or_unverified_answers_are_withheld(self):
        for verdict in ({"question_answered": False, "claims_supported": True},
                        {"question_answered": True, "claims_supported": False}):
            with self.subTest(verdict=verdict):
                self.model.side_effect = [self.model.return_value, dict(check="Missing evidence.", **verdict)]
                self.assertEqual(self.ask(), (writer.Summary(), None))
        for failure in (writer.AIProviderError("offline"), {"question_answered": "true"}):
            with self.assertLogs(writer.logger, "WARNING"), self.assertRaisesRegex(writer.AIProviderError, "verification"):
                self.model.side_effect = [self.model.return_value, failure]
                self.ask()

    def test_provider_outage_is_a_retryable_http_error_and_never_an_abstention(self):
        from app.api import warhammer_sources as api
        request = api.SummarySearch(appId=427520, query="How much power does a station draw?", kind="wiki", language="en")
        for rows in [self.rows[:1], self.rows]:
            with self.subTest(count=len(rows)), patch.object(api, "_search", return_value=api.Results(len(rows), rows)), \
                    patch.object(api, "get_settings", return_value=self.settings), self.assertLogs(writer.logger), \
                    self.assertRaises(api.HTTPException) as error:
                self.model.side_effect = writer.AIProviderError("offline")
                api.summary(request, None)
            self.assertEqual(error.exception.status_code, 503)

    def test_a_verdict_must_cover_the_question_even_for_a_true_quote(self):
        reply = writer.Summary("A station needs 20 kW.", self.rows[0].key, self.rows[0].excerpt)
        self.model.return_value = dict(check="No time specified.", question_answered=False, claims_supported=True)
        self.assertFalse(writer.verified("What is its night-time consumption?", self.rows, reply, self.settings))
        self.assertNotIn("50 gold", self.model.call_args.args[1])

    def test_reject_wrong_source_amount_unit_and_link(self):
        for bad in ({"source": 0}, {"source": 3}, {"text": "A station needs 50 kW."},
                    {"text": "A station needs 20 MW."}, {"text": "See https://other.net"}):
            with self.subTest(bad=bad):
                self.model.return_value = {"claims": [{"source": 1, "text": "It draws 20 kW."} | bad]}
                self.assertEqual(self.ask(), (writer.Summary(), None))

    def test_cannot_borrow_the_other_items_title(self):
        self.rows[1] = card("Factory", "A factory needs 80 kW.")
        self.model.return_value = {"claims": [{"source": 1, "text": "The factory needs 20 kW."}]}
        self.assertEqual(self.ask("Compare the Station and Factory power."), (writer.Summary(), None))

    def test_missing_attributes_do_not_trigger_a_guess(self):
        for query in ("What is the weekly rental fee of a station?",
                      "Is a station subscription refundable?", "What will a station cost next year?"):
            self.assertEqual(self.ask(query), (writer.Summary(), None))
        self.rows[0].stale = True
        self.assertEqual(self.ask(), (writer.Summary(), None))
        self.model.assert_not_called()

    def test_translated_item_cannot_take_the_other_items_multiplier(self):
        self.rows = [card("Carrier", "This variant works at double speed.", aliases=["快速型"]),
                     card("Express carrier", "This variant works at triple speed.", aliases=["极速型"])]
        self.model.return_value = {"claims": [{"source": 1, "text": "极速型的速度为2倍。"},
                                                {"source": 2, "text": "快速型的速度为3倍。"}]}
        self.assertEqual(writer.answer_cards(427520, "快速型与极速型分别为几倍？", "zh", self.rows,
                                             self.settings), (writer.Summary(), None))

    def test_checks_negation_cause_and_conditions(self):
        self.assertFalse(facts.faithful("You can enter.", "You cannot enter."))
        self.assertFalse(facts.faithful("Hidden to obscure the wires.", "Hidden because it obscures the wires."))
        self.assertFalse(facts.topical("Can I skip it without building the house?", "Available after building a house."))
        self.assertTrue(facts.faithful("It produces 20 kW.", "Output is 20 kW."))

    def test_nonlocal_endpoint_does_not_receive_context(self):
        self.settings.deepseek_base_url = "https://api.deepseek.com/v1"
        self.assertEqual(self.ask(), (writer.Summary(), None))
        self.model.assert_not_called()
