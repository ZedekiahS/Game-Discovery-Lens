"""Optional Windows companion for Docker Desktop. Publish only a complete public API response."""
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from urllib.error import HTTPError, URLError

from app.services.patch_notes.guide_import import parse_tactics, tactics_response

PUBLIC = Path(__file__).resolve().parents[2] / ".models" / "warhammer-public"


def refresh(folder: Path = PUBLIC) -> None:
    target = folder / "tactics.json"
    if target.is_file() and 0 <= time.time() - target.stat().st_mtime < 18 * 3600:
        return
    try:
        raw = tactics_response()
    except HTTPError:
        raise
    except (URLError, TimeoutError, ConnectionError):
        # Desktop networks sometimes drop the initial TLS handshake.
        time.sleep(5)
        raw = tactics_response()
    chapters = parse_tactics(raw)
    folder.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("wb", dir=folder, delete=False) as tmp:
        tmp.write(raw.encode("utf-8"))
    Path(tmp.name).replace(target)
    print("Verified tactics chapters:", len(chapters))


if __name__ == "__main__":
    refresh()
