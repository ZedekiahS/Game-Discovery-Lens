"""Recommendation text is optional and must point back to the retrieved evidence."""
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.schemas import ReviewResultOut
from app.services.deepseek import AIProviderError
from app.services.reviews import writer


def game(app_id: int, *quotes: str) -> ReviewResultOut:
    return ReviewResultOut(
        appId=app_id, name=f"Title {app_id}", nameZh=None, reviews=100, mentions=len(quotes),
        quotes=[{"text": quote, "positive": i == 0} for i, quote in enumerate(quotes)],
    )


FISH = game(1, "I enjoy fishing in the river.", "I find the fishing tedious.")
SEA = game(2, "You should add more underwater caves.", "Keep an eye on your oxygen.")


class ReviewWriterTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(
            review_reasons_provider="ollama", deepseek_api_key="ollama", deepseek_model="deepseek-r1:latest",
            deepseek_base_url="http://localhost:11434/v1", ai_timeout_seconds=15,
        )

    def test_only_one_games_evidence_per_request_and_verbatim_sources(self):
        def response(reason, sources):
            content = json.dumps({"reason": reason, "sources": sources})
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

        with patch("app.services.deepseek.urllib.request.urlopen", side_effect=[
            response("玩家对钓鱼的感受不一。", [1, 2]), response("潜水时要留意氧气。", [1]),
        ]) as provider:
            reasons = writer.write([FISH, SEA], "zh", self.settings)
        self.assertEqual([r.app_id for r in reasons], [1, 2])
        self.assertEqual(reasons[0].sources, [q.text for q in FISH.quotes])
        self.assertEqual(reasons[1].sources, [SEA.quotes[1].text])
        first, second = [json.loads(call.args[0].data) for call in provider.call_args_list]
        self.assertEqual(first["response_format"]["type"], "json_schema")
        self.assertNotIn("oxygen", str(first))
        self.assertNotIn("fishing", str(second))
        self.assertNotIn("underwater caves", str(second))
        self.assertIn("negative review", str(second))
        self.assertLessEqual(provider.call_args_list[1].kwargs["timeout"], provider.call_args_list[0].kwargs["timeout"])

    def test_a_question_is_not_a_claim_and_stays_in_the_display_quotes(self):
        result = game(3, "Can you explore underwater?", "Exploration takes considerable resources.")
        with patch.object(writer, "request_json", return_value={"reason": "探索很费资源。", "sources": [1]}) as provider:
            reason, = writer.write([result], "zh", self.settings)
        self.assertNotIn("underwater", provider.call_args.args[1])
        self.assertEqual(len(result.quotes), 2)
        self.assertEqual(reason.sources, [result.quotes[1].text])

    def test_hosted_deepseek_uses_json_mode_and_never_trusts_generated_source_text(self):
        self.settings.review_reasons_provider = "deepseek"
        answer = {"reason": "Try river fishing.", "sources": [1, 1], "appId": 999, "quote": "invented"}
        with patch.object(writer, "request_json", return_value=answer) as provider:
            result, = writer.write([FISH], "en", self.settings)
        self.assertIsNone(provider.call_args.kwargs["schema"])
        self.assertIn("English", provider.call_args.args[0])
        self.assertEqual((result.app_id, result.sources), (1, [FISH.quotes[0].text]))

    def test_bad_evidence_and_unsupported_numbers_are_not_shown(self):
        bad = [
            {}, {"sources": []}, {"sources": [0]}, {"sources": [1, 3]}, {"sources": [True]},
            {"sources": ["1"]}, {"sources": [1], "reason": "   "},
            {"sources": [1], "reason": "Supports 16 players."},
            {"sources": [1], "reason": "Unverified [99]"},
            {"sources": [1], "reason": "<script>not text</script>"},
        ]
        for item in bad:
            with self.subTest(item=item), patch.object(writer, "request_json", return_value={"reason": "Try fishing.", **item}):
                with self.assertLogs(writer.logger, "WARNING"):
                    self.assertEqual(writer.write([FISH], "en", self.settings), [])

    def test_unavailable_provider_keeps_already_verified_cards(self):
        with patch.object(writer, "request_json", side_effect=[
            {"reason": "Try river fishing.", "sources": [1]}, AIProviderError("offline"),
        ]), self.assertLogs(writer.logger, "WARNING"):
            result, = writer.write([FISH, SEA], "en", self.settings)
        self.assertEqual(result.app_id, 1)
        with patch.object(writer, "request_json", side_effect=AIProviderError("offline")):
            with self.assertRaises(AIProviderError):
                writer.write([FISH], "en", self.settings)

    def test_no_calls_without_configuration_or_usable_evidence(self):
        with patch.object(writer, "request_json") as provider:
            self.assertEqual(writer.write([], "en", self.settings), [])
            with self.assertLogs(writer.logger, "WARNING"):
                self.assertEqual(writer.write([game(3, "Please add local co-op.")], "en", self.settings), [])
            self.settings.review_reasons_provider = "off"
            self.assertEqual(writer.write([FISH], "en", self.settings), [])
            self.settings.review_reasons_provider = "deepseek"
            self.settings.deepseek_api_key = ""
            self.assertEqual(writer.write([FISH], "en", self.settings), [])
            provider.assert_not_called()
