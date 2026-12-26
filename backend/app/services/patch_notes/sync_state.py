"""Refresh status shared by the scheduler and the API through the model volume."""
from datetime import UTC, datetime
import json
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile

FILE = "warhammer-sync.json"
PERIODS = {"official": 6 * 3600, "community": 24 * 3600}


def read_state(directory: str) -> dict:
    try:
        return json.loads((Path(directory) / FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        logging.exception("Invalid Warhammer sync status. A full check is due.")
        return {}


def write_state(directory: str, state: dict) -> None:
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as tmp:
        json.dump(state, tmp)
    Path(tmp.name).replace(folder / FILE)


def status(directory: str) -> dict:
    state = read_state(directory)
    # Do not report a stopped worker as active after its check is overdue.
    now = datetime.now(UTC).timestamp()
    return {
        "automatic": bool(state.get("watch") and now - state.get("heartbeat", 0) < 900),
        "official": state.get("official"),
        "community": state.get("community"),
        "warnings": state.get("warnings", []),
    }
