"""One independent Docker worker for scheduled official and community imports."""
import logging
import time

from app.config import get_settings
from app.db.database import SessionLocal
from app.scripts.sync_knowledge import refresh_sources
from app.scripts.sync_patch_notes import sync
from app.scripts.sync_warhammer_sources import refresh
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.store import GAMES, WARHAMMER, PatchGame
from app.services.patch_notes.sync_state import PERIODS, read_state, write_state

logger = logging.getLogger(__name__)


def check_due(directory: str, game: PatchGame = WARHAMMER) -> None:
    state = read_state(directory, game.app_id)
    for job, interval in PERIODS.items():
        last = state.get(job, {})
        now = int(time.time())
        if now < last.get("next", 0):
            continue
        entry = {"lastSuccess": last.get("lastSuccess"), "running": True}
        state.update({job: entry, "watch": True, "heartbeat": now})
        write_state(directory, state, game.app_id)
        try:
            if job == "official":
                with SessionLocal() as db:
                    sync(db, directory, game=game, include_details=game == WARHAMMER, scheduled=True)
            else:
                state["warnings"] = refresh(directory) if game == WARHAMMER else refresh_sources(directory, game)
            entry.update(lastSuccess=int(time.time()), failed=False)
        except Exception:
            # A failed source must not stop the other import or kill the worker.
            # Detailed errors stay in Docker logs, never in the public API.
            logger.exception("%s %s refresh failed. Will retry in one hour.", game.name, job)
            entry["failed"] = True
        done = int(time.time())
        entry.update(running=False, next=done + (3600 if entry["failed"] else interval))
        state["heartbeat"] = done
        write_state(directory, state, game.app_id)
    if int(time.time()) - state.get("heartbeat", 0) >= 300:
        state.update(heartbeat=int(time.time()), watch=True)
        write_state(directory, state, game.app_id)


def main() -> None:
    directory = get_settings().model_dir
    games = [WARHAMMER, *(GAMES[app_id] for app_id in PROFILES)]
    while True:
        for game in games:
            check_due(directory, game)
        time.sleep(60)


if __name__ == "__main__":
    main()
