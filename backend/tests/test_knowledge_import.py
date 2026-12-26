"""Offline checks for curated and revision-linked game references."""
import unittest
from unittest.mock import patch

from app.services.patch_notes import knowledge_import as importer


class KnowledgeImportTests(unittest.TestCase):
    def setUp(self):
        self.requests = self.enterContext(patch.object(importer, "_request"))
        self.enterContext(patch.object(importer.time, "sleep"))

    def test_dated_notes_available_offline_without_claiming_wiki_quotes(self):
        self.requests.side_effect = TimeoutError()
        for app_id, kind, slug, expected in (
            (413150, "wiki", "quality-sprinkler", "8 格"),
            (413150, "body", "the-mines", "第 5 层"),
            (427520, "wiki", "transport-belt", "15 件"),
            (427520, "body", "train-signals", "连锁信号灯"),
        ):
            with self.subTest(app_id=app_id, topic=slug):
                warnings = []
                sources = importer.fetch_sources(app_id, {}, warnings)
                items = {s.key: s for s in sources}
                self.assertEqual(len(items), len(sources))
                self.assertEqual({s.kind for s in sources}, {"wiki", "guide"})
                self.assertTrue(all(s.has_body and s.author == importer.NOTES and s.updated
                                    and "oldid=" in s.url for s in sources))
                self.assertIn(expected, items[f"{kind}:{app_id}:{slug}"].passages[0])
                self.assertEqual(warnings, ["wiki"] if app_id == 427520 else [])
        self.assertEqual(self.requests.call_count, 2)

    def test_live_article_and_reuse_are_tied_to_verified_revision(self):
        article = dict(id="signals", title="Signal", kind="guide", aliases=["信号灯"])
        wiki = dict(domain="wiki.factorio.com", credit="Factorio Wiki contributors", pages=[article])
        revision = dict(revid=19, timestamp="2025-04-01T03:02:00Z")
        listing = dict(rightsinfo=dict(url=importer.LICENSE),
                       pages=[dict(pageid=10, title=article["title"], revisions=[revision])])
        body = ("<p>Use the signal at the crossing.</p><p>" + "X" * 150
                + "</p><h2>History</h2><p>An obsolete mechanic.</p>")
        parsed = dict(pageid=10, revid=19, text=body)
        self.requests.side_effect = [listing, parsed, listing]
        item, = importer._live(427520, wiki, {})
        self.assertEqual(item.passages, ["Use the signal at the crossing."])
        self.assertEqual(item.updated, "2025-04-01")
        self.assertEqual(item.url, "https://wiki.factorio.com/Signal?oldid=19")
        self.assertIn("CC BY-NC-SA 3.0", item.author)
        item.stale = True
        refreshed, = importer._live(427520, wiki, {item.key: item})
        self.assertFalse(refreshed.stale)
        self.assertEqual(self.requests.call_count, 3)
        self.requests.side_effect = [listing, dict(parsed, revid=20)]
        with self.assertRaisesRegex(ValueError, "revision mismatch"):
            importer._live(427520, wiki, {})

    def test_changed_license_retains_only_cached_titles_from_this_catalog(self):
        cached = importer.Source("wiki", "wiki:427520:pollution", "Pollution", "https://wiki.factorio.com/Pollution?oldid=1",
                                 "Contributors", "2023-01-01", ["Content from a previous import."])
        self.requests.return_value = dict(rightsinfo=dict(url="new terms"))
        warnings = []
        with self.assertLogs(importer.logger):
            sources = importer.fetch_sources(427520, {cached.key: cached, "wiki:413150:other": cached}, warnings)
        retained = [entry for entry in sources if entry.stale]
        self.assertEqual(warnings, ["wiki"])
        self.assertEqual([s.key for s in retained], [cached.key])
        self.assertEqual(retained[0].updated, cached.updated)
        self.assertFalse(cached.stale)
