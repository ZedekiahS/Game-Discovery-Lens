"""Profile-driven official releases use the same citation and local generation contract."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.api import patch_notes
from app.db.database import get_db
from app.main import app
from app.scripts import sync_patch_notes
from app.services.patch_notes import writer
from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.index import PatchIndex, SourcePost
from app.services.patch_notes.steam import Announcement, SteamError
from app.services.patch_notes.store import GAMES

FACTORIO = 427520
STARDEW = 413150
PIPE = "Added a button for flushing fluids to the pipe GUI."
ROE = "Legendary fish ponds give roe more frequently."


def archive(app_id, rows):
    sources = [SourcePost(str(i), title, None, f"https://example.org/{app_id}/{i}", i * 86400, body, "")
               for i, (title, body) in enumerate(rows, 1)]
    return Answerer(PatchIndex(sources, GAMES[app_id].manual(), app_id=app_id))


class ProfileReleaseTests(unittest.TestCase):
    def test_profile_release_filter_and_branch_are_applied_before_ranking(self):
        index = archive(FACTORIO, [
            ("Friday Facts #123 - 2.1 Stable", "[list][*]A future blueprint change.[/list]"),
            ("Factorio 2.1.25 released as stable", f"[h1]Features[/h1][list][*]{PIPE}[*]Fixed the GUI.[/list]"),
            ("Version 2.1.28 set as stable", "[list][*]Fixed a blueprint crash. https://example.org/123[/list]"),
            ("Version 2.2 released as experimental", "[list][*]Changed blueprint placement.[/list]"),
        ])
        self.assertEqual(len(index.index.posts), 3)
        self.assertEqual(index.answer("2.1.25 管道界面增加了什么功能？").items[0].text, PIPE)
        for query in ("异星工厂最新版本", "2.1.28 蓝图", "latest stable patch"):
            with self.subTest(query=query):
                item, = index.answer(query).items
                self.assertEqual((item.branch, item.version, item.text), ("main", "v2.1.28", "Fixed a blueprint crash."))
        for query in ("最新测试版", "2.2 experimental", "2.2实验版"):
            item, = index.answer(query).items
            self.assertEqual(item.branch, "beta")
            self.assertIsNone(item.shipped_version)
        for query in ("1.6.15 鱼塘", "2.2 正式版", "Which mod is best?"):
            self.assertEqual(index.answer(query).status, "not_found")

    def test_stardew_markdown_lists_duplicates_and_same_version_hotfix(self):
        entry = ("Stardew Valley 1.6.15 Patch now available", f"## Balance changes\n* {ROE}")
        index = archive(STARDEW, [
            ("v1.11", "-Old numbering scheme."),
            ("1.6 Release Date Announced!", "-Upcoming news."),
            ("1.6.9 Update Now Available", "### Changes\n* Added legendary fish to fish ponds."),
            entry, entry,
            ("1.6.15 hotfix 1", "-Fixed the crop counter."),
            ("A Sneak Peek into the upcoming 1.7 update", "-Upcoming news."),
        ])
        self.assertEqual(len(index.index.posts), 3)
        self.assertEqual(index.latest["main"].version, "1.6.15")
        self.assertEqual(len(index.answer("1.6.15").items), 2)
        for query in ("1.6.15 传奇鱼塘的鱼籽有什么变化？", "What changed for legendary fish pond roe in 1.6.15?"):
            with self.subTest(query=query):
                item = index.answer(query).items[0]
                self.assertEqual((item.text, item.url), (ROE, f"https://example.org/{STARDEW}/4"))
        self.assertEqual(index.answer("星露谷物语 2.1.28 管道界面").items, [])

    def test_bad_feed_does_not_overwrite_existing_data(self):
        db = Mock()
        for title, body in (("Version 2.2 released as experimental", "A test build."),
                            ("Version 2.1.28 set as stable", "")):
            item = Announcement("1", title, None, "https://example.org", 1, body, "")
            with patch.object(sync_patch_notes, "fetch_announcements", return_value=[item]):
                with self.assertRaises(SteamError):
                    sync_patch_notes.sync(db, "", game=GAMES[FACTORIO], vectors=False)
        self.assertEqual(db.mock_calls, [])

    def test_summary_uses_selected_archive_and_canonical_evidence(self):
        db = Mock(info={"release_turn": Mock()})
        settings = SimpleNamespace(model_dir="", warhammer_rag=True, warhammer_model="local-model",
                                   deepseek_base_url="http://localhost:11434/v1", deepseek_api_key="local",
                                   ai_timeout_seconds=12, ai_enabled=False)
        saved = archive(STARDEW, [("1.6.15 Update", f"* {ROE}")])
        self.enterContext(patch.dict(app.dependency_overrides, {get_db: lambda: db}))
        self.enterContext(patch.object(patch_notes, "get_settings", return_value=settings))
        current = self.enterContext(patch.object(patch_notes, "current_answerer", return_value=saved))
        response = {"source": 1, "quote": ROE, "text": "传奇鱼塘更频繁地产出鱼籽。"}
        model = self.enterContext(patch.object(writer, "request_json", return_value=response))
        client = self.enterContext(TestClient(app))
        url = "/api/patch-notes"
        status = client.get(url, params={"appId": STARDEW}).json()
        self.assertTrue(status["summaries"])
        self.assertEqual(status["game"]["en"], "Stardew Valley")
        self.assertEqual(current.call_args.args[2], GAMES[STARDEW])
        query = {"appId": STARDEW, "question": "1.6.15 鱼籽"}
        answer = client.post(url + "/ask", json=query).json()
        model.assert_not_called()
        summary = client.post(url + "/summary", json=query).json()
        self.assertEqual(summary["sources"], [answer["answerId"]])
        self.assertIn(ROE, model.call_args.args[1])
        self.assertEqual(model.call_args.kwargs["model"], "local-model")
        self.assertIn("v1.6.15 正式版", summary["text"])
