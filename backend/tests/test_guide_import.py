"""Only guide chapters are promoted from public metadata to full-text results."""
import gzip
import io
import json
from dataclasses import replace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from app.services.patch_notes import guide_import as guides
from app.services.patch_notes.source_types import Source


def summary(n=0) -> Source:
    item = guides.STEAM_GUIDES[n]
    return Source("guide", f"guide:{item}", "[Steam 指南简介] Northern campaign", guides.PAGE + item,
                  "Steam Community Guides", "2026-11-30", ["Introduction only."], "8.1.0")


def tactics_page(title: str, text: str) -> dict:
    revision = {"revid": 1025, "timestamp": "2024-03-15T12:00:00Z", "slots": {"main": {"content": text}}}
    return {"title": title, "revisions": [revision]}


class SteamChapterTests(unittest.TestCase):
    def test_ignore_intro_comments_and_scripts_keep_chapter_content_and_attribution(self):
        html = """
            <div class="workshopItemTitle">Northern campaign</div>
            <div class="guideTopAuthor">By <a>Player</a></div>
            <div class="guideTopDescription">An introduction.</div>
            <div class="subSectionTitle">Opening</div>
            <div class="subSectionDesc body"><s>Old</s><script>Removed</script>
              <div class="bb_h1">Choosing a capital</div> First <b>capture</b> the northern settlement.<br>
              Then concentrate troops on the road while the other army patrols the western border.
            </div>
            <div class="subSectionTitle">Deployment</div>
            <div class="subSectionDesc">Position infantry near the hill and split your mobile forces.</div>
            <div class="comments">Comments.</div>"""
        with patch.object(guides._http, "open", return_value=io.BytesIO(gzip.compress(html.encode()))) as request:
            row = guides._steam_body(summary())
        self.assertEqual(request.call_args.args[0].full_url, summary().url)
        self.assertEqual(row.key, "body:steam:" + guides.STEAM_GUIDES[0])
        self.assertEqual((row.author, row.version, row.updated), ("Player", "8.1.0", "2026-11-30"))
        self.assertEqual(len(row.passages), 2)
        self.assertTrue(row.passages[0].startswith("Opening — Choosing a capital First capture"))
        self.assertTrue(row.passages[1].startswith("Deployment — Position infantry"))
        self.assertNotRegex(" ".join(row.passages), "Old|Removed|introduction|Comments")

    def test_no_guide_text_from_title_and_description_or_an_untrusted_link(self):
        html = '<div class="workshopItemTitle">Northern campaign</div><div class="guideTopDescription">Intro</div>'
        with patch.object(guides, "_read", return_value=html) as read:
            self.assertIsNone(guides._steam_body(summary()))
            with self.assertRaises(ValueError):
                guides._steam_body(replace(summary(), url="https://example.org/"))
            read.assert_called_once()
            read.return_value = html + '<div class="subSectionDesc">Truncated'
            with self.assertRaises(ValueError):
                guides._steam_body(summary())

    def test_rate_limit_stops_entire_steam_batch_without_pretending_old_text_was_updated(self):
        saved = replace(summary(1), key="body:steam:" + guides.STEAM_GUIDES[1], updated="2024-01-01")
        warnings = []
        error = HTTPError(summary().url, 429, "Rate limited", {}, None)
        with patch.object(guides, "_read", side_effect=error) as request, self.assertLogs(guides.logger):
            rows = guides._steam({saved.key: saved}, warnings, [summary(), summary(1), summary(2)])
        self.assertEqual(rows, [saved])
        self.assertEqual(warnings, ["steam-body"])
        request.assert_called_once_with(summary().url)

    def test_unchanged_guide_reuses_local_chapters_and_drops_unlisted_ids(self):
        keep = replace(summary(), key="body:steam:" + guides.STEAM_GUIDES[0])
        drop = replace(summary(1), key="body:steam:" + guides.STEAM_GUIDES[1])
        with patch.object(guides, "_read") as request:
            self.assertEqual(guides._steam({keep.key: keep, drop.key: drop}, [], [summary()]), [keep])
            request.assert_not_called()


class TacticsTests(unittest.TestCase):
    def test_only_third_game_chapters_keep_revision_anchors_and_matchup_context(self):
        body = """
==Units==
The unit list goes here and should remain outside the strategy index.
==Multiplayer Strategies==
*'''[[List/Example| Example]]''': Use cavalry to keep their archers occupied while the infantry advances.
*'''Wrong''': The earlier guide applies only in Mortal Empires.
==Campaign Strategies==
===Immortal Empires===
Keep supply lines short and maintain the garrison to secure your rear.
<s>Old advice</s>
{{Navbox}}
[[Category:Not an actual tip]]
"""
        rows = [tactics_page(guides._RIGHTS, guides._LICENSE),
                *(tactics_page(guides._PREFIX + name, body) for name in guides._FACTIONS)]
        with patch.object(guides, "_read", return_value=json.dumps({"query": {"pages": rows}})) as request:
            result = guides.fetch_guides({}, [], [])
        self.assertEqual(request.call_count, 1)
        self.assertEqual(len(result), 2 * len(guides._FACTIONS))
        self.assertEqual(len(result), len({r.key for r in result}))
        matchup, campaign = result[:2]
        self.assertEqual(len(matchup.passages), 1)
        self.assertTrue(matchup.passages[0].startswith("vs Example — Use cavalry"))
        self.assertEqual(campaign.updated, "2024-03-15")
        self.assertIn("CC BY-NC-SA 3.0", campaign.author)
        self.assertEqual(parse_qs(urlsplit(campaign.url).query)["oldid"], ["1025"])
        self.assertEqual(urlsplit(campaign.url).fragment, "Campaign_Strategies")
        self.assertTrue(campaign.passages[0].startswith("Immortal Empires — Keep supply lines"))
        self.assertNotRegex(" ".join(matchup.passages + campaign.passages), "Mortal Empires|Navbox|Old advice|unit list")

    def test_missing_license_page_or_malformed_compression_preserves_previous_sources(self):
        entry = replace(summary(), key="body:tactics:Kislev:Campaign_Strategies")
        pages = [tactics_page(guides._RIGHTS, "Changed terms.")]
        for payload in (json.dumps({"query": {"pages": pages}}).encode(), b"\x1f\x8b\x08"):
            with self.subTest(payload=payload), patch.object(guides._http, "open", return_value=io.BytesIO(payload)):
                warnings = []
                with self.assertLogs(guides.logger):
                    result = guides.fetch_guides({entry.key: entry}, warnings, [])
                self.assertEqual(result, [entry])
                self.assertEqual(warnings, ["tactics"])
