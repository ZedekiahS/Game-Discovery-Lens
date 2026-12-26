"""Public tactics snapshots shared between the Windows task and the Docker importer."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from app.scripts import refresh_warhammer_tactics as host
from app.services.patch_notes import guide_import as guides


def response(revision=502, date="2026-12-20", license_text=guides._LICENSE, heading="Campaign Advice"):
    def page(title, text):
        rev = {"revid": revision, "timestamp": date + "T08:01:00Z", "slots": {"main": {"content": text}}}
        return {"title": title, "revisions": [rev]}

    pages = [page(guides._RIGHTS, license_text)]
    for faction in guides._FACTIONS:
        text = f"=={heading}==\nKeep a reserve to cover the flank while approaching the settlement with {faction}."
        pages.append(page(guides._PREFIX + faction, text))
    return json.dumps({"query": {"pages": pages}})


class TacticsHostTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.target = self.folder / "tactics.json"
        self.sleep = self.enterContext(patch.object(host.time, "sleep"))

    def snapshot(self, payload, hours_old=1):
        self.target.write_text(payload, encoding="utf-8")
        timestamp = time.time() - hours_old * 3600
        os.utime(self.target, (timestamp, timestamp))

    def test_host_publishes_complete_snapshot_and_docker_reuses_without_network(self):
        raw = response()
        with patch.object(host, "tactics_response", return_value=raw) as request:
            host.refresh(self.folder)
            self.assertEqual(self.target.read_bytes(), raw.encode())
            host.refresh(self.folder)
            request.assert_called_once_with()
        warnings = []
        with patch.object(guides, "tactics_response") as direct:
            rows = guides._tactics(guides.parse_tactics(response(501)), warnings, self.target)
            direct.assert_not_called()
        self.assertEqual(warnings, ["tactics-host"])
        self.assertEqual(len(rows), len(guides._FACTIONS))
        self.assertTrue(all("oldid=502#" in row.url for row in rows))
        self.assertTrue(all("CC BY-NC-SA" in row.author for row in rows))

    def test_dropped_connection_retries_once_then_publishes(self):
        self.snapshot(response(501), hours_old=19)
        with patch.object(host, "tactics_response", side_effect=[URLError("TLS timeout"), response()]) as request:
            host.refresh(self.folder)
        self.assertEqual(request.call_count, 2)
        self.sleep.assert_called_once_with(5)
        self.assertEqual(self.target.read_bytes(), response().encode())

    def test_rate_limit_license_failure_and_exhausted_retry_preserve_last_good_file(self):
        self.snapshot(response(501), hours_old=20)
        modified = self.target.stat().st_mtime_ns
        limit = HTTPError(guides._SITE, 429, "Too Many Requests", {}, None)
        for effects, error in (([limit], HTTPError), ([response(license_text="Unavailable")], ValueError),
                               ([TimeoutError(), ConnectionError()], ConnectionError)):
            with self.subTest(error=error), patch.object(host, "tactics_response", side_effect=effects) as request:
                self.sleep.reset_mock()
                with self.assertRaises(error):
                    host.refresh(self.folder)
                self.assertEqual(request.call_count, len(effects))
                self.assertEqual(self.sleep.call_count, len(effects) - 1)
                self.assertEqual(self.target.read_bytes(), response(501).encode())
                self.assertEqual(self.target.stat().st_mtime_ns, modified)

    def test_expired_or_future_host_copy_falls_back_to_direct_request(self):
        for age in (27, -1):
            with self.subTest(age=age), patch.object(guides, "tactics_response", return_value=response(503)) as direct:
                self.snapshot(response(), hours_old=age)
                warnings = []
                with self.assertLogs(guides.logger):
                    rows = guides._tactics([], warnings, self.target)
                direct.assert_called_once_with()
                self.assertEqual(rows, guides.parse_tactics(response(503)))
                self.assertEqual(warnings, [])

    def test_invalid_or_downgraded_copy_and_network_failure_keep_all_indexed_chapters(self):
        cached = guides.parse_tactics(response())
        previous = {row.key: row for row in cached}
        cases = {"license": response(503, license_text="Other terms"), "revision": response(501),
                 "date": response(503, date="2026-12-19"), "missing chapter": response(503, heading="Tactics")}
        for name, payload in cases.items():
            with self.subTest(reason=name), patch.object(guides, "tactics_response", side_effect=URLError("offline")):
                self.snapshot(payload)
                warnings = []
                with self.assertLogs(guides.logger):
                    rows = guides.fetch_guides(previous, warnings, [], tactics_file=self.target)
                self.assertEqual(rows, cached)
                self.assertEqual(warnings, ["tactics"])
