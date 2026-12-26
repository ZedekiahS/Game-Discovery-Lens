"""Offline regression tests for incremental MediaWiki synchronization."""
import gzip
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from app.services.patch_notes import knowledge_import as importer


HOST = "wiki.factorio.com"


def _wiki(count):
    pages = [dict(id=str(n), title=f"Topic {n}", kind="wiki", aliases=[f"主题 {n}"])
             for n in range(1, count + 1)]
    return dict(domain=HOST, credit="Contributors", pages=pages)


def _listing(*numbers):
    pages = [dict(pageid=n, title=f"Topic {n}",
                  revisions=[dict(revid=100 + n, timestamp="2026-04-01T12:00:00Z")]) for n in numbers]
    return dict(rightsinfo=dict(url=importer.LICENSE), pages=pages)


def _parsed(n):
    return dict(pageid=n, revid=100 + n, title=f"Topic {n}", text=f"<p>Verified article number {n}.</p>")


def _cached(n, oldid=80, updated="2026-03-01"):
    return importer.Source("wiki", f"wiki:427520:{n}", f"Topic {n}", f"https://{HOST}/Topic_{n}?oldid={oldid}",
                           "Contributors", updated, ["Previously synchronized text."])


class WikiRevisionTests(unittest.TestCase):
    def test_batches_keep_article_identity_when_listings_are_reordered(self):
        request = Mock(side_effect=[_listing(*range(25, 0, -1)), *map(_parsed, range(1, 26)),
                                    _listing(26), _parsed(26)])
        wiki = _wiki(26)
        sources = importer._live(427520, wiki, {}, request=request)
        queries = [call.kwargs["titles"] for call in request.call_args_list if call.args[1] == "query"]
        self.assertEqual(queries, ["|".join(p["title"] for p in wiki["pages"][:25]), "Topic 26"])
        self.assertEqual(len(sources), 26)
        for n, source in enumerate(sources, 1):
            self.assertEqual(source.key, f"wiki:427520:{n}")
            self.assertEqual(source.passages, [f"Verified article number {n}."])
            self.assertTrue(source.url.endswith(f"?oldid={100 + n}"))

    def test_one_bad_page_keeps_its_cache_and_does_not_block_other_pages(self):
        cached = _cached(2)
        for failure in (HTTPError(HOST, 404, "Missing", {}, None), dict(_parsed(2), title="Another page")):
            with self.subTest(failure=failure), self.assertLogs(importer.logger, level="WARNING"):
                request = Mock(side_effect=[_listing(1, 2, 3), _parsed(1), failure, _parsed(3)])
                warnings = []
                sources = importer._live(427520, _wiki(3), {cached.key: cached}, warnings=warnings, request=request)
                self.assertEqual(warnings, ["wiki"])
                self.assertEqual({s.title for s in sources if not s.stale}, {"Topic 1", "Topic 3"})
                self.assertEqual([s.passages for s in sources if s.stale], [cached.passages])
                self.assertFalse(cached.stale)

    def test_older_id_or_date_cannot_replace_a_newer_article(self):
        for cached in (_cached(1, oldid=102), _cached(1, updated="2026-04-02")):
            with self.subTest(cached=cached), self.assertLogs(importer.logger, level="WARNING"):
                request = Mock(side_effect=[_listing(1)])
                warnings = []
                retained, = importer._live(427520, _wiki(1), {cached.key: cached}, warnings=warnings, request=request)
                self.assertEqual(warnings, ["wiki"])
                self.assertTrue(retained.stale)
                self.assertEqual((retained.url, retained.updated), (cached.url, cached.updated))
                request.assert_called_once()

    def test_rate_limit_stops_parsing_and_subsequent_batches(self):
        cached = _cached(26)
        request = Mock(side_effect=[_listing(*range(1, 26)), _parsed(1), HTTPError(HOST, 429, "Slow down", {}, None)])
        warnings = []
        with self.assertLogs(importer.logger, level="WARNING"):
            sources = importer._live(427520, _wiki(26), {cached.key: cached}, warnings=warnings, request=request)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(warnings, ["wiki"])
        self.assertEqual({s.title: s.stale for s in sources}, {"Topic 1": False, "Topic 26": True})

    def test_coverage_separates_editorial_notes_fresh_cached_and_missing_articles(self):
        note = importer.Source("guide", "body:427520:note", "Note", "https://wiki.factorio.com/",
                               importer.NOTES, "2026-01-01", ["Bilingual overview."])
        cached = _cached(2)
        cached.stale = True
        for config in ("mediawiki", "snapshot"):
            catalog = json.dumps({config: _wiki(3)})
            with self.subTest(config=config), patch.object(Path, "read_text", return_value=catalog):
                stats = importer.coverage(427520, [note, _cached(1), cached, _cached(4)])
                self.assertEqual(stats, dict(configured=3, fresh=1, cached=1, missing=1, notes=1,
                                             license=importer.LICENSE))

    def test_gzip_response_and_uncompressed_size_limit(self):
        body = json.dumps(dict(query=_listing(1))).encode()
        oversized = b'{"query":{"text":"' + b"x" * (5 * 1024 * 1024) + b'"}}'
        responses = [BytesIO(gzip.compress(data, compresslevel=1)) for data in (body, oversized)]
        with patch.object(importer._http, "open", side_effect=responses) as http:
            self.assertEqual(importer._request(HOST, "query"), _listing(1))
            self.assertEqual(http.call_args.args[0].get_header("Accept-encoding"), "gzip")
            with self.assertRaisesRegex(ValueError, "too large"):
                importer._request(HOST, "query")
