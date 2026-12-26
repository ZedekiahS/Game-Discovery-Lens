"""Integration boundaries for game-scoped knowledge, retrieval, generation and schedules."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.api import warhammer_sources as api
from app.db.database import get_db
from app.main import app
from app.scripts import watch_warhammer as watch
from app.services.patch_notes import source_store, source_writer, sync_state
from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.index import PatchIndex, SourcePost
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.store import GAMES
from tests.patch_notes_fixture import HashEmbedder

BASE = "/api/patch-notes/sources"
FACTORY, FARM = 427520, 413150


def archive(app_id):
    title, change = {
        FACTORY: ("Version 2.1.28 set as stable", "Fixed a bug while importing a blueprint."),
        FARM: ("Stardew Valley 1.6.15 Patch now available", "Legendary fish ponds now produce roe much more often."),
    }[app_id]
    post = SourcePost("1", title, None, f"https://store.steampowered.com/news/app/{app_id}/view/1",
                      1740000000, f"[list][*]{change}[/list]", "")
    return Answerer(PatchIndex([post], GAMES[app_id].manual(), app_id=app_id))


def articles(app_id):
    name, alias = {FACTORY: ("Transport belt", "传送带"), FARM: ("Quality sprinkler", "优质洒水器")}[app_id]
    url = "https://" + PROFILES[app_id].domains[0] + "/Article"
    return [
        Source("wiki", "wiki:shared", name, url, "Wiki", "", [f"{name} article."], aliases=[alias]),
        Source("guide", "body:shared", name, url, "Author", "", [f"{name} guide."], aliases=[alias]),
    ]


class KnowledgeBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(TemporaryDirectory())
        settings = SimpleNamespace(model_dir=self.folder, warhammer_rag=True, deepseek_api_key="ollama",
                                   deepseek_base_url="http://127.0.0.1:11434/v1", warhammer_model="local")
        self.enterContext(patch.object(api, "get_settings", return_value=settings))
        self.enterContext(patch.dict(app.dependency_overrides, {get_db: lambda: Mock(info={})}))
        self.enterContext(patch.object(api, "current_answerer", side_effect=lambda d, m, g: archive(g.app_id)))
        self.enterContext(patch.object(source_store, "local_embedder", return_value=HashEmbedder()))
        for game in (FACTORY, FARM):
            source_store.save(self.folder, articles(game), HashEmbedder(), app_id=game)
        self.client = self.enterContext(TestClient(app))

    def test_same_key_resolves_only_in_the_selected_archive(self):
        for game, current, word in ((FACTORY, "2.1.28", "Transport belt"), (FARM, "1.6.15", "Quality sprinkler")):
            status = self.client.get(BASE, params={"appId": game}).json()
            self.assertEqual(status["current"], current)
            self.assertEqual(status["counts"], {"wiki": 1, "guide": 1, "mod": 0})
            read = self.client.post(BASE + "/read", json={"appId": game, "key": "body:shared"}).json()
            self.assertEqual(read["results"][0]["excerpt"], f"{word} guide.")
            body = {"appId": game, "kind": "wiki", "query": word}
            result = self.client.post(BASE + "/search", json=body).json()
            self.assertEqual(result["results"][0]["title"], word)
            self.assertFalse(result["results"][0]["requirements"])
        self.assertIsNone(source_store.current(self.folder))

    def test_rejects_unavailable_categories_foreign_domains_and_swapped_snapshots(self):
        for data in ({"appId": 42, "kind": "guide"}, {"appId": FARM, "kind": "mod"},
                     {"appId": str(FACTORY), "kind": "wiki"}):
            self.assertEqual(self.client.post(BASE + "/search", json=data).status_code, 422)
        self.assertEqual(self.client.get(BASE, params={"appId": 42}).status_code, 422)
        self.assertEqual(self.client.get(BASE + "/mods").status_code, 404)
        with self.assertRaises(ValueError):
            source_store.save(self.folder, articles(FACTORY), None, app_id=FARM)
        folder = Path(self.folder)
        (folder / f"community-{FACTORY}.npz").replace(folder / f"community-{FARM}.npz")
        with self.assertRaisesRegex(ValueError, "different game"):
            source_store.current(self.folder, app_id=FARM)

    def test_only_selected_fresh_passages_reach_the_local_model(self):
        params = {"appId": FARM, "kind": "guide", "language": "zh", "query": "优质洒水器"}
        with patch.object(source_writer, "request_json", return_value={"source": 1, "text": "优质洒水器指南。"}) as model:
            reply = self.client.post(BASE + "/summary", json=params).json()
            self.assertEqual(reply["quote"], "Quality sprinkler guide.")
            self.assertNotIn("Transport belt", model.call_args.args[1])
            rows = articles(FARM)
            rows[1] = replace(rows[1], stale=True)
            source_store.save(self.folder, rows, None, app_id=FARM)
            self.assertIsNone(self.client.post(BASE + "/summary", json=params).json()["text"])
            model.assert_called_once()

    def test_newer_mention_is_not_proof_of_obsolescence(self):
        for app_id, old, new, term in ((FACTORY, "2.1.1", "2.1.28", "蓝图"), (FARM, "1.6.9", "1.6.15", "鱼塘")):
            body = {"appId": app_id, "text": term, "version": old}
            result = self.client.post(BASE + "/check", json=body).json()
            self.assertEqual(result["status"], "changed")
            self.assertIn(str(app_id), result["evidence"][0]["url"])
            for version, expected in ((new, "current"), ("99.0", "unknown")):
                res = self.client.post(BASE + "/check", json=body | {"version": version})
                self.assertEqual(res.json()["status"], expected)
            unrelated = self.client.post(BASE + "/check", json=body | {"text": "坐骑需要消耗技能点解锁"})
            self.assertEqual(unrelated.json()["status"], "unknown")

    def test_job_failure_does_not_poison_another_game_or_reschedule_successes(self):
        self.enterContext(patch.object(watch, "SessionLocal"))
        self.enterContext(patch.object(watch.time, "time", return_value=200000))
        sync = self.enterContext(patch.object(watch, "sync"))
        refresh = self.enterContext(patch.object(watch, "refresh_sources", side_effect=[TimeoutError(), []]))
        with self.assertLogs(watch.logger, level="ERROR"):
            watch.check_due(self.folder, GAMES[FACTORY])
        watch.check_due(self.folder, GAMES[FARM])
        watch.check_due(self.folder, GAMES[FACTORY])
        self.assertEqual(sync.call_count, 2)
        self.assertEqual(refresh.call_count, 2)
        self.assertEqual(sync_state.status(self.folder, FACTORY)["community"]["next"], 203600)
        self.assertEqual(sync_state.status(self.folder, FARM)["community"]["next"], 286400)
        self.assertIsNone(sync_state.status(self.folder)["official"])
