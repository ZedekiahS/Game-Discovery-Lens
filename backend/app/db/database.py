import asyncio
from collections.abc import AsyncGenerator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

CONNECTIONS = 15


class Base(DeclarativeBase):
    pass


# All of them stay open: opening one costs more than most queries.
engine = create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=CONNECTIONS, max_overflow=0)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
_turns = asyncio.Semaphore(CONNECTIONS)


async def get_db() -> AsyncGenerator[Session, None]:
    """One session per request, for no more requests at a time than there are connections.

    The others wait here, on the event loop. If they waited for a connection in their worker threads, they
    could take every thread, and the requests that hold the connections need one to finish and give them back.
    """
    async with _turns:
        with SessionLocal() as db:
            yield db
