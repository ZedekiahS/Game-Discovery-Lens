"""Run the real API with migrated, isolated PostgreSQL data for browser tests."""
from pathlib import Path
from uuid import uuid4
import os
import secrets
import subprocess
import sys

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema


def main() -> None:
    database_url = os.environ.get("GDL_E2E_DATABASE_URL")
    if not database_url:
        raise SystemExit("Set GDL_E2E_DATABASE_URL to a local test PostgreSQL database.")
    url = make_url(database_url)
    if url.drivername != "postgresql+psycopg" or url.host not in {"localhost", "127.0.0.1", "::1"} or url.query:
        raise SystemExit("Browser tests require a local postgresql+psycopg URL without query parameters.")
    schema = f"gdl_e2e_{uuid4().hex}"
    admin = create_engine(database_url)
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    os.environ.update({
        "GDL_DATABASE_URL": database_url,
        # The vector type lives in public.
        "PGOPTIONS": f"-csearch_path={schema},public",
        "GDL_AI_ENABLED": "false",
        "GDL_AI_PROVIDER": "rules",
        "GDL_REVIEW_REASONS_PROVIDER": "off",
        "GDL_WARHAMMER_RAG": "false",
        "GDL_AUTH_SECRET": secrets.token_urlsafe(32),
        "GDL_CORS_ORIGINS": "http://127.0.0.1:4191",
    })
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       cwd=Path(__file__).resolve().parents[1], check=True)
        tables = inspect(admin).get_table_names(schema=schema)
        if not {"alembic_version", "games", "patch_posts", "review_sentences", "review_imports"}.issubset(tables):
            raise RuntimeError("Refusing to seed outside the isolated browser test schema")
        from app.db.database import SessionLocal, engine
        from app.scripts.seed import seed_games
        from app.services.patch_notes.store import GAME, save_posts
        from tests.patch_notes_fixture import ANNOUNCEMENTS, HashEmbedder
        from tests.review_fixture import save_reviews
        import app.api.review_search
        with SessionLocal() as db:
            seed_games(db)
            save_posts(db, GAME.app_id, ANNOUNCEMENTS)
            save_reviews(db)
        # The real model is a large download, so the browser tests match words instead of meaning.
        app.api.review_search.review_embedder = lambda model_dir: HashEmbedder()
        print(f"Isolated browser schema: {schema}", flush=True)
        # Optional local acceptance clock: exercise real token expiry without waiting 12 hours.
        control = os.getenv("GDL_E2E_CONTROL")
        if control:
            import time
            from types import SimpleNamespace
            from app.services import auth
            def auth_time():
                mode = Path(control).read_text(encoding="utf-8").strip() if Path(control).exists() else "online"
                return time.time() + (86400 if mode == "expire" else 0)
            auth.time = SimpleNamespace(time=auth_time)
        import uvicorn
        try:
            uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.getenv("GDL_E2E_PORT", "8011")))
        finally:
            engine.dispose()
    finally:
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


if __name__ == "__main__":
    main()
