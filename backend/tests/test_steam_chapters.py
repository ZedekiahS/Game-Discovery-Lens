"""Offline regressions for Steam chapter access, persistent backoff and HTML exports."""
from dataclasses import replace
from email.utils import formatdate
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from app.services.patch_notes import guide_import as guides
from app.services.patch_notes.source_types import Source


def guide(index=0):
    item = guides.STEAM_GUIDES[index]
    return Source("guide", f"guide:{item}", "[Steam 指南简介] Kislev", guides.PAGE + item,
                  "Steam Community Guides", "2026-10-03", ["Introduction"], "8.1.0")


def html(url):
    return (f'<!-- saved from url=(0064){url} -->'
            '<div class="workshopItemTitle">Kislev</div>'
            '<div class="guideTopAuthor">By Player</div>'
            '<div class="subSectionTitle">Deployment</div>'
            '<div class="subSectionDesc">' + 'Use high ground. ' * 12 + '</div>')


class SteamQueueTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.clock = self.enterContext(patch.object(guides.time, "time", return_value=1800000000))
        self.sleep = self.enterContext(patch.object(guides.time, "sleep"))

    def test_respects_retry_after_across_runs_then_rotates_and_reuses_success(self):
        items = [guide(i) for i in (0, 3, 5)]
        error = HTTPError(items[0].url, 429, "Limited", {"Retry-After": "121"}, None)
        with patch.object(guides, "_read", side_effect=error) as read, self.assertLogs(guides.logger):
            self.assertEqual(guides._steam({}, [], items, cache_dir=self.directory), [])
            self.clock.return_value += 120
            warnings = []
            self.assertEqual(guides._steam({}, warnings, items, cache_dir=self.directory), [])
            self.assertEqual(warnings, ["steam-body"])
            read.assert_called_once_with(items[0].url)
        self.clock.return_value += 1
        with patch.object(guides, "_read", side_effect=html) as read:
            chapters = guides._steam({}, [], items, cache_dir=self.directory)
            self.assertEqual([call.args[0] for call in read.call_args_list], [s.url for s in items[1:] + items[:1]])
            self.assertEqual([s.url for s in chapters], [s.url for s in items])
            self.assertEqual(self.sleep.call_count, 2)
            saved = {s.key: s for s in chapters}
            self.assertEqual(guides._steam(saved, [], items, cache_dir=self.directory), chapters)
            self.assertEqual(read.call_count, 3)

    def test_http_date_and_missing_delay_keep_prior_chapters_even_on_restart(self):
        now = self.clock.return_value
        for header, delay in [(formatdate(now + 2700, usegmt=True), 2700), ("", 86400), ("bad", 86400)]:
            error = HTTPError(guide().url, 429, "Limited", {"Retry-After": header}, None)
            saved = replace(guide(), key=f"body:steam:{guides.STEAM_GUIDES[0]}", updated="2024-02-03")
            folder = self.directory / str(delay) / str(len(header))
            self.clock.return_value = now
            with self.subTest(header=header), patch.object(guides, "_read", side_effect=error) as read, \
                    self.assertLogs(guides.logger):
                for timestamp in (now, now + delay - 1):
                    self.clock.return_value = timestamp
                    rows = guides._steam({saved.key: saved}, [], [guide()], cache_dir=folder)
                    self.assertEqual(rows, [saved])
                self.assertEqual(read.call_count, 1)
                self.assertEqual(json.loads((folder / "web.json").read_text())["retry_at"], now + delay)

    def test_offline_exports_check_id_title_and_source_without_claiming_current_version(self):
        (self.directory / "web.json").write_text('{"retry_at": 1800100000}')
        path = self.directory / (guides.STEAM_GUIDES[0] + ".html")
        with patch.object(guides, "_read") as read:
            for invalid in [html(guide(1).url), html(guide().url).replace("Kislev", "Khorne"),
                            html(guide().url).replace("steamcommunity.com", "example.com"),
                            html(guide().url).split("-->")[1]]:
                path.write_text(invalid, encoding="utf-8")
                with self.assertLogs(guides.logger):
                    self.assertEqual(guides._steam({}, [], [guide()], cache_dir=self.directory,
                                                   export_dir=self.directory), [])
            path.write_text(html(guide().url), encoding="utf-8")
            row, = guides._steam({}, [], [guide()], cache_dir=self.directory, export_dir=self.directory)
            self.assertEqual((row.version, row.updated, row.author), ("", "", "Player"))
            self.assertTrue(row.stale)
            self.assertTrue(row.passages[0].startswith("Deployment — Use high ground."))
            read.assert_not_called()

    def test_image_guide_not_refetched_until_update(self):
        page = '<div class="workshopItemTitle">Kislev</div><div class="subSectionDesc"><img></div>'
        with patch.object(guides, "_read", side_effect=[page, html(guide().url)]) as read:
            for _ in range(2):
                self.assertEqual(guides._steam({}, [], [guide()], cache_dir=self.directory), [])
            read.assert_called_once()
            changed = replace(guide(), updated="2026-11-01")
            row, = guides._steam({}, [], [changed], cache_dir=self.directory)
            self.assertEqual(row.updated, changed.updated)


class SteamApiTests(unittest.TestCase):
    def test_webapi_chapters_keep_sort_order_and_never_send_key_to_page_or_query(self):
        sections = [{"sectionid": "20", "title": "Later", "sort_order": 2,
                     "description_text": "[strike]Obsolete[/strike] Attack."},
                    {"sectionid": "10", "title": "Start", "sort_order": 1,
                     "description_text": "[img]secret.png[/img]" + "[b]Keep[/b] a reserve. " * 12}]
        payload = json.dumps({"response": {"sub_sections": sections}}).encode()
        with patch.object(guides._http, "open", return_value=BytesIO(payload)) as request:
            row, = guides._steam({}, [], [guide()], api_key="api-secret")
            req = request.call_args.args[0]
            self.assertTrue(req.full_url.startswith("https://api.steampowered.com/IPublishedFileService/"))
            self.assertNotIn("api-secret", req.full_url)
            self.assertEqual(req.get_header("X-webapi-key"), "api-secret")
            self.assertEqual(parse_qs(urlsplit(req.full_url).query)["publishedfileid"], [guides.STEAM_GUIDES[0]])
            self.assertTrue(row.passages[0].startswith("Start — Keep a reserve."))
            self.assertEqual(row.passages[1], "Later — Attack.")
            with self.assertRaises(ValueError):
                guides._read(guide().url, steam_api_key="api-secret")
            request.assert_called_once()

    def test_no_fallback_web_calls_or_leaked_key_on_missing_sections_or_denied_key(self):
        toc = {"response": {"sub_sections": [{"sectionid": "42", "title": "TOC only"}]}}
        for response in (HTTPError("https://api.steampowered.com", 401, "api-secret", {}, None),
                         json.dumps(toc)):
            with patch.object(guides, "_read", side_effect=[response]) as read, self.assertLogs(guides.logger) as logs:
                warnings = []
                self.assertEqual(guides._steam({}, warnings, [guide(), guide(1)], api_key="api-secret"), [])
                self.assertEqual(warnings, ["steam-body"])
                read.assert_called_once()
                self.assertNotIn("api-secret", " ".join(logs.output))
