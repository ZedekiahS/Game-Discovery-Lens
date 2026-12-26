"""Offline regression tests for the licensed, revision-linked Stardew Wiki mirror."""
from dataclasses import replace
import io
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.services.patch_notes import stardew_wiki as wiki


class StardewWikiTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.page = dict(id="skull-cavern", title="Skull Cavern", kind="guide", aliases=["骷髅洞穴"])
        self.key = "body:413150:skull-cavern"
        stamp = "20260811T015121Z-aaaaaaaaaaaa"
        self.lock = dict(schema=1, snapshot_id=stamp, version="v2.0.0", archive_sha256="b" * 64,
                         archive_name=f"wiki-content-{stamp}.tar.zst", snapshot_digest="a" * 64)
        self.request = self.enterContext(patch.object(wiki._http, "open"))
        self.request.side_effect = lambda *args, **kwargs: io.BytesIO(json.dumps(self.lock).encode())
        self.download = self.enterContext(patch.object(wiki, "_download"))
        self.doc = f"""<title>Skull Cavern - Stardew Valley Wiki</title>
            <p>Outside the article, omit this navigation.</p><div class="mw-parser-output">
            <p>The entrance fee in this example is data-sort-value="25"25g.</p>
            <h2>History</h2><p>Previously cost an obsolete amount.</p></div>
            <div class="printfooter"><a>https://stardewvalleywiki.com/mediawiki/index.php?title=Skull_Cavern&amp;oldid=39#Entry</a></div>
            <li id="footer-info-lastmod"> This page was last edited on 6 July 2026, at 07:30.</li>
            <li id="footer-info-copyright"><a data-external-url="{wiki.LICENSE}">ShareAlike</a></li>"""

    def _sync(self, warnings, cached=None):
        return wiki.snapshot_sources(413150, {"pages": [self.page]}, cached or {}, warnings, self.directory)

    def _archive(self, doc, digest="a" * 64):
        manifest = dict(schema=1, snapshot_id=self.lock["snapshot_id"], digest=digest)
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w") as tar:
            for name, text in [("../content/en/pages/1.html", self.doc),
                               ("content/en/pages/2.html", doc), ("manifest.json", json.dumps(manifest))]:
                member = tarfile.TarInfo(name)
                member.size = len(text.encode())
                tar.addfile(member, io.BytesIO(text.encode()))
        stream.seek(0)
        return wiki._read(stream, self.lock, {self.page["title"]: (self.key, self.page)}, "credit")

    def test_article_has_original_permalink_date_and_no_history_or_navigation(self):
        item = self._archive(self.doc)["Skull Cavern"]
        self.assertEqual(item.updated, "2026-07-06")
        self.assertEqual(item.url, "https://stardewvalleywiki.com/mediawiki/index.php?title=Skull_Cavern&oldid=39")
        self.assertEqual(item.passages, ["The entrance fee in this example is 25g."])
        for bad in (self.doc.replace(wiki.LICENSE, "another license"), self.doc.replace("Skull_Cavern", "Other")):
            with self.assertLogs(wiki.logger):
                self.assertEqual(self._archive(bad), {})
        with self.assertRaisesRegex(ValueError, "manifest"):
            self._archive(self.doc, "c" * 64)

    def test_invalid_lock_redirect_and_archive_fail_before_decompression(self):
        for field, value in [("archive_name", "../other.tar.zst"), ("version", "v2.0.0/other"),
                             ("archive_sha256", "1"), ("snapshot_digest", "c" * 64)]:
            with self.assertRaises(ValueError):
                wiki._check_lock(json.dumps({**self.lock, field: value}).encode())
        with self.assertRaisesRegex(ValueError, "redirect"):
            wiki._AssetsOnly().redirect_request(None, None, 302, "", {}, "https://example.org/elsewhere")
        warnings = []
        (self.directory / self.lock["archive_name"]).write_bytes(b"wrong bytes")
        with self.assertLogs(wiki.logger), patch.object(wiki.subprocess, "Popen") as run:
            self.assertEqual(self._sync(warnings), [])
        run.assert_not_called()
        self.assertEqual(warnings, ["wiki"])

    def test_verified_snapshot_reuse_and_no_downgrade(self):
        warnings = []
        with patch.object(wiki, "_unpack", side_effect=lambda path, lock, wanted, credit: {
            self.page["title"]: wiki._article(self.doc, self.page, self.key, credit)
        }):
            item, = self._sync(warnings)
        self.assertEqual(item.snapshot_date, "2026-08-11")
        self.assertIn("CC BY-NC-SA 3.0", item.author)
        self.assertEqual(self._sync(warnings, {item.key: replace(item, stale=True)}), [item])
        self.assertFalse(warnings)
        newer = replace(item, snapshot_date="2026-08-15")
        with self.assertLogs(wiki.logger):
            self.assertEqual(self._sync(warnings, {item.key: newer}), [replace(newer, stale=True)])
        self.assertEqual(warnings, ["wiki"])
        self.download.assert_called_once()

    def test_first_offline_bootstrap_never_reports_freshness(self):
        self.request.side_effect = TimeoutError()
        (self.directory / "content-lock.json").write_text(json.dumps(self.lock), encoding="utf-8")
        (self.directory / self.lock["archive_name"]).touch()
        warnings = []
        with self.assertLogs(wiki.logger), patch.object(wiki, "_unpack", return_value=self._archive(self.doc)):
            item, = self._sync(warnings)
        self.assertTrue(item.stale)
        self.assertEqual(warnings, ["wiki"])
        self.download.assert_not_called()
