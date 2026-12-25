"""Importing, storing and asking over HTTP, against an isolated PostgreSQL schema."""
from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from app.db.database import get_db
from app.db.models import PatchPost, PatchVector
from app.main import app
from app.scripts.sync_patch_notes import sync
from app.services.patch_notes import steam, store
from tests.patch_notes_fixture import ANNOUNCEMENTS, MANUAL, HashEmbedder

BACKEND = Path(__file__).resolve().parents[1]
FAN_DANCE = {"question": "扇舞什么时候被削弱的？"}


class PatchNotesPostgresTests(unittest.TestCase):
    def setUp(self) -> None:
        database_url = os.getenv("GDL_TEST_DATABASE_URL")
        if not database_url:
            self.skipTest("Set GDL_TEST_DATABASE_URL to run PostgreSQL integration tests")
        url = make_url(database_url)
        if url.host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Patch notes integration tests require a local database")
        schema = f"gdl_patch_notes_test_{uuid4().hex}"
        admin = create_engine(url)
        self.addCleanup(admin.dispose)
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema))

        def drop() -> None:
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))

        self.addCleanup(drop)
        self.engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
        self.addCleanup(self.engine.dispose)
        PatchPost.__table__.create(self.engine)
        PatchVector.__table__.create(self.engine)
        self.sessions = sessionmaker(bind=self.engine)

        def test_db():
            with self.sessions() as db:
                yield db

        overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = test_db
        self.addCleanup(lambda: (app.dependency_overrides.clear(), app.dependency_overrides.update(overrides)))
        embedder = HashEmbedder()
        for target, value in (
            ("app.services.patch_notes.store.Manual.load", lambda path: MANUAL),
            ("app.services.patch_notes.store.local_embedder", lambda model_dir: embedder),
            ("app.scripts.sync_patch_notes.LocalEmbedder", lambda model_dir, download: embedder),
        ):
            replacement = patch(target, value)
            replacement.start()
            self.addCleanup(replacement.stop)
        self.client = TestClient(app)

    def sync(self, announcements=ANNOUNCEMENTS, **options) -> None:
        with (
            self.sessions() as db, patch("builtins.print"),
            patch("app.scripts.sync_patch_notes.fetch_announcements", return_value=announcements),
        ):
            sync(db, "unused", **options)

    def test_before_the_first_import_the_page_can_say_so(self):
        body = self.client.get("/api/patch-notes").json()
        self.assertEqual((body["patches"], body["changes"], body["searchMode"]), (0, 0, None))
        for path in ("ask", "summary"):
            self.assertEqual(self.client.post(f"/api/patch-notes/{path}", json=FAN_DANCE).status_code, 503)

    def test_import_status_and_question(self):
        self.sync()
        status = self.client.get("/api/patch-notes").json()
        self.assertEqual((status["patches"], status["changes"], status["searchMode"]), (3, 6, "hybrid"))
        self.assertEqual(status["main"], {"version": "v0.102.0", "date": "2026-04-10"})
        self.assertEqual(status["beta"], {"version": "v0.103.0", "date": "2026-04-20"})
        answer = self.client.post("/api/patch-notes/ask", json=FAN_DANCE).json()
        self.assertEqual(answer["status"], "answered")
        self.assertIn("v0.103.0", answer["headline"]["en"])
        (told,) = [item for item in answer["items"] if item["id"] == answer["answerId"]]
        self.assertEqual(told["textZh"], "削弱卡牌扇舞：伤害由 12(15) 降低至 10(13)")
        # No provider is configured, so there is no summary and nothing was sent anywhere.
        self.assertEqual(self.client.post("/api/patch-notes/summary", json=FAN_DANCE).json(), {"text": None, "sources": []})

    def test_a_new_patch_is_used_without_a_restart(self):
        self.sync(ANNOUNCEMENTS[:3])
        self.assertEqual(self.client.post("/api/patch-notes/ask", json=FAN_DANCE).json()["status"], "not_found")
        self.sync()
        self.assertEqual(self.client.post("/api/patch-notes/ask", json=FAN_DANCE).json()["status"], "answered")

    def test_keyword_search_works_without_the_model(self):
        self.sync(vectors=False)
        self.assertEqual(self.client.get("/api/patch-notes").json()["searchMode"], "keyword")
        self.assertEqual(self.client.post("/api/patch-notes/ask", json=FAN_DANCE).json()["status"], "answered")

    def test_importing_again_changes_nothing(self):
        self.sync()
        with self.sessions() as db:
            before = db.execute(select(PatchPost.gid, PatchPost.fetched_at).order_by(PatchPost.gid)).all()
            vectors = db.scalar(select(func.count()).select_from(PatchVector))
        self.sync()
        with self.sessions() as db:
            self.assertEqual(db.execute(select(PatchPost.gid, PatchPost.fetched_at).order_by(PatchPost.gid)).all(), before)
            self.assertEqual(db.scalar(select(func.count()).select_from(PatchVector)), vectors)

    def test_an_edited_post_keeps_its_earlier_wording_and_drops_old_vectors(self):
        self.sync()
        edited = replace(ANNOUNCEMENTS[3], content=ANNOUNCEMENTS[3].content.replace("10(13)", "11(14)"))
        self.sync([*ANNOUNCEMENTS[:3], edited])
        with self.sessions() as db:
            post = db.get(PatchPost, "4")
            self.assertIn("11(14)", post.content)
            self.assertEqual([r["content"] for r in post.revisions], [ANNOUNCEMENTS[3].content])
            stored = set(db.scalars(select(PatchVector.text_hash)))
            self.assertEqual(stored, {store.text_hash(t) for t in store.load_index(db).passages})

    def test_a_failing_translation_endpoint_does_not_erase_the_chinese_text(self):
        with self.sessions() as db:
            store.save_posts(db, store.GAME.app_id, ANNOUNCEMENTS)
            english = [replace(a, title_zh=None, content_zh="", url="https://other.test") for a in ANNOUNCEMENTS]
            saved = store.save_posts(db, store.GAME.app_id, english, now=datetime(2027, 1, 1, tzinfo=UTC))
            self.assertEqual((saved.added, saved.edited), ([], []))
            self.assertEqual(db.get(PatchPost, "4").content_zh, ANNOUNCEMENTS[3].content_zh)

    def test_invalid_questions_are_client_errors(self):
        for body in ({"question": ""}, {"question": "   "}, {"question": "问" * 201}, {}, {"question": "x", "language": "fr"}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post("/api/patch-notes/ask", json=body).status_code, 422)

    def test_migration_matches_the_models_and_can_be_undone(self):
        config = Config()
        config.set_main_option("script_location", str(BACKEND / "alembic"))
        columns = lambda: {  # noqa: E731
            table: {c["name"]: (str(c["type"]), c["nullable"]) for c in inspect(self.engine).get_columns(table)}
            for table in ("patch_posts", "patch_vectors")
        }
        expected = columns()
        PatchPost.__table__.drop(self.engine)
        PatchVector.__table__.drop(self.engine)
        url = self.engine.url.update_query_dict({"options": f"-csearch_path={self.schema_of(self.engine)}"})
        # Alembic reads the address through configparser, where a percent sign is special.
        address = url.render_as_string(hide_password=False).replace("%", "%%")
        with patch("app.config.get_settings", return_value=SimpleNamespace(database_url=address)):
            command.upgrade(config, "0007_patch_notes")
            self.assertEqual(columns(), expected)
            command.downgrade(config, "0006_preference_version")
        self.assertNotIn("patch_posts", inspect(self.engine).get_table_names())

    @staticmethod
    def schema_of(engine) -> str:
        with engine.connect() as connection:
            return connection.scalar(select(func.current_schema()))


class SteamTests(unittest.TestCase):
    news = {"appnews": {"newsitems": [
        {"gid": "9", "title": "Beta Patch Notes - v0.1.0", "url": "https://news.test/9", "date": 1000, "contents": "Hi", "feedname": steam.OFFICIAL_FEED},
        {"gid": "8", "title": "A magazine article", "url": "https://news.test/8", "date": 900, "contents": "No", "feedname": "magazine"},
    ]}}

    @staticmethod
    def event(language: int, title: str, body: str) -> dict:
        return {"events": [{"gid": "77", "rtime32_start_time": 1060, "announcement_body": {"language": language, "headline": title, "body": body}}]}

    def fetch(self, *replies):
        with patch.object(steam, "get_json", side_effect=replies):
            return steam.fetch_announcements(1)

    def test_only_official_posts_with_their_translation_and_store_link(self):
        (post,) = self.fetch(self.news, self.event(0, "Beta Patch Notes - v0.1.0", "Hi"), self.event(6, "测试版 v0.1.0", "你好"))
        self.assertEqual((post.title_zh, post.content_zh), ("测试版 v0.1.0", "你好"))
        self.assertEqual(post.url, "https://store.steampowered.com/news/app/1/view/77")

    def test_untranslated_posts_are_not_mistaken_for_chinese(self):
        english = self.event(0, "Beta Patch Notes - v0.1.0", "Hi")
        (post,) = self.fetch(self.news, english, english)
        self.assertEqual((post.title_zh, post.content_zh), (None, ""))

    def test_english_is_imported_when_translations_fail(self):
        with self.assertLogs(steam.logger, "WARNING"):
            (post,) = self.fetch(self.news, steam.SteamError("down"))
        self.assertEqual((post.url, post.content), ("https://news.test/9", "Hi"))

    def test_a_failed_news_request_is_an_error(self):
        with patch("app.services.patch_notes.steam.urllib.request.urlopen", side_effect=ConnectionResetError):
            with self.assertRaises(steam.SteamError):
                steam.fetch_announcements(1)
