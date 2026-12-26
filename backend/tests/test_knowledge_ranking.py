"""A cross-language alias locates an article even if two sections straddle the vector cutoff."""
import unittest
from unittest.mock import Mock

import numpy as np

from app.services.patch_notes.source_store import CommunityIndex
from app.services.patch_notes.source_types import Source


class NamedArticleRankingTests(unittest.TestCase):
    def setUp(self):
        self.article = Source("guide", "body:413150:cave", "Hidden cave", "", "Wiki", "",
                              ["A key unlocks the entrance.", "Mushrooms appear every other day."],
                              aliases=["隐蔽洞穴"])
        self.other = Source("guide", "body:413150:unrelated", "Beach", "", "Wiki", "",
                            ["Shells wash up on shore."])

    def search(self, query, second_score):
        # Unit vectors whose dot products with the query are the desired cosines.
        values = np.array([0.54, second_score, 0.54])
        vectors = np.column_stack((values, np.sqrt(1 - values ** 2)))
        embedder = Mock()
        embedder.encode.return_value = np.array([[1.0, 0.0]])
        index = CommunityIndex([self.article, self.other], "", vectors, embedder, app_id=413150)
        return index.search("guide", query, [])

    def test_marginal_section_match_keeps_the_overview_and_excludes_unrelated_articles(self):
        self.assertEqual(self.search("隐蔽洞穴如何进入？", 0.57), [(self.article, self.article.passages[0])])

    def test_strong_match_can_still_surface_a_later_section(self):
        self.assertEqual(self.search("隐蔽洞穴里多久长出蘑菇？", 0.75), [(self.article, self.article.passages[1])])

    def test_original_language_detail_is_not_displaced_by_the_lead_bonus(self):
        index = CommunityIndex([self.article], "", np.array([]), None, app_id=413150)
        hits = index.search("guide", "Are there mushrooms in the Hidden cave?", [])
        self.assertEqual(hits, [(self.article, self.article.passages[1])])

    def test_unnamed_article_remains_eligible_at_the_recall_threshold(self):
        self.assertEqual(self.search("哪里有蘑菇？", 0.56), [(self.article, self.article.passages[1])])
