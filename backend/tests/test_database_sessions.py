"""More requests at once than there are database connections, against PostgreSQL."""
from __future__ import annotations

import asyncio
from collections import Counter
import os
import threading
import unittest
from unittest.mock import patch

from anyio.to_thread import current_default_thread_limiter
from fastapi import Depends, FastAPI
import httpx
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.api import patch_notes
from app.db import database

CONNECTIONS = 2
THREADS = 4
REQUESTS = 60

app = FastAPI()
app.include_router(patch_notes.router)


class Answer(BaseModel):
    value: int


@app.get("/", response_model=Answer)
def read(db: Session = Depends(database.get_db)) -> dict:
    return {"value": db.scalar(text("SELECT 1 FROM pg_sleep(0.002)"))}


class DatabaseSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        database_url = os.getenv("GDL_TEST_DATABASE_URL")
        if not database_url:
            self.skipTest("Set GDL_TEST_DATABASE_URL to run PostgreSQL integration tests")
        self.engine = create_engine(database_url, pool_size=CONNECTIONS, max_overflow=0, pool_timeout=0.2)
        self.addCleanup(self.engine.dispose)

    def answers(self, turns: int) -> Counter:
        """The status codes when all requests arrive together."""
        async def send() -> Counter:
            current_default_thread_limiter().total_tokens = THREADS
            transport = httpx.ASGITransport(app, raise_app_exceptions=False)
            with patch.object(database, "SessionLocal", sessionmaker(self.engine)), patch.object(database, "_turns", asyncio.Semaphore(turns)):
                async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                    responses = await asyncio.gather(*(client.get("/") for _ in range(REQUESTS)))
            return Counter(response.status_code for response in responses)

        return asyncio.run(send())

    def test_a_burst_waits_for_its_turn_instead_of_blocking_every_worker_thread(self) -> None:
        self.assertEqual(self.answers(CONNECTIONS), {200: REQUESTS})

    def test_waiting_for_a_summary_does_not_block_other_database_requests(self) -> None:
        async def send() -> None:
            writing, finish = threading.Event(), threading.Event()
            turns = asyncio.BoundedSemaphore(1)

            def write(*args):
                writing.set()
                finish.wait(5)

            with (
                patch.object(database, "SessionLocal", sessionmaker(self.engine)),
                patch.object(database, "_turns", turns),
                patch.object(patch_notes, "imported") as imported,
                patch.object(patch_notes.writer, "write", write),
            ):
                imported.side_effect = lambda db: db.scalar(text("SELECT 1")) and imported.return_value
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    summary = asyncio.create_task(client.post("/patch-notes/summary", json={"question": "What changed?"}))
                    try:
                        self.assertTrue(await asyncio.to_thread(writing.wait, 2))
                        self.assertEqual(self.engine.pool.checkedout(), 0)
                        response = await asyncio.wait_for(client.get("/"), timeout=2)
                        self.assertEqual(response.status_code, 200)
                        self.assertFalse(summary.done())
                    finally:
                        finish.set()
                        self.assertEqual((await summary).status_code, 200)

        asyncio.run(send())

    def test_without_turns_the_same_burst_fails(self) -> None:
        """Guards the test above: it has to reproduce the problem that the turns solve."""
        self.assertIn(500, self.answers(REQUESTS))


if __name__ == "__main__":
    unittest.main()
