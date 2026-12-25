"""Searching reviews with any sentence: ranking on its own, then everything against pgvector."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg.errors import DiskFull
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from app.db.database import get_db
from app.db.models import ReviewImport, ReviewSentence
from app.main import app
from app.scripts import sync_reviews
from app.services.reviews import steam, store
from app.services.reviews.search import QUOTES, quotes, rank
from app.services.reviews.store import Match
from tests.patch_notes_fixture import HashEmbedder
from tests.review_fixture import SENTENCES, STARDEW, SUBNAUTICA, TERRARIA, save_reviews

BACKEND = Path(__file__).resolve().parents[1]


def match(app_id: int, similarity: float, review_id: int = 1, sentence: str = "A sentence.") -> Match:
    return Match(app_id, review_id, True, sentence, similarity)


class RankingTests(unittest.TestCase):
    def test_several_close_sentences_beat_one_and_many_distant_ones_do_not(self) -> None:
        close = [match(1, 0.8), match(1, 0.7), match(2, 0.9)]
        middling = [match(3, 0.51) for _ in range(20)] + [match(4, 0.5)]
        self.assertEqual([game.app_id for game in rank([*middling, *close])], [1, 2, 3, 4])

    def test_nothing_is_better_than_something_unrelated(self) -> None:
        self.assertEqual(rank([match(1, 0.44), match(1, 0.3)]), [])
        self.assertEqual(rank([]), [])

    def test_quotes_are_closest_first_one_per_review_and_presentable(self) -> None:
        found = quotes([
            match(1, 0.9, 1, " - First\n one "), match(1, 0.8, 1, "Same review."), match(1, 0.7, 2, "This shit rules."),
            match(1, 0.6, 3, "x" * 300), *(match(1, 0.5, review, f"Review {review}.") for review in range(4, 9)),
        ])
        self.assertEqual([quote["text"] for quote in found], ["First one", "Review 4.", "Review 5."])
        self.assertEqual(len(found), QUOTES)


class SteamReviewTests(unittest.TestCase):
    def test_pages_are_joined_without_the_reviewer(self) -> None:
        review = {"recommendationid": "1", "review": "Good", "voted_up": True, "author": {"steamid": "secret"}}
        pages = [{"reviews": [review], "cursor": "a"}, {"reviews": [review, {**review, "recommendationid": "2"}], "cursor": "a"}]
        with patch.object(steam, "call", side_effect=pages) as call:
            found = steam.fetch_reviews(5, pages=4, pause=0)
        self.assertEqual([entry["recommendationid"] for entry in found], ["1", "2"])
        self.assertNotIn("author", found[0])
        self.assertEqual(call.call_count, 2)


class ReviewSearchPostgresTests(unittest.TestCase):
    def setUp(self) -> None:
        database_url = os.getenv("GDL_TEST_DATABASE_URL")
        if not database_url:
            self.skipTest("Set GDL_TEST_DATABASE_URL to run PostgreSQL integration tests")
        url = make_url(database_url)
        if url.drivername != "postgresql+psycopg" or url.host not in {"localhost", "127.0.0.1", "::1"} or url.query:
            raise ValueError("Review search tests require a local postgresql+psycopg URL without query parameters")
        self.schema = f"gdl_reviews_test_{uuid4().hex}"
        admin = create_engine(url)
        self.addCleanup(admin.dispose)
        with admin.begin() as connection:
            connection.execute(CreateSchema(self.schema))

        def drop() -> None:
            with admin.begin() as connection:
                connection.execute(DropSchema(self.schema, cascade=True))

        self.addCleanup(drop)
        self.url = url.update_query_dict({"options": f"-csearch_path={self.schema},public"})
        self.engine = create_engine(self.url)
        self.addCleanup(self.engine.dispose)
        self.migrate("upgrade", "0008_review_sentences")
        tables = inspect(self.engine).get_table_names(schema=self.schema)
        self.assertTrue({"alembic_version", "review_imports", "review_sentences"}.issubset(tables))
        self.sessions = sessionmaker(bind=self.engine)

        def test_db():
            with self.sessions() as db:
                yield db

        overrides = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = test_db
        self.addCleanup(lambda: (app.dependency_overrides.clear(), app.dependency_overrides.update(overrides)))
        model = patch("app.api.review_search.review_embedder", lambda model_dir: HashEmbedder())
        model.start()
        self.addCleanup(model.stop)
        self.client = TestClient(app)

    def migrate(self, direction: str, revision: str, url=None) -> None:
        config = Config()
        config.set_main_option("script_location", str(BACKEND / "alembic"))
        # Alembic reads the address through configparser, where a percent sign is special.
        address = (url or self.url).render_as_string(hide_password=False).replace("%", "%%")
        with patch("app.config.get_settings", return_value=SimpleNamespace(database_url=address)):
            getattr(command, direction)(config, revision)

    def ask(self, query: str) -> dict:
        response = self.client.post("/api/review-search", json={"query": query})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_an_existing_version_table_later_in_the_path_is_not_reused(self) -> None:
        other = f"gdl_isolation_{uuid4().hex}"
        with self.engine.begin() as connection:
            connection.execute(CreateSchema(other))
        try:
            url = self.url.update_query_dict({"options": f"-csearch_path={other},{self.schema},public"})
            self.migrate("upgrade", "0008_review_sentences", url)
            tables = inspect(self.engine).get_table_names(schema=other)
            self.assertIn("alembic_version", tables)
            self.assertIn("review_sentences", tables)
        finally:
            with self.engine.begin() as connection:
                connection.execute(DropSchema(other, cascade=True))

    def test_games_come_with_the_sentences_that_match(self) -> None:
        with self.sessions() as db:
            save_reviews(db)
        for indexed in (False, True):
            with self.subTest(indexed=indexed):
                if indexed:
                    store.build_index(self.engine, 0)
                answer = self.ask("quiet fishing after work")
                self.assertEqual([game["appId"] for game in answer["results"]], [STARDEW])
                stardew = answer["results"][0]
                self.assertEqual((stardew["name"], stardew["nameZh"], stardew["mentions"]), ("Stardew Valley", "星露谷物语", 2))
                self.assertEqual(stardew["quotes"], [
                    {"text": "Quiet fishing after work is the most relaxing thing here.", "positive": True},
                    {"text": "The fishing after work gets boring.", "positive": False},
                ])
        self.assertEqual(answer["source"], {
            "provider": "Steam", "language": "en", "games": 3, "reviews": 5, "sentences": 6, "fetchedOn": "2026-12-25"})

    def test_before_the_import_or_without_the_model_the_page_can_say_so(self) -> None:
        nothing = {"ready": False, "results": [], "source": None}
        self.assertEqual(self.ask("fishing"), nothing)
        with self.sessions() as db:
            save_reviews(db)
        with patch("app.api.review_search.review_embedder", return_value=None):
            self.assertEqual(self.ask("fishing"), nothing)
        self.assertEqual(self.ask("   ")["results"], [])
        self.assertEqual(self.client.post("/api/review-search", json={"query": "x" * 501}).status_code, 422)

    def test_loading_a_game_again_replaces_its_sentences(self) -> None:
        with self.sessions() as db:
            save_reviews(db)
            save_reviews(db, {STARDEW: SENTENCES[STARDEW][:1]})
            counts = dict(db.execute(select(ReviewSentence.app_id, func.count()).group_by(ReviewSentence.app_id)).all())
            self.assertEqual(counts, {STARDEW: 1, TERRARIA: 2, SUBNAUTICA: 1})
            self.assertEqual(store.imported_games(db), {STARDEW, TERRARIA, SUBNAUTICA})

    def test_the_index_is_used_and_a_small_shared_memory_is_survived(self) -> None:
        with self.sessions() as db:
            save_reviews(db)
        attempts = []
        run = store.create_index

        def without_shared_memory(connection) -> None:
            workers = connection.scalar(text("SHOW max_parallel_maintenance_workers"))
            attempts.append(workers)
            if workers != "0":
                raise OperationalError("CREATE INDEX", {}, DiskFull("no space left on device"))
            run(connection)

        with patch.object(store, "create_index", without_shared_memory), self.assertLogs(store.logger, "WARNING"):
            store.build_index(self.engine, 2)
        self.assertEqual(attempts, ["2", "0"])
        with self.sessions() as db:
            # The table is tiny, so PostgreSQL would rather read it all.
            db.execute(text("SET LOCAL enable_seqscan = off"))
            vector = str(HashEmbedder().encode(["fishing"])[0].tolist())
            plan = "\n".join(db.scalars(text(
                "EXPLAIN SELECT id FROM review_sentences ORDER BY embedding <#> CAST(:vector AS halfvec(384)) LIMIT 5"), {"vector": vector}))
            self.assertIn(store.INDEX, plan)

    def test_import_reads_saved_reviews_and_can_be_resumed(self) -> None:
        words = "fishing in the quiet river is a lovely way to end a long day of digging and fighting bosses"
        review = {"recommendationid": "7", "review": f"{words}. Stardew Valley is calm and slow and good.", "voted_up": True}
        with TemporaryDirectory() as folder, patch.object(sync_reviews, "embedder", HashEmbedder(), create=True):
            (Path(folder) / f"{STARDEW}.json").write_text(json.dumps([review, {**review, "recommendationid": "8"}]), encoding="utf-8")
            fetched_on, rows, vectors = sync_reviews.prepare(STARDEW, "Stardew Valley", Path(folder))
        self.assertEqual({row["review"] for row in rows}, {"7"})  # the copy is dropped
        # Stored as written, but embedded without the title.
        self.assertEqual(rows[1]["text"], "Stardew Valley is calm and slow and good.")
        self.assertTrue((vectors[1] == HashEmbedder().encode(["this game is calm and slow and good."])[0]).all())
        with self.sessions() as db:
            store.save_game(db, STARDEW, fetched_on, rows, vectors)
            self.assertEqual(db.get(ReviewImport, STARDEW).sentences, 2)

    def test_the_models_match_the_migration_and_it_can_be_undone(self) -> None:
        columns = lambda: {  # noqa: E731
            table: {c["name"]: (str(c["type"]), c["nullable"]) for c in inspect(self.engine).get_columns(table)}
            for table in ("review_imports", "review_sentences")
        }
        migrated = columns()
        with self.engine.begin() as connection:
            connection.execute(text(f"DROP TABLE {self.schema}.review_sentences, {self.schema}.review_imports"))
        ReviewImport.__table__.create(self.engine)
        ReviewSentence.__table__.create(self.engine)
        self.assertEqual(columns(), migrated)
        self.migrate("downgrade", "0007_patch_notes")
        self.assertNotIn("review_sentences", inspect(self.engine).get_table_names(schema=self.schema))
        # At 0007 these tables are intentionally missing. Do not fall through to public.
        with self.sessions() as db:
            db.execute(text(f"SET LOCAL search_path TO {self.schema}"))
            app.dependency_overrides[get_db] = lambda: db
            self.assertFalse(self.ask("fishing")["ready"])


if __name__ == "__main__":
    unittest.main()
