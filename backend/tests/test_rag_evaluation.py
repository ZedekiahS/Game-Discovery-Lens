"""Ablation denominators and the chain from each claimed fact to the indexed text."""
import unittest

from app.scripts.evaluate_knowledge import FIXTURE
from app.scripts.evaluate_rag import MODES, grade_answer, identity, load_cases, score


def sample(text, pattern):
    key = "wiki:413150:item"
    card = dict(key=key, title="Item", url="https://example.org/item", excerpt=text, stale=False, status="reference")
    target = dict(key=key, sha256=identity(key, text)[1], patterns=[pattern])
    citation = dict(key=key, title=card["title"], url=card["url"], excerpt=text, quote=text)
    return card, target, citation


class RagEvaluationTests(unittest.TestCase):
    def setUp(self):
        a, x, p = sample("It costs 12 gold.", r"12 gold")
        b, y, q = sample("It lasts 3 hours.", r"3 hours")
        self.cards = [a, b]
        self.targets = [x, y]
        self.reply = dict(text="Pay 12 gold for 3 hours.", key=p["key"], quote=p["quote"], citations=[p, q])

    def test_two_passages_from_the_same_article_require_two_complete_valid_citations(self):
        self.assertEqual(grade_answer(self.targets, self.cards, self.reply)["grounded"], 1)
        first, second = self.reply["citations"]
        for bad in ({"text": "Pay 12 gold."}, {"citations": [first]}, {"citations": [first, first]},
                    {"citations": [first, second, first | {"key": "unknown"}]},
                    {"citations": [first, second | {"url": "different"}]},
                    {"citations": [first, second | {"quote": "3 hours for 12 gold"}]},
                    {"citations": [first, second | {"excerpt": first["excerpt"]}]}):
            with self.subTest(bad=bad):
                self.assertEqual(grade_answer(self.targets, self.cards, self.reply | bad)["grounded"], 0)
        for change in ({"stale": True}, {"status": "outdated"}, {"excerpt": "It lasts 3 hours. Changed."}):
            cards = [self.cards[0], self.cards[1] | change]
            self.assertEqual(grade_answer(self.targets, cards, self.reply)["grounded"], 0)

    def test_reversed_claims_cannot_pass_by_matching_the_combined_answer(self):
        p, q = self.reply["citations"]
        swapped = self.reply | {"citations": [p | {"claim": "3 hours"}, q | {"claim": "12 gold"}]}
        self.assertEqual(grade_answer(self.targets, self.cards, swapped)["grounded"], 0)

    def test_single_legacy_quote_and_genuine_refusals(self):
        reply = {k: self.reply[k] for k in ("text", "key", "quote")}
        self.assertEqual(grade_answer(self.targets[:1], self.cards, reply)["grounded"], 1)
        self.assertEqual(grade_answer([], self.cards, {})["refused"], 1)
        self.assertEqual(grade_answer([], self.cards, {"citations": self.reply["citations"]})["refused"], 0)

    def test_multihit_at_five_not_three_and_negatives_do_not_inflate_recall(self):
        x, y = self.targets
        cases = [dict(id="A", **x), dict(id="B", second=y, **x), dict(id="C", key="")]
        ranks = [[x["key"], x["sha256"]], None, None, [y["key"], y["sha256"]]]
        rows = [dict(id=q["id"], suite="fixture", ranking={m: ranks for m in MODES},
                     ms=dict.fromkeys(MODES, i)) for i, q in enumerate(cases, 1)]
        report = score(cases, rows, "fixture")
        self.assertNotIn("answers", report)
        for mode in MODES:
            result = report["retrieval"][mode]
            self.assertEqual(result["single"]["n"], 1)
            self.assertEqual(result["single"]["top1"], 1)
            self.assertEqual(result["multi"], dict(n=1, top1=0, top3=0, top5=1, top20=1))
            self.assertEqual(result["ms"], dict(mean=2, p50=2, p95=2.9))
        for incomplete, digest in ((rows[:-1], "fixture"), (rows, "modified")):
            with self.assertRaises(ValueError):
                score(cases, incomplete, digest)

    def test_earlier_cases_and_new_development_questions_resolve_together(self):
        cases, digest = load_cases([FIXTURE, FIXTURE.with_name("knowledge-wiki-questions.json"),
                                    FIXTURE.with_name("knowledge-dev-v8.json")])
        self.assertEqual(len(cases), 102)
        self.assertEqual(sum("second" in q for q in cases), 8)
        self.assertEqual(len(digest), 64)
        with self.assertRaises(ValueError):
            load_cases([FIXTURE, FIXTURE])
