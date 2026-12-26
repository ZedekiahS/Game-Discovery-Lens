"""Fail on bad shared inputs before fetching remote material or writing an index."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.scripts import check_knowledge, sync_knowledge
from app.services.patch_notes.knowledge_catalog import CATALOG, load_profiles, load_sources
from app.services.patch_notes.profile_import import release_of

EXAMPLE = CATALOG.parents[1] / "docs" / "examples" / "knowledge"


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "knowledge").mkdir()
        self.registry = self.root / "knowledge-games.json"
        self.sources = self.root / "knowledge" / "900001.json"
        self.profile, = json.loads((EXAMPLE / self.registry.name).read_bytes())
        self.notes = json.loads((EXAMPLE / "knowledge" / self.sources.name).read_bytes())["notes"]
        self.registry.write_text(json.dumps([self.profile]), encoding="utf-8")
        self.game = load_profiles(self.root)[900001]

    def test_registry_rejects_ambiguous_ids_patterns_aliases_and_incomplete_examples(self):
        self.registry.write_text(json.dumps([self.profile] * 2), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            load_profiles(self.root)
        for change in ({"appId": x} for x in (2868840, 1142710, 0, True, "900001")):
            self.check_invalid_profile(change)
        for change in ({"releasePattern": "Update"}, {"betaPattern": "["},
                       {"domains": ["wiki.example.org/path"]}, {"domains": ["a@wiki.example.org"]},
                       {"examples": {"wiki": []}}, {"aliases": {"A": ["灯"], "B": ["灯"]}},
                       {"aliases": {"A": ["B"], "b": ["灯"]}}):
            self.check_invalid_profile(change)
        self.registry.write_text('[{"appId": 1, "appId": 2}]', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate JSON"):
            load_profiles(self.root)

    def check_invalid_profile(self, change):
        with self.subTest(change=change), self.assertRaises(ValueError):
            self.registry.write_text(json.dumps([self.profile | change]), encoding="utf-8")
            load_profiles(self.root)

    def test_reject_bad_notes_and_remote_imports(self):
        wiki, guide = self.notes
        page = {k: wiki[k] for k in ("id", "kind", "title", "aliases")}
        remote = dict(pages=[page | {"id": "other"}], domain=self.game.domains[0], credit="Contributors")
        for fields in ({"url": "http://wiki.example.org/Page"}, {"url": "https://other.example.org/Page"},
                       {"url": "https://wiki.example.org/Page?oldid=0"}, {"passages": ["English only."]},
                       {"updated": "2026-02-30"}, {"kind": "mod"}, {"id": "bad:slug"}):
            self.check_invalid_sources(dict(notes=[wiki | fields, guide]))
        for config in ({"notes": [wiki]}, {"snapshot": {"pages": [page]}},
                       {"mediawiki": remote | {"pages": [page]}},
                       {"mediawiki": remote | {"domain": "unknown.site"}},
                       {"mediawiki": remote | {"apiPath": "/private"}},
                       {"mediawiki": remote, "snapshot": {"pages": [page]}}):
            self.check_invalid_sources({"notes": self.notes} | config)

    def check_invalid_sources(self, data):
        self.sources.write_text(json.dumps(data), encoding="utf-8")
        with self.subTest(fields=list(data)), self.assertRaises(ValueError):
            load_sources(self.root, self.game)

    def test_manual_sync_checks_sources_before_opening_a_database_session(self):
        with patch.object(sync_knowledge, "CATALOG", self.root), patch.object(sync_knowledge, "SessionLocal") as db, \
                patch("sys.argv", ["sync_knowledge", "--app-id", "427520"]), self.assertRaises(FileNotFoundError):
            sync_knowledge.main()
        db.assert_not_called()

    def test_offline_preview_uses_the_production_release_parser(self):
        with redirect_stdout(StringIO()) as result:
            check_knowledge.check(CATALOG)
            check_knowledge.check(EXAMPLE, 900001, ("Lantern Valley 1.2.3 Update", "Lantern Valley 1.2.4 Beta",
                                                    "Lantern Valley 1.2.4 Preview"))
        for token in ("Factorio", "Stardew Valley", "notes-only", "main 1.2.3", "beta 1.2.4", "ignored"):
            self.assertIn(token, result.getvalue())
        with self.assertRaisesRegex(ValueError, "no profile"):
            check_knowledge.check(EXAMPLE, 413150)
        self.assertIsNone(release_of(self.game.model_copy(update={"release_pattern": r"(Lantern)"}), "Lantern"))
