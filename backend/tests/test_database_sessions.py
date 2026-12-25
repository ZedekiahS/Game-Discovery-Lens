"""More requests at once than there are database connections, against PostgreSQL."""
from __future__ import annotations

import asyncio
from collections import Counter
import os
import unittest
from unittest.mock import patch

from anyio.to_thread import current_default_thread_limiter
from fastapi import Depends, FastAPI
import httpx
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.db import database

CONNECTIONS = 2
THREADS = 4
REQUESTS = 60

app = FastAPI()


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

    def test_without_turns_the_same_burst_fails(self) -> None:
        """Guards the test above: it has to reproduce the problem that the turns solve."""
        self.assertIn(500, self.answers(REQUESTS))


if __name__ == "__main__":
    unittest.main()
