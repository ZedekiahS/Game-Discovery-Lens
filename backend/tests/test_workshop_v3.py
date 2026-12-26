"""Compatibility and metadata refresh tests using only local Workshop fixtures."""
from dataclasses import replace
import io
import json
import unittest
from unittest.mock import patch

from app.services.patch_notes import workshop
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.steam import SteamError
from app.services.patch_notes.workshop import compatibility, fetch_mods, find_patches


def sample(*lines: str, title: str = "Overhaul") -> Source:
    return Source("mod", "mod:1", title, workshop.PAGE + "1", "Author", "", list(lines))


class WorkshopRefreshTests(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads(workshop.CATALOG.read_text(encoding="utf-8"))
        self.rows = {key: {
            "publishedfileid": key, "result": 1, "consumer_app_id": 1142710, "visibility": 0,
            "banned": 0, "time_updated": 86400, "title": item["aliases"][0], "description": "Public description."
        } for key, item in self.catalog.items()}

    def fetch(self, previous=None):
        payload = {"response": {"publishedfiledetails": list(self.rows.values())}}
        with patch.object(workshop.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(json.dumps(payload).encode())
            return {s.key: s for s in fetch_mods(previous)}

    def test_partial_refresh_identifies_cached_rows_and_preserves_other_updates(self):
        old = self.fetch()
        self.rows["2792731173"]["description"] = "New author statement."
        self.rows["3291116635"]["visibility"] = 2
        self.rows["3293001739"]["description"] = "[img]https://example.invalid/logo.jpg[/img]"
        self.rows.pop("2927955021")
        with self.assertLogs(workshop.logger, "WARNING") as logs:
            updated = self.fetch(old)
        self.assertEqual(len(logs.records), 3)
        self.assertEqual(updated["mod:2792731173"].passages, ["New author statement."])
        self.assertIsNot(updated["mod:2792731173"], old["mod:2792731173"])
        for key in ("mod:3291116635", "mod:3293001739", "mod:2927955021"):
            self.assertIs(updated[key], old[key])
        with self.assertRaises(SteamError):
            self.fetch()
        self.rows.clear()
        with self.assertRaises(SteamError):
            self.fetch(old)

    def test_missing_entry_cannot_reuse_another_items_cached_content(self):
        previous = self.fetch()
        previous["mod:3291116635"] = previous["mod:3293001739"]
        self.rows["3291116635"]["result"] = 9
        with self.assertLogs(workshop.logger, "WARNING"):
            self.assertNotIn("mod:3291116635", self.fetch(previous))

    def test_catalog_patch_links_are_explicit_symmetric_and_confirmed(self):
        mods = self.fetch()
        for key, item in self.catalog.items():
            with self.subTest(mod=key):
                self.assertTrue(item["author"])
                self.assertTrue(item["aliases"])
                self.assertNotIn(key, item.get("requiredItems", []))
                self.assertLessEqual(set(item.get("requiredItems", [])), self.catalog.keys())
                if "patchFor" in item:
                    a, b = item["patchFor"]
                    self.assertNotEqual(a, b)
                    self.assertLessEqual({a, b}, set(item["requiredItems"]))
                    self.assertIn(mods[f"mod:{key}"], find_patches(mods[f"mod:{b}"], mods[f"mod:{a}"], mods))
        sfo, nagash, mixer = (mods[f"mod:{k}"] for k in ("2792731173", "3293001739", "2859968660"))
        patch_key = "mod:3303009031"
        self.assertEqual(find_patches(nagash, sfo, mods), [mods[patch_key]])
        # MIXER is another requirement of this patch, not one of its adaptation targets.
        self.assertNotIn(mods[patch_key], find_patches(mixer, sfo, mods))
        for change in ({"requirements": {}}, {"url": mixer.url}, {"author": "Unrelated"}):
            with self.subTest(change=change):
                changed = mods | {patch_key: replace(mods[patch_key], **change)}
                self.assertEqual(find_patches(nagash, sfo, changed), [])

    def test_lists_conflicts_and_required_patches(self):
        other = sample(title="SFO")
        for line, status in (
            ("Works with: Other, SFO, IEE.", "compatible"),
            ("Compatible with Radious and SFO", "compatible"),
            ("SFO is incompatible, do not use both together", "conflict"),
            ("However, please do not activate the original SFO mod while using this one.", "conflict"),
            ("You absolutely need submods to play this with overhauls like SFO.", "requires_patch"),
        ):
            with self.subTest(line=line):
                self.assertEqual(compatibility(sample(line), other, "9.0.6"), (status, line))

    def test_uncertain_lists_optional_features_and_pending_updates(self):
        other = sample(title="SFO")
        for line in (
            "Added SFO support. Requires SFO.", "Compatible with other mods, but not SFO.",
            "Not compatible with SFO Patch.", "Compatible with SFO when used with the fix.",
            "Works with SFO or another addon.", "Works with SFO if the setting is enabled.",
            "Compatible with SFO and not with other overhauls.", "Only compatible with SFO 8.0.",
            "Compatible with any mod that works with SFO.",
        ):
            with self.subTest(line=line):
                self.assertEqual(compatibility(sample(line), other, "9.0.6"), ("unknown", ""))
        self.rows["2792731173"]["description"] = (
            "Will be updated for 9.0.6.\n[strike]Updated for 9.0.6[/strike]\nPublic mod."
        )
        self.assertEqual(self.fetch()["mod:2792731173"].version, "")
