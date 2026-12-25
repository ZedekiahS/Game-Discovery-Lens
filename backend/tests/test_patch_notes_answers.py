"""Questions about a four-post game whose correct answers can be read off the fixture."""
from __future__ import annotations

from dataclasses import replace
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.services.patch_notes import writer
from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.index import PatchIndex, SourcePost, text_hash
from tests.patch_notes_fixture import ANNOUNCEMENTS, MANUAL, HashEmbedder


def build(announcements=ANNOUNCEMENTS, *, vectors: bool = True) -> Answerer:
    index = PatchIndex(
        [SourcePost(a.gid, a.title, a.title_zh, a.url, a.timestamp, a.content, a.content_zh) for a in announcements],
        MANUAL,
    )
    if vectors:
        embedder = HashEmbedder()
        rows = embedder.encode(index.passages)
        assert index.use_vectors(embedder, {text_hash(t): row for t, row in zip(index.passages, rows, strict=True)})
    return Answerer(index)


def cited(answer):
    """The change that the headline is about."""
    return next(item for item in answer.items if item.id == answer.answer_id)


def versions(items) -> list[str]:
    return [item.version for item in items]


class PatchAnswerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.answerer = build()

    def ask(self, question: str):
        return self.answerer.answer(question)

    def test_answer_names_version_date_and_post(self):
        answer = self.ask("扇舞什么时候被削弱的？")
        self.assertEqual(answer.status, "answered")
        for headline, when in ((answer.headline.zh, answer.when.zh), (answer.headline.en, answer.when.en)):
            self.assertIn("v0.103.0", headline)
            self.assertIn("2026-04-20", when)
        self.assertEqual((answer.detail.zh, answer.detail.en), ("伤害 12(15) → 10(13)", "Damage 12(15) → 10(13)"))
        (value,) = cited(answer).values
        self.assertEqual((value.label.zh, value.old.zh, value.new.zh), ("伤害", "12(15)", "10(13)"))
        self.assertEqual(cited(answer).url, "https://store.steampowered.com/news/app/1/view/4")

    def test_the_cited_change_is_shown_among_the_others(self):
        answer = self.ask("扇舞什么时候被削弱的？")
        self.assertEqual(versions(answer.items), ["v0.101.0", "v0.103.0"])
        self.assertEqual(cited(answer).version, "v0.103.0")

    def test_english_and_chinese_questions_agree(self):
        for chinese, english in (
            ("扇舞什么时候被削弱的？", "When was Fan Dance nerfed?"),
            ("扇舞一共改过几次？", "How many times has Fan Dance been changed?"),
            ("铁壁什么时候重做的", "Which update reworked Iron Wall?"),
            ("v0.101.0 改了什么？", "What changed in v0.101.0?"),
            ("扇舞现在伤害是多少？", "How much damage does Fan Dance deal now?"),
        ):
            with self.subTest(english=english):
                a, b = self.ask(chinese), self.ask(english)
                self.assertEqual((b.status, b.headline), (a.status, a.headline))
                self.assertEqual(versions(b.items), versions(a.items))

    def test_beta_change_says_which_main_update_shipped_it(self):
        item = cited(self.ask("扇舞什么时候加强的？"))
        self.assertEqual((item.version, item.branch), ("v0.101.0", "beta"))
        self.assertEqual((item.shipped_version, item.shipped_date), ("v0.102.0", "2026-04-10"))

    def test_main_update_recaps_do_not_count_as_new_changes(self):
        answer = self.ask("扇舞一共改过几次？")
        self.assertEqual(answer.headline.zh, "扇舞（Fan Dance）改过 2 次，最近一次是 v0.103.0 的削弱。")
        self.assertEqual(answer.headline.en, "Fan Dance has changed 2 times, most recently with the nerf in v0.103.0.")
        self.assertEqual(versions(answer.items), ["v0.101.0", "v0.103.0"])
        self.assertEqual([(i.version, i.repeats_beta) for i in answer.related], [("v0.102.0", True)])

    def test_a_main_update_that_goes_further_than_the_beta_is_a_change_of_its_own(self):
        def with_main(english: str, chinese: str) -> list[str]:
            main = replace(
                ANNOUNCEMENTS[2],
                content=ANNOUNCEMENTS[2].content.replace("9(12) -> 12(15)", english),
                content_zh=ANNOUNCEMENTS[2].content_zh.replace("9(12) 提高至 12(15)", chinese),
            )
            answer = build([*ANNOUNCEMENTS[:2], main, ANNOUNCEMENTS[3]]).answer("扇舞一共改过几次？")
            return versions(item for item in answer.items if not item.repeats_beta)

        self.assertEqual(with_main("12(15) -> 14(17)", "12(15) 提高至 14(17)"), ["v0.101.0", "v0.102.0", "v0.103.0"])
        # A recap can sum up from an older value. It still ends where the beta did.
        self.assertEqual(with_main("8(11) -> 12(15)", "8(11) 提高至 12(15)"), ["v0.101.0", "v0.103.0"])

    def test_a_phrase_from_another_version_does_not_answer_for_the_one_asked_about(self):
        self.assertEqual(cited(self.ask("新增纯键盘模式是什么时候")).version, "v0.101.0")
        answer = self.ask("v0.103.0 里新增的纯键盘模式怎么用")
        self.assertNotIn("v0.101.0", versions(answer.items))

    def test_current_value_differs_between_branches(self):
        answer = self.ask("扇舞现在伤害是多少？")
        self.assertEqual(answer.headline.zh, "扇舞（Fan Dance）现在的伤害：正式版 12(15)；测试版 10(13)。")
        states = {s.branch: s.values[0] for s in answer.current}
        self.assertEqual({b: (v.value.en, v.since) for b, v in states.items()}, {
            "main": ("12(15)", "v0.102.0"), "beta": ("10(13)", "v0.103.0"),
        })

    def test_a_rework_clears_the_old_number(self):
        beta = [s for s in self.ask("铁壁现在给多少格挡？").current if s.branch == "beta"]
        self.assertFalse(any(s.values for s in beta))

    def test_says_not_found_when_the_posts_do_not_say(self):
        for question in (
            "铁壁什么时候增强的？",  # it was only nerfed and reworked
            "v0.104.0 改了什么？",  # no such post
            "什么时候加入成就系统的？",  # nothing about it
            "When was Iron Wall buffed?",
            "When were achievements added?",
            "When does the Switch version come out?",
            "How much does the game cost?",
        ):
            with self.subTest(question=question):
                answer = self.ask(question)
                self.assertEqual(answer.status, "not_found", answer.headline)
                self.assertEqual(answer.items, [])

    def test_a_name_that_no_post_mentions_is_not_replaced_by_a_similar_one(self):
        answer = self.ask("月步的伤害什么时候改的？")
        self.assertEqual((answer.status, answer.route), ("not_found", "unknown_name"), answer.headline)

    def test_coverage_is_kept_out_of_the_headline(self):
        for question in ("v0.104.0 改了什么？", "什么时候加入成就系统的？"):
            answer = self.ask(question)
            self.assertNotIn("2026-04-20", answer.headline.zh + answer.headline.en)
            self.assertIn("v0.103.0", answer.when.zh)
            self.assertIn("v0.103.0", answer.when.en)

    def test_known_card_but_unanswered_question_offers_its_changes(self):
        for question in ("扇舞为什么被削弱？", "扇舞玩偶什么时候开售？"):  # no reason given; only in a newsletter
            with self.subTest(question=question):
                answer = self.ask(question)
                self.assertEqual(answer.status, "not_found", answer.headline)
                self.assertLessEqual({"v0.101.0", "v0.103.0"}, set(versions(answer.items)))

    def test_every_item_can_be_traced_and_every_sentence_is_bilingual(self):
        for question in ("扇舞一共改过几次？", "v0.103.0 改了什么？", "什么时候有纯键盘模式？"):
            answer = self.ask(question)
            self.assertTrue(answer.items, question)
            self.assertTrue(answer.headline.zh and answer.headline.en)
            for item in answer.items:
                self.assertTrue(item.version and item.date and item.url.startswith("https://"))

    def test_works_without_vectors(self):
        answerer = build(vectors=False)
        self.assertEqual(answerer.index.mode, "keyword")
        self.assertEqual(cited(answerer.answer("扇舞什么时候被削弱的？")).version, "v0.103.0")
        self.assertEqual(answerer.answer("什么时候加入成就系统的？").status, "not_found")


class PatchSummaryTests(unittest.TestCase):
    """Text from a model is shown only if its sources back every sentence."""

    settings = SimpleNamespace(
        ai_enabled=True, ai_provider="deepseek", ai_timeout_seconds=1,
        deepseek_api_key="test-key", deepseek_base_url="https://llm.test", deepseek_model="test-model",
    )

    @classmethod
    def setUpClass(cls) -> None:
        cls.answer = build().answer("扇舞什么时候被削弱的？")

    def write(self, content: str, settings=None):
        body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        with patch("app.services.deepseek.urllib.request.urlopen") as provider:
            provider.return_value.__enter__.return_value.read.return_value = body
            return writer.write(self.answer, "zh", settings or self.settings), provider

    def test_checked_text_is_returned_with_its_sources(self):
        for text in (
            "扇舞在测试版 v0.103.0 被削弱，伤害从 12(15) 降到 10(13)。[1]",
            "Fan Dance was nerfed in the beta v0.103.0 [1]. Its damage went from 12(15) to 10(13).[1]",
        ):
            with self.subTest(text=text):
                written, _ = self.write(json.dumps({"answerable": True, "answer": text}))
                self.assertEqual(written.text, text)
                self.assertEqual(written.sources[0], self.answer.answer_id)

    def test_unsupported_text_is_dropped(self):
        for text in (
            "扇舞在 v0.103.0 被削弱。",  # no citation
            "扇舞在 v0.103.0 被削弱。[99]",  # no such source
            "扇舞的伤害降到了 8(11)。[1]",  # number is not in the source
            "扇舞在 v0.109.0 被削弱。[1]",  # wrong version
            "扇舞在 v0.103.0 被削弱。[1]它之后还会再改。",  # second sentence has no source
            "Fan Dance was nerfed in v0.103.0 [1]. It will change again.",
        ):
            with self.subTest(text=text):
                with self.assertLogs(writer.logger, "WARNING"):
                    self.assertIsNone(self.write(json.dumps({"answerable": True, "answer": text}))[0])

    def test_bad_replies_and_errors_leave_the_quoted_answer(self):
        with self.assertLogs(writer.logger, "WARNING"):
            for content in ("not json", "[]"):
                self.assertIsNone(self.write(content)[0])
            with patch("app.services.deepseek.urllib.request.urlopen", side_effect=ConnectionResetError):
                self.assertIsNone(writer.write(self.answer, "zh", self.settings))
        for content in ("{}", '{"answerable": false, "answer": ""}', '{"answerable": true, "answer": null}'):
            self.assertIsNone(self.write(content)[0])

    def test_nothing_is_sent_when_switched_off(self):
        for change in ({"ai_enabled": False}, {"ai_provider": "rules"}, {"deepseek_api_key": ""}):
            with self.subTest(change=change):
                written, provider = self.write("{}", SimpleNamespace(**{**vars(self.settings), **change}))
                self.assertIsNone(written)
                provider.assert_not_called()
