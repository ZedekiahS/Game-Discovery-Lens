"""Synthetic community pages only. Unit tests never contact the Wiki or Steam."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from app.services.patch_notes import community_import as community
from app.services.patch_notes.steam import SteamError


PAGE = {"pageid": 42, "title": "Test unit", "revisions": [{"revid": 123, "timestamp": "2024-05-21T08:32:00Z"}]}


def article(text: str, title: str = "Test unit"):
    parsed = {"pageid": 42, "revid": 123, "text": text}
    with patch.object(community, "_wiki", return_value=parsed) as get:
        result = community._wiki_page({**PAGE, "title": title}, "CC BY-NC-SA")
        get.assert_called_once_with(action="parse", oldid=123, prop="text|revid")
        return result


class CommunityImportTests(unittest.TestCase):
    def test_wiki_revision_and_strategies_keep_attribution_and_separate_evidence(self):
        wiki, strategy = article("""
            <aside><h2>Tactical</h2><div class="pi-data-value"><table><tbody>
            <tr><th>Armour:</th><td></td></tr>
            <tr><th>Ammunition:</th><td>48</td></tr></tbody></table></div></aside>
            <div class="toc"><div><li>Table of contents test</li></div></div>
            <h2>Effect<span class="mw-editsection"><span>edit</span></span></h2>
            <ul><li>Range: +24%</li></ul>
            <h2>Strategy</h2><p>Click here to add a strategy!</p>
            <p>Start on the ridge and let the enemy approach the river before sending the cavalry
            to the far bank. Keep a reserve in the village.</p>
            <h2>Gallery</h2><p>Unrelated picture description.</p>""")
        self.assertEqual(wiki.key, "wiki:42")
        self.assertEqual(wiki.kind, "wiki")
        self.assertEqual(wiki.updated, "2024-05-21")
        self.assertIn("CC BY-NC-SA", wiki.author)
        self.assertEqual(wiki.url, community.WIKI + "/wiki/Test_unit?oldid=123")
        self.assertEqual(wiki.passages, ["Tactical — Ammunition: 48.", "Effect — Range: +24%"])
        self.assertEqual(strategy.kind, "guide")
        self.assertEqual(strategy.key, "wiki:42:strategy")
        self.assertEqual(strategy.url, wiki.url + "#Strategy")
        self.assertEqual(len(strategy.passages), 1)
        self.assertIn("Start on the ridge", strategy.passages[0])
        self.assertNotIn("Click here", strategy.passages[0])
        self.assertNotIn("picture", strategy.passages[0])

    def test_guide_credit_and_current_campaign_context(self):
        guide, = article("""
            <dl><dd>The following strategy has been written by wiki user: <b>Example</b>.</dd></dl>
            <h2>Mortal Empires</h2><p>Old campaign instructions.</p>
            <h2>Immortal Empires</h2><table class="article-table"><tr><td>
            Hold your starting province while the northern army secures the main crossing.
            Send a small force to capture the market in the next province.</td></tr></table>
            <table class="navbox"><tr><td>Other pages in this category</td></tr></table>""",
            "Test faction/Strategy")
        self.assertEqual(guide.kind, "guide")
        self.assertIn("Example", guide.author)
        self.assertIn("CC BY-NC-SA", guide.author)
        self.assertEqual(len(guide.passages), 1)
        self.assertTrue(guide.passages[0].startswith("Immortal Empires — Hold"))

    def test_no_empty_or_placeholder_strategy(self):
        wiki, = article("""<p>The unit can defend an entrance.</p>
            <h2>Strategy</h2><p>Click here to add a strategy!</p>""")
        self.assertEqual(wiki.kind, "wiki")
        with self.assertRaises(ValueError):
            article("<p>This article is a stub. You can help.</p>", "Stub/Strategy")

    def test_long_passages_keep_section_without_losing_text(self):
        text = "测试完整性" * 401
        blocks = community._passages([("Battle", text + "。"), ("Campaign", "Separate instructions.")])
        self.assertTrue(all(0 < len(p) <= 800 for p in blocks))
        self.assertEqual("".join(p.removeprefix("Battle — ") for p in blocks[:-1]), text + "。")
        self.assertEqual(blocks[-1], "Campaign — Separate instructions.")

    def test_missing_or_mismatched_data_fails_entire_refresh(self):
        with patch.object(community, "_wiki", return_value={"pageid": 42, "revid": 999}):
            with self.assertRaisesRegex(ValueError, "revision mismatch"):
                community._wiki_page(PAGE, "CC BY-NC-SA")
        for response in ({"pages": [PAGE], "rightsinfo": {"text": "CC BY-NC-SA"}},
                         {"pages": [PAGE], "rightsinfo": {"text": "unknown"}}):
            with patch.object(community, "_wiki", return_value=response):
                with self.assertRaises(SteamError):
                    community.fetch_community()
        with patch.object(community, "_wiki", side_effect=TimeoutError):
            with self.assertRaises(SteamError):
                community.fetch_community()

    def test_steam_summary_label_version_and_utc_date(self):
        row = {"title": "Example", "description": "[b]Updated for patch 6.2.1[/b] [img]bad[/img] "
               "[url=https://other.example/]Reference[/url]", "time_updated": 86400}
        with patch.object(community, "STEAM_GUIDES", ("1234",)), \
                patch.object(community.workshop, "public_items", return_value={"1234": row}) as get:
            guide, = community._steam_guides()
            get.assert_called_once_with(["1234"])
        self.assertEqual(guide.key, "guide:1234")
        self.assertIn("指南简介", guide.title)
        self.assertEqual(guide.version, "6.2.1")
        self.assertEqual(guide.url, "https://steamcommunity.com/sharedfiles/filedetails/?id=1234")
        self.assertEqual(guide.updated, "1970-01-02")
        self.assertEqual(guide.passages, ["Updated for patch 6.2.1 Reference"])

    def test_version_needs_an_explicit_target(self):
        self.assertEqual(community._guide_version("Battle plans", "Before patch 5.2 the cost was 3.5."), "")
        self.assertEqual(community._guide_version("Before Patch 5.2", "Not updated for patch 7.3."), "")
        self.assertEqual(community._guide_version("Battle plans", "Will be updated for patch 7.3."), "")
        self.assertEqual(community._guide_version("攻略", "不适用于版本 6.3。"), "")
        self.assertEqual(community._guide_version("Immortal Empires Update 9.0 Objectives", ""), "9.0")
        self.assertEqual(community._guide_version("Trade", "updated during patch 5.1 and reviewed again "
                                                 "during patch 6.2.1."), "6.2.1")
