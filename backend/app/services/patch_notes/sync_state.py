"""Refresh status shared by the scheduler and the API through the model volume."""
from datetime import UTC, datetime
import json
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.services.patch_notes.warhammer_import import APP_ID as WARHAMMER_ID

FILE = "warhammer-sync.json"
PERIODS = {"official": 6 * 3600, "community": 24 * 3600}


def _filename(app_id: int) -> str:
    return FILE if app_id == WARHAMMER_ID else f"knowledge-{app_id}-sync.json"


def read_state(directory: str, app_id: int = WARHAMMER_ID) -> dict:
    try:
        return json.loads((Path(directory) / _filename(app_id)).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        logging.exception("Invalid sync status for %s. A full check is due.", app_id)
        return {}


def write_state(directory: str, state: dict, app_id: int = WARHAMMER_ID) -> None:
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as tmp:
        json.dump(state, tmp)
    Path(tmp.name).replace(folder / _filename(app_id))


def status(directory: str, app_id: int = WARHAMMER_ID) -> dict:
    state = read_state(directory, app_id)
    # Do not report a stopped worker as active after its check is overdue.
    now = datetime.now(UTC).timestamp()
    return {
        "automatic": bool(state.get("watch") and now - state.get("heartbeat", 0) < 900),
        "official": state.get("official"),
        "community": state.get("community"),
        "warnings": state.get("warnings", []),
    }
