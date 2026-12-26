"""Warhammer III release detection, evidence boundaries and coexistence with Slay the Spire 2."""
from __future__ import annotations

import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from app.db.models import PatchPost, PatchVector
from app.services.patch_notes import steam, store
from app.services.patch_notes import warhammer_import as wh
from app.services.patch_notes.index import PatchIndex, SourcePost
from tests.patch_notes_fixture import ANNOUNCEMENTS, MANUAL, HashEmbedder


def post(day: int, title: str, content: str) -> SourcePost:
    return SourcePost(str(day), title, None, f"https://example.test/{day}", day * 86400, content, "")


class WarhammerImportTests(unittest.TestCase):
    def test_numbered_releases_keep_their_own_versions(self):
        for title, expected in (
            ("Total War: WARHAMMER III – Patch 1.0.1", "1.0.1"),
            ("Total War: WARHAMMER III - 5.1.0 Patch Notes", "5.1.0"),
            ("Patch Notes 5.2 LIVE NOW!", "5.2"),
            ("Patch 7.2 Live Now", "7.2"),
            ("Patch 9.0.6", "9.0.6"),
        ):
            with self.subTest(title=title):
                self.assertEqual(wh.release_of(title).version, expected)

    def test_ignore_previews_news_and_promotions(self):
        for title in ("Developer Diary: Patch 1.0.2", "Hotfix 6.3.4 - Preview", "Patch 6.3 Dev Blog",
                      "Hotfix 6.0.2 scheduled for Friday", "New Dwarf music coming with Update 9.0",
                      "Total War: WARHAMMER III Update 3.1 now available on macOS & Linux"):
            with self.subTest(title=title):
                self.assertIsNone(wh.release_of(title))

    def test_release_bundled_with_a_dlc_takes_the_version_from_the_announcement(self):
        self.assertEqual(wh.release_of("Lords of the End Times is OUT NOW!",
                                       "[p]The pack is OUT NOW alongside Update 9.0![/p]").version, "9.0")

    def test_keep_unit_hierarchy_and_drop_footer(self):
        body = ("[h1]Battle Balance[/h1][h2]Khorne[/h2][h3]Soul Grinder:[/h3]"
                "[list][*][p]Cost increased from 1700 to 1750 gold.[/p][/*][/list]"
                "[h3]Bloodthirster[/h3][list][*]Duration increased to 25 seconds.[/list]"
                "[h1]⚠ IMPORTANT[/h1]Verify the integrity of the game files.")
        changes = wh.changes(body)
        self.assertEqual(len(changes), 2)
        self.assertIn("Khorne", changes[0].group)
        self.assertIn("Soul Grinder", changes[0].group)
        self.assertNotIn("Soul Grinder", changes[1].group)
        self.assertIn("Bloodthirster", changes[1].group)

    def test_only_explicit_promotions_link_a_beta_to_main(self):
        beta = post(1, "Hotfix 6.0.3 available as opt-in Beta", "[list][*]Fixed the Blood Hosts.[/list]")
        later = post(3, "Hotfix 6.0.4", "[list][*]Fixed another issue.[/list]")
        index = PatchIndex([beta, later], MANUAL, app_id=1142710)
        self.assertIsNone(index.posts[0].shipped_in)
        main = post(2, "Hotfix 6.0.3", "Hotfix 6.0.3 is now out of Beta and live for all players.\n"
                    "[list][*]Reverted splash attacks.\n[i]Dev note: This applies to cavalry.[/i][/list]")
        index = PatchIndex([beta, main, later], MANUAL, app_id=1142710)
        self.assertEqual(index.app_id, 1142710)
        self.assertEqual(index.posts[0].branch, "beta")
        self.assertEqual(index.posts[0].shipped_in, 1)
        self.assertIn("out of Beta", index.records[1].text)
        self.assertTrue(any("Dev note" in r.text for r in index.records))

    def test_plain_unit_labels_are_not_lost_between_stat_lists(self):
        first, second = wh.changes("[h2]Dwarfs[/h2]Thunderbarge\n[list][*]Armour: 120 -> 90[/list]"
                                   "Gyrocopters\n[list][*]Base Missile Damage: 6 -> 8[/list]")
        self.assertEqual(first.group, "Dwarfs / Thunderbarge")
        self.assertEqual(second.group, "Dwarfs / Gyrocopters")

    def test_only_shipped_changes_survive_withdrawals_known_issues_and_roadmap(self):
        body = ("[h1]Campaign[/h1][list][*][strike]Fixed an issue with gifts.[/strike][/list]"
                "[h2]Campaign AI Known Issues[/h2][list][*]The AI may still stop.[/list]"
                "[h2]Battle[/h2][list][*]Fixed a reinforcement crash.[/list]"
                "[h2]WHAT’S NEXT[/h2][list][*]We will adjust the campaign duration.[/list]")
        self.assertEqual([c.text for c in wh.changes(body)], ["Fixed a reinforcement crash."])

    def test_inconsistent_heading_depth_does_not_assign_a_unit_to_two_factions(self):
        body = ("[h2]Dwarfs[/h2][h3]Empire[/h3]Long Rifles\n[list][*]Cost: 850 -> 900[/list]"
                "[list][*]Nuln Ironsides[list][*]Cost: 950 -> 875[/list][/list]")
        first, second = wh.changes(body)
        self.assertEqual(first.group, "Empire / Long Rifles")
        self.assertNotIn("Dwarfs", second.group)
        self.assertIn("Nuln Ironsides", second.group)


class PublisherDetailsTests(unittest.TestCase):
    html = ("<title>Total War: WARHAMMER III - Patch 6.3</title><p>Site navigation</p>"
            '<div class="blogs-details-content-message-post post-content">'
            "<h2>Khorne</h2><ul><li>Fixed a mission.</li><li>Reduced upkeep for\nthe garrison.</li></ul></div>"
            '<div class="post-list-item-message-content post-content">Player reply with unsupported claims.</div>')

    def test_article_keeps_its_own_citation_but_does_not_duplicate_a_release(self):
        steam_post = post(1, "Patch 6.3", "[h2]Khorne[/h2][list][*]Fixed a mission.[/list]")
        url = "https://community.creative-assembly.com/total-war/total-war-warhammer/blogs/78"
        detail = SourcePost("ca:1", "Patch 6.3", None, url, steam_post.timestamp, wh.article_body(self.html, "6.3"), "")
        index = PatchIndex([detail, steam_post], MANUAL, app_id=wh.APP_ID)
        self.assertEqual(len(index.posts), 1)
        self.assertEqual([(r.group, r.text, r.post.url) for r in index.records], [
            ("Khorne", "Fixed a mission.", steam_post.url),
            ("Khorne", "Reduced upkeep for the garrison.", url),
        ])
        with self.assertRaises(ValueError):
            wh.article_body(self.html, "6.3.1")
        with self.assertRaises(ValueError):
            wh.article_body(self.html.replace("blogs-details-content-message-post", "empty"), "6.3")

    def test_only_the_matching_main_release_follows_the_first_party_link(self):
        def announcement(title, link):
            return steam.Announcement("1", title, None, "https://example.test/1", 100,
                                      f'[url="{link}"]Full notes[/url]', "")

        link = "https://news.totalwar.com/wh3-patch-630"
        opener = Mock()
        opener.open.side_effect = TimeoutError("unavailable")
        with patch.object(wh, "build_opener", return_value=opener), self.assertLogs(wh.logger, "WARNING"):
            details = wh.fetch_details([
                announcement("Patch 6.3 Beta", link),
                announcement("Hotfix 6.3.1", link),
                announcement("Patch 6.3", "https://news.totalwar.com.example.test/wh3-patch-630"),
                announcement("Patch 6.3", link),
            ])
        self.assertEqual(details, [])
        opener.open.assert_called_once_with(link, timeout=20)
        with self.assertRaises(ValueError):
            wh._OfficialRedirects().redirect_request(None, None, 302, "", {}, "https://example.test/redirect")


class SharedPatchStorageTests(unittest.TestCase):
    def test_alternating_imports_preserve_both_indexes_and_answers(self):
        address = os.getenv("GDL_TEST_DATABASE_URL")
        if not address:
            self.skipTest("Set GDL_TEST_DATABASE_URL to run PostgreSQL integration tests")
        url = make_url(address)
        if url.drivername != "postgresql+psycopg" or url.host not in {"localhost", "127.0.0.1", "::1"} or url.query:
            raise ValueError("Patch tests require a local PostgreSQL URL without query parameters")
        schema = f"gdl_wh3_test_{uuid4().hex}"
        admin = create_engine(url)
        self.addCleanup(admin.dispose)
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema))

        def drop() -> None:
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))

        self.addCleanup(drop)
        engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
        self.addCleanup(engine.dispose)
        PatchPost.__table__.create(engine)
        PatchVector.__table__.create(engine)
        release = steam.Announcement("wh-1", "Patch 9.0.6", None, "https://example.test", 100,
                                     "[h1]Campaign[/h1][list][*]Fixed a Nagash endgame issue.[/list]", "")
        embedder = HashEmbedder()
        with Session(engine) as db, patch.object(store, "local_embedder", return_value=embedder):
            for game, announcements in ((store.GAME, ANNOUNCEMENTS), (store.WARHAMMER, [release])):
                store.save_posts(db, game.app_id, announcements)
                store.save_vectors(db, store.load_index(db, game), embedder)
            self.assertEqual(store.save_vectors(db, store.load_index(db), embedder), 0)
            one = store.current_answerer(db, "unused")
            two = store.current_answerer(db, "unused", store.WARHAMMER)
            self.assertIs(one, store.current_answerer(db, "unused"))
            self.assertEqual((one.index.mode, two.index.mode), ("hybrid", "hybrid"))
            self.assertEqual([p.version for p in two.index.posts], ["9.0.6"])
            self.assertNotIn("9.0.6", {p.version for p in one.index.posts})
