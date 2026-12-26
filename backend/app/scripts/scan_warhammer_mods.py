"""Read-only companion for the loopback frontend. Never send the installation to the API."""
from http.client import HTTPException
import json
import sys
from urllib.request import ProxyHandler, build_opener

from app.services.patch_notes import local_mods
from app.services.patch_notes.mod_audit import audit
from app.services.patch_notes.source_types import Source
from app.services.patch_notes.workshop import _NoRedirect


def report() -> dict:
    scan = local_mods.scan()
    if scan.status != "ok":
        return {"status": scan.status}
    files = local_mods.overrides(scan)
    try:
        client = build_opener(ProxyHandler({}), _NoRedirect)
        with client.open("http://127.0.0.1:8000/api/patch-notes/sources/mods", timeout=12) as response:
            data = json.loads(response.read(4 * 1024 * 1024))
        catalog = {item["key"]: Source(**item) for item in data["mods"]}
        current = data["current"]
    except (OSError, HTTPException, ValueError, TypeError, KeyError):
        catalog, current = {}, ""
    return audit(scan, catalog, current, files)


if __name__ == "__main__":
    json.dump(report(), sys.stdout, ensure_ascii=False)
