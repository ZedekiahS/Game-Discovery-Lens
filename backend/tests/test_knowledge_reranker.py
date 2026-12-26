"""Offline ablation and fallback checks for the local passage reranker."""
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from app.services.patch_notes import reranker, source_store
from app.api import warhammer_sources as api
from app.services.patch_notes.source_types import Source


def article(name, *lines, kind="wiki"):
    return Source(kind, f"{kind}:413150:{name}", name, "", "Wiki", "", list(lines))


class PassageRankingTests(unittest.TestCase):
    def test_answer_passages_respect_the_visible_page_of_articles(self):
        long = article("Long", *[f"Topic {i}" for i in range(12)])
        other = [article(str(i), f"Topic {i}") for i in range(api.PAGE_SIZE)]
        matches = [(long, line) for line in long.passages] + [(s, s.passages[0]) for s in other]
        index = Mock(ranker=None)
        index.search.return_value = matches
        request = api.Search(appId=413150, kind="wiki", query="Topic", offset=api.PAGE_SIZE)
        with patch.object(api, "_archive", return_value=None), patch.object(source_store, "current", return_value=index):
            result = api._search(request, None, passages=True)
        self.assertEqual(result.total, api.PAGE_SIZE + 1)
        self.assertEqual([c.key for c in result.results], [other[-1].key])
        self.assertIs(result.reranker, False)

    def test_reranking_only_sees_the_first_twenty_hybrid_passages_of_the_requested_kind(self):
        ranker = Mock()
        ranker.score.return_value = np.array([0] * 19 + [12])
        sources = [article(f"Page {i}", f"Orchard entry {i}.") for i in range(24)]
        sources.extend([article("Elsewhere", "Mine shaft."), article("Guide", "Orchard hints.", kind="guide")])
        index = source_store.CommunityIndex(sources, "", np.array([]), None, app_id=413150, ranker=ranker)
        hybrid = index.search("wiki", "orchard", [], mode="hybrid", passages=True)
        ranked = index.search("wiki", "orchard", [], passages=True)
        self.assertEqual(len(hybrid), 24)
        ranker.score.assert_called_once_with("orchard", [f"{s.title}: {p}" for s, p in hybrid[:20]])
        self.assertEqual(ranked[0], hybrid[19])
        self.assertEqual(ranked[20:], hybrid[20:])
        self.assertCountEqual([p for _, p in ranked], [p for _, p in hybrid])

    def test_rag_keeps_two_sections_while_search_displays_the_best_section_once(self):
        source = article("Grove", "Mango trees.", "Mango seeds.")
        ranker = Mock()
        ranker.score.return_value = np.array([-6, 6])
        index = source_store.CommunityIndex([source], "", np.array([]), None, app_id=413150, ranker=ranker)
        self.assertEqual(index.search("wiki", "mango", [], passages=True),
                         [(source, "Mango seeds."), (source, "Mango trees.")])
        self.assertEqual(index.search("wiki", "mango", []), [(source, "Mango seeds.")])

    def test_four_modes_use_only_their_own_retrieval_stages(self):
        sources = [article("Grove", "Mango trees."), article("Field", "Tropical fruit.")]
        embedder, ranker = Mock(), Mock()
        embedder.encode.return_value = np.array([[1., 0.]])
        ranker.score.return_value = np.array([-6, 6])
        vectors = np.array([[0., 1.], [1., 0.]])
        index = source_store.CommunityIndex(sources, "", vectors, embedder, app_id=413150, ranker=ranker)
        with patch.object(index.keywords, "ranking", wraps=index.keywords.ranking) as lexical:
            for mode, expected, stages in (
                ("keyword", ["Grove"], (1, 0, 0)),
                ("vector", ["Field", "Grove"], (0, 1, 0)),
                ("hybrid", ["Grove", "Field"], (1, 1, 0)),
                ("reranked", ["Field", "Grove"], (1, 1, 1)),
            ):
                with self.subTest(mode=mode):
                    lexical.reset_mock()
                    embedder.reset_mock()
                    ranker.reset_mock()
                    hits = index.search("wiki", "mango", [], passages=True, mode=mode)
                    self.assertEqual([s.title for s, _ in hits], expected)
                    self.assertEqual((lexical.call_count, embedder.encode.call_count, ranker.score.call_count), stages)

    def test_missing_weights_do_not_download_or_disable_normal_search(self):
        with TemporaryDirectory() as folder, patch("huggingface_hub.snapshot_download",
                                                   side_effect=FileNotFoundError("no local weights")) as download:
            with self.assertLogs(reranker.logger, "WARNING"):
                model = reranker.local(folder)
        self.assertIsNone(model)
        self.assertTrue(download.call_args.kwargs["local_files_only"])
        sources = [article("Grove", "Mango trees."), article("Field", "Mango seeds.")]
        index = source_store.CommunityIndex(sources, "", np.array([]), None, app_id=413150, ranker=model)
        self.assertEqual(index.search("wiki", "mango", []), index.search("wiki", "mango", [], mode="hybrid"))
        self.assertEqual(index.search("wiki", "mango", [], mode="vector"), [])

    def test_inference_failure_retains_hybrid_order_and_disables_broken_ranker(self):
        ranker = Mock()
        ranker.score.side_effect = RuntimeError("inference failed")
        sources = [article("Grove", "Mango trees.", "Mango seeds."), article("Field", "Mango harvest.")]
        index = source_store.CommunityIndex(sources, "", np.array([]), None, app_id=413150, ranker=ranker)
        hybrid = index.search("wiki", "mango", [], mode="hybrid", passages=True)
        with self.assertLogs(source_store.logger, "ERROR"):
            self.assertEqual(index.search("wiki", "mango", [], passages=True), hybrid)
        self.assertIsNone(index.ranker)
        self.assertEqual(index.search("wiki", "mango", [], passages=True), hybrid)
        ranker.score.assert_called_once()

    def test_batched_logits_are_aligned_to_the_unsorted_passages_and_must_be_finite(self):
        # No tokenization files or runtime. Encode length as a surrogate for model output.
        model = reranker.Reranker.__new__(reranker.Reranker)
        model.lock = Lock()
        model.tokenizer, model.session = Mock(), Mock()
        model.tokenizer.encode_batch.side_effect = lambda pairs: [
            SimpleNamespace(ids=[len(text)], attention_mask=[1]) for _, text in pairs]
        model.session.run.side_effect = lambda _, inputs: [inputs["input_ids"].astype(np.float32)]
        texts = ["orchard", "oak", "figs", "flower", "a", "berries", "tree roots"]
        np.testing.assert_array_equal(model.score("plants", texts), list(map(len, texts)))
        self.assertGreater(model.session.run.call_count, 1)
        model.session.run.side_effect = lambda *_: [np.array([[np.nan]])]
        with self.assertRaisesRegex(ValueError, "Non-finite"):
            model.score("plants", ["trees"])
