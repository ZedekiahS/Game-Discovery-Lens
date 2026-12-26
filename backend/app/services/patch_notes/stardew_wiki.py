"""Import only selected English articles from the public Stardew Valley Wiki mirror.

The mirror's CONTENT-LICENSE.md distinguishes CC BY-NC-SA 3.0 wiki material
from the reader software. We never download the reader or run archive contents.
"""
from dataclasses import replace
from datetime import datetime
import hashlib
from html import unescape
import json
import logging
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.services.patch_notes.community_import import _ERRORS, _WikiText, _http, _passages
from app.services.patch_notes.knowledge_import import LICENSE, _key
from app.services.patch_notes.source_types import Source

logger = logging.getLogger(__name__)
_REPO = "cristinakity/offline-stardew-valley-wiki"
_LOCK = f"https://raw.githubusercontent.com/{_REPO}/master/content-lock.json"
_MAX_ARCHIVE = 1024**3
_HEADERS = {"User-Agent": "GameDiscoveryLens/1.0 (https://github.com/ZedekiahS/Game-Discovery-Lens)"}


class _AssetsOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.netloc not in (
            "release-assets.githubusercontent.com", "objects.githubusercontent.com"
        ):
            raise ValueError("Unexpected GitHub asset redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_lock(raw: bytes) -> dict:
    if len(raw) > 16384:
        raise ValueError("Oversized content lock")
    lock = json.loads(raw)
    stamp = lock["snapshot_id"]
    if (lock["schema"] != 1 or not re.fullmatch(r"v\d+\.\d+\.\d+", lock["version"])
            or not re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{12}", stamp)
            or not re.fullmatch(r"[0-9a-f]{64}", lock["snapshot_digest"])
            or not stamp.endswith(lock["snapshot_digest"][:12])
            or lock["archive_name"] != f"wiki-content-{stamp}.tar.zst"
            or not re.fullmatch(r"[0-9a-f]{64}", lock["archive_sha256"])):
        raise ValueError("Invalid wiki content lock")
    return lock


def _download(lock: dict, path: Path) -> None:
    url = f"https://github.com/{_REPO}/releases/download/{lock['version']}/{lock['archive_name']}"
    with build_opener(_AssetsOnly).open(Request(url, headers=_HEADERS), timeout=60) as response, path.open("xb") as out:
        while chunk := response.read(1024**2):
            if out.tell() + len(chunk) > _MAX_ARCHIVE:
                raise ValueError("Wiki release too large")
            out.write(chunk)


def _article(doc: str, entry: dict, key: str, credit: str) -> Source:
    title = entry["title"]
    body, _, footer = doc.partition('<div class="printfooter">')
    slug = quote(title.replace(" ", "_"), safe="")
    url = f"https://stardewvalleywiki.com/mediawiki/index.php?title={slug}&oldid="
    link = re.search(re.escape(url) + r"([1-9]\d*)(?:#[^<]*)?<", unescape(footer))
    edited = re.search(r'This page was last edited on (\d+ [A-Za-z]+ \d{4}),', footer)
    copyright_line = footer.partition('id="footer-info-copyright"')[2].partition("</li>")[0]
    if not link or not edited or f'"{LICENSE}"' not in copyright_line:
        raise ValueError(f"Missing or mismatched license, date or revision for {title}")
    parser = _WikiText()
    parser.feed(body.partition('<div class="mw-parser-output">')[2])
    parser.close()
    blocks = [(heading, re.sub(r'data-sort-value="[^"]*">?', "", text)) for heading, text in parser.blocks
              if not heading.startswith(("History", "Changelog"))
              and not text.startswith(("This article is about", "This page is about"))
              and not re.search(r"\S{120}", text)]
    passages = _passages(blocks)
    if not passages:
        raise ValueError(f"No article body for {title}")
    return Source(kind=entry["kind"], key=key, title=title, url=url + link[1], author=credit,
                  updated=datetime.strptime(edited[1], "%d %B %Y").date().isoformat(),
                  passages=passages, aliases=entry["aliases"])


def _read(stream, lock: dict, wanted: dict[str, tuple[str, dict]], credit: str) -> dict[str, Source]:
    result = {}
    manifest = None
    size = 0
    # Iterate once. Never unpack arbitrary paths or follow archive symlinks.
    with tarfile.open(fileobj=stream, mode="r|", bufsize=128 * 1024) as archive:
        for count, member in enumerate(archive, start=1):
            size += member.size
            if count > 80000 or size > 5 * 1024**3 or member.size < 0:
                raise ValueError("Excessive wiki archive size")
            if not member.isfile():
                continue
            if member.name == "manifest.json" and member.size <= 65536:
                manifest = json.loads(archive.extractfile(member).read())
            elif member.size <= 4 * 1024**2 and re.fullmatch(r"content/en/pages/\d+\.html", member.name):
                doc = archive.extractfile(member).read().decode("utf-8")
                title = unescape(doc.partition("<title>")[2].partition(" - Stardew Valley Wiki</title>")[0])
                if title in wanted and title not in result:
                    key, entry = wanted[title]
                    try:
                        result[title] = _article(doc, entry, key, credit)
                    except ValueError as error:
                        logger.warning("Stardew article %s unavailable: %s", title, error)
    if (not manifest or manifest["schema"] != 1 or manifest["snapshot_id"] != lock["snapshot_id"]
            or manifest["digest"] != lock["snapshot_digest"]):
        raise ValueError("Wiki snapshot manifest mismatch")
    return result


def _unpack(path: Path, lock: dict, wanted: dict, credit: str) -> dict[str, Source]:
    with path.open("rb") as data:
        if (path.stat().st_size > _MAX_ARCHIVE
                or hashlib.file_digest(data, "sha256").hexdigest() != lock["archive_sha256"]):
            raise ValueError("Wiki snapshot checksum mismatch")
        data.seek(0)
        with subprocess.Popen(["zstd", "-dc", "-M128MB"], stdin=data, stdout=subprocess.PIPE) as proc:
            try:
                articles = _read(proc.stdout, lock, wanted, credit)
                # tarfile stops at the end marker. Drain any trailing tar padding.
                if len(proc.stdout.read(1024**2)) >= 1024**2 or proc.wait():
                    raise ValueError("Malformed compressed wiki snapshot")
                return articles
            finally:
                if proc.poll() is None:
                    proc.kill()


def snapshot_sources(app_id: int, config: dict, previous: dict[str, Source], warnings: list[str],
                     directory: Path) -> list[Source]:
    """Reuse verified revisions while the public lock is unchanged. Never replace newer pages."""
    wanted = {p["title"]: (_key(app_id, p), p) for p in config["pages"]}
    cached = {title: replace(old, aliases=entry["aliases"], stale=True)
              for title, (key, entry) in wanted.items()
              if (old := previous.get(key)) and old.title == title and old.key == key}
    stale = False
    try:
        directory.mkdir(parents=True, exist_ok=True)
        try:
            with _http.open(Request(_LOCK, headers=_HEADERS), timeout=30) as response:
                lock = _check_lock(response.read(16385))
        except OSError:
            # A first offline install may supply the public lock and matching
            # archive together. Never downgrade existing sources from local files.
            if cached:
                raise
            with (directory / "content-lock.json").open("rb") as local:
                lock = _check_lock(local.read(16385))
            stale = True
        stamp = lock["snapshot_id"]
        snapshot_date = datetime.strptime(stamp[:16], "%Y%m%dT%H%M%SZ").date().isoformat()
        if any(snapshot_date < old.snapshot_date for old in cached.values()):
            raise ValueError("Older Stardew Wiki release")
        credit = f"Stardew Valley Wiki contributors · {stamp} (CC BY-NC-SA 3.0)"
        if len(cached) == len(wanted) and all(old.author == credit and old.snapshot_date == snapshot_date
                                             for old in cached.values()):
            return [replace(old, stale=False) for old in cached.values()]
        path = directory / lock["archive_name"]
        if path.is_file():
            articles = _unpack(path, lock, wanted, credit)
        elif stale:
            raise ValueError("Offline archive unavailable")
        else:
            with TemporaryDirectory(dir=directory) as temp:
                path = Path(temp) / lock["archive_name"]
                _download(lock, path)
                articles = _unpack(path, lock, wanted, credit)
        for title, source in articles.items():
            old = cached.get(title)
            if source.updated > snapshot_date or old and (source.updated < old.updated
                    or int(source.url.split("oldid=")[1]) < int(old.url.split("oldid=")[1])):
                continue
            cached[title] = replace(source, stale=stale, snapshot_date=snapshot_date)
        if len(cached) == len(wanted) and not any(s.stale for s in cached.values()):
            return list(cached.values())
        logger.warning("Offline, missing, or older Stardew Wiki articles")
    except (*_ERRORS, tarfile.TarError, EOFError) as error:
        logger.warning("Stardew Wiki refresh unavailable, retaining prior articles: %s", error)
    warnings.append("wiki")
    return list(cached.values())
