"""Guard the question mix and the distinction between one hit and both branches."""
from __future__ import annotations

import json
from types import SimpleNamespace
import unittest

from app.scripts.evaluate_warhammer import FIXTURE, answer_score, evidence_ids, retrieval_score


class WarhammerEvaluationTests(unittest.TestCase):
    def test_frozen_questions(self):
        groups = json.loads(FIXTURE.read_text(encoding="utf-8"))["sets"]
        self.assertEqual({group["name"]: len(group["questions"]) for group in groups}, {
            "numbers": 20, "mechanics": 20, "history": 15, "aliases": 15,
            "branches": 10, "old guides": 10, "unsupported": 10,
        })
        questions = [q for group in groups for q in group["questions"]]
        self.assertEqual(len({q["id"] for q in questions}), 100)
        self.assertEqual(len({q["question"] for q in questions}), 100)
        for group in groups:
            for q in group["questions"]:
                self.assertEqual(bool(q["evidence"]), group["name"] != "unsupported", q["id"])

    def test_exact_branch_and_complete_evidence(self):
        def row(i, version, branch, text):
            return SimpleNamespace(id=i, post=SimpleNamespace(version=version, branch=branch), text=text)

        beta = row(1, "6.3", "beta", "Changed the recruitment cost")
        live = row(2, "6.3", "main", beta.text)
        other = row(3, "6.3.1", "main", beta.text)
        keys = [{"version": "6.3", "branch": branch, "quote": "recruitment cost"} for branch in ("beta", "main")]
        question = {"id": "two", "evidence": keys}
        with self.assertRaisesRegex(ValueError, "two"):
            evidence_ids([beta, other], question)
        targets = evidence_ids([beta, live, other], question)
        self.assertEqual(retrieval_score([other, beta], targets), (False, True, False))
        self.assertEqual(retrieval_score([live, beta], targets), (True, True, True))
        self.assertEqual(retrieval_score([live] * 5 + [beta], targets), (True, True, False))
        answer = SimpleNamespace(status="answered", answer_id=2, items=[
            SimpleNamespace(id=2, version="v6.3", branch="main")
        ])
        self.assertEqual(answer_score(answer, keys, targets), (True, False))
        self.assertEqual(answer_score(answer, keys[:1], targets[:1]), (False, False))
        answer.items.append(SimpleNamespace(id=1, version="v6.3", branch="beta"))
        self.assertEqual(answer_score(answer, keys, targets), (True, True))
        answer.status = "not_found"
        self.assertEqual(answer_score(answer, keys, targets), (False, False))
