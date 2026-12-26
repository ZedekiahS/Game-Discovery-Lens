"""Scheduled imports and incremental indexing without public requests."""
from dataclasses import replace
import os
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from fastapi.testclient import TestClient
import numpy as np
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from app.api import warhammer_sources as api
from app.db.database import get_db
from app.db.models import PatchPost, PatchVector
from app.main import app
from app.scripts import sync_patch_notes, sync_warhammer_sources as sources, watch_warhammer as watch
from app.services.patch_notes import community_import as community, source_store, store, sync_state
from app.services.patch_notes.freshness import assess
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.steam import Announcement, SteamError
from app.services.patch_notes.store import WARHAMMER
from tests.patch_notes_fixture import HashEmbedder
from tests.test_warhammer_sources import BASE, PAGE, archive


def entries():
    return [
        Source("wiki", "wiki:1", "Mounts", community.WIKI + "/wiki/Mounts?oldid=100", "Author", "", ["On horseback."]),
        Source("guide", "wiki:1:strategy", "Mounts / Strategy", community.WIKI + "/wiki/Mounts?oldid=100#Strategy",
               "Player", "", ["Unlocking mounts costs skill points."] + [f"Next advice {i}." for i in range(9)]),
        Source("guide", "guide:2", "Steam intro", PAGE + "2", "Steam", "", ["A guide to combat."]),
        Source("mod", "mod:3", "Mod", PAGE + "3", "Author", "", ["Updated for patch 9.0.6."], "9.0.6"),
    ]


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        self.embedder = HashEmbedder()
        self.enterContext(patch.object(source_store, "local_embedder", return_value=self.embedder))

    def test_check_retries_only_failed_job_and_resumes_schedule_after_restart(self):
        now = self.enterContext(patch.object(watch.time, "time", return_value=200000))
        self.enterContext(patch.object(watch, "SessionLocal"))
        sync = self.enterContext(patch.object(watch, "sync"))
        refresh = self.enterContext(patch.object(watch, "refresh", return_value=["steam-body"]))
        watch.check_due(self.folder)
        state = sync_state.read_state(self.folder)
        self.assertEqual(state["warnings"], ["steam-body"])
        self.assertEqual(state["official"]["next"], 200000 + 21600)
        self.assertEqual(state["community"]["next"], 200000 + 86400)
        self.assertTrue(sync.call_args.kwargs["scheduled"])
        self.assertEqual(sync.call_args.kwargs["game"], WARHAMMER)
        now.return_value += 21600
        sync.side_effect = SteamError("provider unavailable")
        with self.assertLogs(watch.logger, level="ERROR"):
            watch.check_due(self.folder)
        official = sync_state.read_state(self.folder)["official"]
        self.assertTrue(official["failed"])
        self.assertEqual(official["lastSuccess"], 200000)
        self.assertEqual(official["next"], now.return_value + 3600)
        watch.check_due(self.folder)
        self.assertEqual(sync.call_count, 2)
        sync.side_effect = None
        now.return_value += 3600
        watch.check_due(self.folder)
        self.assertFalse(sync_state.read_state(self.folder)["official"]["failed"])
        self.assertEqual(sync.call_count, 3)
        refresh.assert_called_once()

    def test_weekend_outage_does_not_disable_official_refresh(self):
        self.enterContext(patch.object(watch, "SessionLocal"))
        sync = self.enterContext(patch.object(watch, "sync"))
        self.enterContext(patch.object(watch, "refresh", side_effect=TimeoutError()))
        with self.assertLogs(watch.logger, level="ERROR"):
            watch.check_due(self.folder)
        sync.assert_called_once()
        state = sync_state.status(self.folder)
        self.assertTrue(state["automatic"])
        self.assertTrue(state["community"]["failed"])
        self.assertFalse(state["official"]["failed"])
        self.assertIsNone(state["community"]["lastSuccess"])

    def test_incremental_sync_reuses_only_the_matching_revision_including_strategy(self):
        data = {"rightsinfo": {"text": "CC BY-NC-SA"}, "pages": [
            {"pageid": 1, "title": "Mounts", "revisions": [{"revid": 100}]}]}
        self.enterContext(patch.object(community, "WIKI_TITLES", ("Mounts",)))
        self.enterContext(patch.object(community.json, "loads", return_value=[]))
        self.enterContext(patch.object(community, "_wiki", return_value=data))
        get = self.enterContext(patch.object(community, "_wiki_page", return_value=[]))
        old = {s.key: s for s in entries()}
        rows = community._wiki_sources(old)
        self.assertEqual([s.key for s in rows], ["wiki:1", "wiki:1:strategy"])
        self.assertIn("坐骑", rows[0].aliases)
        get.assert_not_called()
        data["pages"][0]["revisions"][0]["revid"] += 1
        community._wiki_sources(old)
        get.assert_called_once()

    def test_unchanged_text_is_not_encoded_again_even_if_the_pages_move(self):
        items = entries()
        source_store.save(self.folder, items, self.embedder)
        index = source_store.current(self.folder)
        items = [items[2], items[1], items[0], replace(items[3], passages=["New."])]
        with patch.object(self.embedder, "encode", wraps=self.embedder.encode) as encode:
            source_store.save(self.folder, items, self.embedder, index)
            encode.assert_called_once_with(["Mod: New."])
        after = source_store.current(self.folder)
        np.testing.assert_array_equal(after.vectors[0], index.vectors[-2])
        np.testing.assert_array_equal(after.vectors[-2], index.vectors[0])
        with self.assertRaises(ValueError):
            source_store.save(self.folder, entries(), None, after)
        self.assertEqual(source_store.current(self.folder).docs[-1][1], "New.")

    def test_guide_search_prioritises_the_requested_mode_for_the_named_faction(self):
        items = entries()
        for mode in ("Campaign Mechanics and Tactics", "Multiplayer Strategies"):
            items.append(replace(items[1], title=f"Kislev / {mode}", key=f"body:{mode}",
                                 aliases=["Kislev", "基斯里夫"], passages=["Kislev units."]))
        source_store.save(self.folder, items, None)
        index = source_store.current(self.folder)
        for query, expected in (("基斯里夫多人战术", "Multiplayer"), ("Kislev campaign", "Campaign")):
            with self.subTest(query=query):
                hits = index.search("guide", query, ["Kislev"], bodies_only=True)
                self.assertIn(expected, hits[0][0].title)

    def test_beta_only_or_empty_official_content_does_not_reach_storage(self):
        post = Announcement("1", "Patch 10.0 Beta", None, PAGE + "1", 123, "Preview.", "")
        for item in (post, replace(post, title="Patch 10.0", content=" ")):
            with patch.object(sync_patch_notes, "fetch_announcements", return_value=[item]), \
                    patch.object(sync_patch_notes, "save_posts") as write, self.assertRaises(SteamError):
                sync_patch_notes.sync(Mock(), self.folder, game=WARHAMMER, scheduled=True)
            write.assert_not_called()

    def test_scheduled_release_refresh_rechecks_live_archive_and_rolls_back_failed_encode(self):
        db_url = os.getenv("GDL_TEST_DATABASE_URL")
        if not db_url:
            self.skipTest("Set GDL_TEST_DATABASE_URL to run PostgreSQL integration tests")
        url = make_url(db_url)
        if url.host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Only a local test database is supported")
        schema = f"wh3_sync_{uuid4().hex}"
        admin = create_engine(url)
        self.addCleanup(admin.dispose)
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema))

        def drop():
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))

        self.addCleanup(drop)
        engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
        self.addCleanup(engine.dispose)
        PatchPost.__table__.create(engine)
        PatchVector.__table__.create(engine)
        self.enterContext(patch.object(store, "local_embedder", return_value=self.embedder))
        self.enterContext(patch.object(sync_patch_notes, "local_embedder", return_value=self.embedder))
        fetch = self.enterContext(patch.object(sync_patch_notes, "fetch_announcements"))
        original = Announcement("1", "Patch 9.0", None, PAGE + "1", 100, "[list][*]Updated mounts.[/list]", "")
        change = "Mounts now automatically unlock for all mounted characters—no skill points necessary!"
        new = replace(original, gid="2", title="Patch 10.0", timestamp=200, content=f"[list][*]{change}[/list]")

        def update(*posts):
            fetch.return_value = posts
            with Session(engine) as db:
                sync_patch_notes.sync(db, self.folder, game=WARHAMMER, scheduled=True)

        def live():
            with Session(engine) as db:
                return store.current_answerer(db, self.folder, WARHAMMER)

        update(original, replace(new, gid="beta", title="Patch 10.0 Beta"))
        before = live()
        self.assertEqual(before.latest["main"].version, "9.0")
        self.assertNotEqual(assess(before, "坐骑需要消耗技能点解锁").status, "outdated")
        # Try a previously unseen passage so this transaction has new work to encode.
        new = replace(new, content=new.content + "\n[list][*]Fixed a new issue with cavalry.[/list]")
        with patch.object(self.embedder, "encode", side_effect=RuntimeError("failed")), self.assertRaises(RuntimeError):
            update(original, new)
        self.assertIs(live(), before)
        update(original, new)
        after = live()
        self.assertEqual(after.latest["main"].version, "10.0")
        self.assertEqual(after.index.mode, "hybrid")
        self.assertEqual(assess(after, "坐骑需要消耗技能点解锁").status, "outdated")

    def test_cached_workshop_item_cannot_confirm_compatibility_and_body_replaces_intro(self):
        items = entries()
        source_store.save(self.folder, items, self.embedder)
        body = replace(items[2], key="body:steam:2", title="Combat", passages=["An actual chapter."])
        with patch.object(sources, "fetch_community", return_value=items[:3]), \
                patch.object(sources, "fetch_guides", return_value=[body]), \
                patch.object(sources, "fetch_mods", side_effect=lambda previous: [previous["mod:3"]]), \
                patch.object(sources, "local_embedder", return_value=self.embedder):
            self.assertIn("workshop", sources.refresh(self.folder))
        new = source_store.current(self.folder)
        self.assertIn(body.key, new.sources)
        self.assertNotIn("guide:2", new.sources)
        self.assertTrue(new.sources["mod:3"].stale)
        self.assertEqual(api._mod_verdict(new.sources["mod:3"], None, "9.0.6").status, "unknown")

    def test_api_reading_filters_out_summaries_and_checks_each_passage(self):
        settings = SimpleNamespace(warhammer_rag=False, model_dir=self.folder)
        self.enterContext(patch.object(api, "current_answerer", return_value=archive()))
        self.enterContext(patch.object(api, "get_settings", return_value=settings))
        self.enterContext(patch.dict(app.dependency_overrides, {get_db: lambda: Mock(info={})}))
        client = self.enterContext(TestClient(app))
        source_store.save(self.folder, entries(), self.embedder)
        status = client.get(BASE).json()
        self.assertEqual((status["guideBodies"], status["guidePassages"]), (1, 10))
        result = client.post(BASE + "/search", json={"kind": "guide", "bodiesOnly": True}).json()
        self.assertEqual(result["total"], 1)
        body = {"key": result["results"][0]["key"]}
        page = client.post(BASE + "/read", json=body).json()
        self.assertEqual((page["total"], len(page["results"])), (10, 8))
        self.assertEqual(page["results"][0]["status"], "outdated")
        self.assertEqual(page["results"][0]["evidence"][0]["version"], "1.2.0")
        second = client.post(BASE + "/read", json=body | {"offset": 8}).json()
        self.assertEqual(len(second["results"]), 2)
        self.assertEqual(second["results"][0]["excerpt"], "Next advice 7.")
        for key in ("guide:2", "mod:3", "https://example.org"):
            self.assertEqual(client.post(BASE + "/read", json={"key": key}).status_code, 404)
        self.assertEqual(client.post(BASE + "/read", json=body | {"offset": -1}).status_code, 422)
