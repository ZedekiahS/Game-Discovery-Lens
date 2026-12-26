"""Public metadata only. A Workshop file and the linked pages must never be opened."""
from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from app.services.patch_notes import workshop
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.steam import SteamError
from app.services.patch_notes.workshop import compatibility


def mod(*texts: str, title="Example", version="") -> Source:
    return Source("mod", "mod:1", title, workshop.PAGE + "1", "Author", "2026-12-01", list(texts), version)


class WorkshopTests(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads(workshop.CATALOG.read_text(encoding="utf-8"))
        self.rows = {key: {
            "publishedfileid": key, "result": 1, "consumer_app_id": 1142710,
            "visibility": 0, "banned": 0, "time_updated": 86400,
            "title": info["aliases"][0], "description": "A public Workshop description.",
            "file_url": "https://example.invalid/mod.pack",
        } for key, info in self.catalog.items()}
        self.mixer = self.rows["2859968660"]
        self.iee = self.rows["3007996493"]

    def fetch(self):
        document = {"response": {"publishedfiledetails": list(self.rows.values())}}
        with patch.object(workshop.urllib.request, "build_opener") as opener:
            request = opener.return_value.open
            request.return_value = io.BytesIO(json.dumps(document).encode())
            mods = workshop.fetch_mods()
            opener.assert_called_once_with(workshop._NoRedirect)
            request.assert_called_once()
            self.assertEqual(request.call_args.args, (workshop.DETAILS,))
            body = parse_qs(request.call_args.kwargs["data"].decode())
            self.assertEqual(body["itemcount"], [str(len(self.catalog))])
        return {m.key: m for m in mods}

    def test_author_requirements_and_canonical_links(self):
        self.iee["description"] = "[img]https://example.invalid/preview[/img]\n[b]THIS MOD REQUIRES MIXER![/b]"
        self.mixer["description"] = "MCT is recommended.\nIt will work without it, but saves will be bigger."
        self.rows["2791750313"]["description"] = (
            "[u]Mod [b]requires[/b] you to also have "
            "[url=http://steamcommunity.com/sharedfiles/filedetails/?id=2791750896]Part 2[/url] and "
            "[url=https://steamcommunity.com.evil.invalid/workshop/filedetails/?id=2859968660]Extra[/url][/u]"
        )
        mods = self.fetch()
        iee, mixer = mods["mod:3007996493"], mods["mod:2859968660"]
        self.assertEqual(iee.updated, "1970-01-02")
        self.assertEqual(iee.passages, ["THIS MOD REQUIRES MIXER!"])
        self.assertEqual(iee.requirements, {mixer.title: mixer.url})
        self.assertEqual(compatibility(iee, mixer, "9.0.6"), ("requires", iee.passages[0]))
        self.assertEqual(mixer.requirements, {})
        self.assertEqual(compatibility(mixer, mods["mod:2927955021"], "9.0.6"), ("unknown", ""))
        self.assertEqual(mods["mod:2791750313"].requirements, {"Radious Part 2": workshop.PAGE + "2791750896"})

    def test_incomplete_or_non_public_batch_is_not_published(self):
        for key, value in (("consumer_app_id", 1), ("result", 9), ("banned", 1), ("visibility", 2),
                           ("title", ""), ("description", "[img]https://example.invalid/preview[/img]")):
            with self.subTest(key=key), patch.dict(self.mixer, {key: value}), self.assertRaises(SteamError):
                self.fetch()
        self.rows.pop("2859968660")
        with self.assertRaises(SteamError):
            self.fetch()

    def test_game_version_is_not_the_mod_version_or_the_update_date(self):
        self.mixer.update(title="Settings v0.9 Beta", description="Previous version 4.0.23.\nNot updated for 9.0.6.")
        self.iee["description"] = "Ported to Total War: WARHAMMER III – Update 9.0.x"
        mods = self.fetch()
        self.assertEqual(mods["mod:2859968660"].version, "")
        self.assertEqual(mods["mod:3007996493"].version, "9.0.x")
        for version, expected in (("9.0.x", "compatible"), ("9.0.6", "compatible"), ("9.0", "unknown"),
                                  ("9.0.4", "outdated"), ("8.1", "outdated"), ("9.0.10", "unknown")):
            with self.subTest(version=version):
                source = mod(f"Updated for {version}", version=version)
                self.assertEqual(compatibility(source, None, "9.0.6"), (expected, source.passages[0]))
        pending = mod(title="[Needs to be updated after 9.0] Example")
        self.assertEqual(compatibility(pending, None, "9.0.6"), ("outdated", pending.title))
        self.assertEqual(compatibility(pending, None, ""), ("unknown", ""))

    def test_specific_statements_and_patch_conditions(self):
        other = mod(title="Other total overhaul")
        other.aliases = ["OT"]
        for line, expected in (
            ("This mod is compatible with OT.", "compatible"),
            ("Does not work with OT.", "conflict"),
            ("It is not compatible with the normal OT!", "conflict"),
            ("Do not use this mod with Radious, OT or any other overhaul without a viable submod.", "requires_patch"),
            ("OT requires a compatibility patch.", "requires_patch"),
            ("Requires a patch for OT.", "requires_patch"),
            ("与OT不兼容", "conflict"),
        ):
            with self.subTest(line=line):
                self.assertEqual(compatibility(mod(line), other, "9.0.6"), (expected, line))

    def test_ambiguous_or_historical_mentions_do_not_confirm_compatibility(self):
        other = mod(title="MIXER")
        for line in ("Fully compatible with anything on the Workshop!",
                     "Compatible with most mods that are compatible with MIXER.",
                     "MIXER is recommended.", "May conflict with MIXER.", "No patch needed for MIXER.",
                     "Compatible with MIXER only if the setting is disabled.", "Compatible with MIXER on 8.0.",
                     "Compatible with MIXER2.", "Not compatible with MIXER Patch.", "Is it compatible with MIXER?",
                     "Version X is compatible with MIXER.", "MIXER is incompatible with unrelated mods."):
            with self.subTest(line=line):
                self.assertEqual(compatibility(mod(line), other, "9.0.6"), ("unknown", ""))
        previous = mod("Updated for 8.0", "Works with MIXER.", version="8.0")
        self.assertEqual(compatibility(previous, other, "9.0.6"), ("outdated", "Updated for 8.0"))
        disputed = mod("Compatible with MIXER.", "Not compatible with MIXER.")
        self.assertEqual(compatibility(disputed, other, "9.0.6"), ("unknown", ""))
