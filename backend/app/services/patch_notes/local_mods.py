"""Read-only WH3 discovery on the Steam host. No game code or mod payloads run."""

from __future__ import annotations

import json
import os
import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

APP_ID = "1142710"

_WARNINGS = {
    "index": ("{} 个启用包的文件索引无法读取，同名文件检查可能不完整。",
              "Could not read the file index for {} enabled packs. Some overlaps may be missing."),
    "manifest": ("缺少游戏原厂清单，按包头类型识别手动安装的 Mod。",
                 "The game manifest is missing. Manual mods were identified by pack type."),
    "mismatch": ("Steam 工坊安装清单与磁盘文件不一致，仅检查实际找到的包。",
                 "The Workshop manifest differs from the files on disk. Only files found were checked."),
    "workshop": ("未找到工坊安装清单，仅检查磁盘上的包。",
                 "The Workshop manifest is missing. Only files on disk were checked."),
    "header": ("{} 个包的包头无法识别，依赖检查可能不完整。",
               "Could not read {} pack headers. Some dependencies may be missing."),
    "log": ("上次游戏日志读取失败，无法对比实际加载记录。",
            "Could not read the last session log to compare the load order."),
    "profile": ("无法读取 {} 的 Mod 清单。", "Could not read the mod list from {}."),
    "none": ("未找到可用的启动器清单，无法确认启用状态或顺序。",
             "No usable mod list was found. Enabled mods and load order are unknown."),
    "used": ("启用状态与顺序取自上次生成的 {}。", "Enabled mods and load order come from the latest {}."),
    "missing": ("清单中有已启用的包未在磁盘找到。", "Some enabled packs were not found on disk."),
    "order": ("清单没有明确的加载顺序，请以启动器或运行记录为准。",
              "The list has no clear load order. Check the launcher or game log."),
    "duplicate": ("多个安装位置存在同名包，无法确认具体启用的是哪一份。",
                  "Packs with the same name were found in multiple locations. The active copy is unknown."),
    "unavailable": ("无法读取战锤 3 的 Steam 库或安装清单。",
                    "Could not read the Warhammer III Steam library or installation manifest."),
}


def warning_text(message: str) -> dict[str, str]:
    """Translate the plain strings in saved and live scans alike."""
    for zh, en in _WARNINGS.values():
        if message == zh:
            return {"zh": message, "en": en}
        start, variable, end = zh.partition("{}")
        if variable and message.startswith(start) and message.endswith(end):
            return {"zh": message, "en": en.format(message[len(start):-len(end)])}
    return {"zh": message, "en": "Some local mod checks could not be completed."}


@dataclass
class LocalMod:
    key: str
    pack: str
    enabled: bool | None = None
    position: int | None = None
    dependencies: list[str] = field(default_factory=list)
    movie: bool = False
    title: str = ""
    short: str = ""


@dataclass
class Scan:
    rows: list[LocalMod] = field(default_factory=list)
    status: str = "ok"
    source: str = "none"
    warnings: list[str] = field(default_factory=list)
    previous: list[str] = field(default_factory=list)
    vanilla: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Internal handles for the optional index pass, excluded from dataclass JSON and repr.
        self._files: dict[tuple[str, str], Path] = {}


def _steam_root() -> Path | None:
    if os.name != "nt":
        return None
    import winreg

    for root, key, value in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(root, key) as entry:
                path = Path(winreg.QueryValueEx(entry, value)[0])
                if path.is_dir():
                    return path
        except FileNotFoundError:
            continue
    return None


def _game(steam: Path) -> tuple[Path, Path] | None:
    folders = steam / "steamapps" / "libraryfolders.vdf"
    libraries = [steam]
    if folders.is_file():
        for value in re.findall(r'"(?:path|[0-9]+)"\s*"([^"]+)"', folders.read_text("utf-8-sig"), re.I):
            if value.startswith(("\\\\", "//")):
                continue
            path = Path(value.replace("\\\\", "\\"))
            if path.is_absolute() and path not in libraries:
                libraries.append(path)
    for library in libraries:
        apps = library / "steamapps"
        manifest = apps / f"appmanifest_{APP_ID}.acf"
        if manifest.is_file():
            match = re.search(r'"installdir"\s*"([^"]+)"', manifest.read_text("utf-8-sig"), re.I)
            if match and PureWindowsPath(match[1]).name == match[1] and match[1] != "..":
                game = apps / "common" / match[1]
                if (game / "data").is_dir():
                    return game, apps / "workshop"
    return None


def _pack_name(name: str) -> str:
    if not isinstance(name, str) or not name.lower().endswith(".pack"):
        raise ValueError("invalid pack name")
    if PureWindowsPath(name).name != name or any(ord(c) < 32 for c in name):
        raise ValueError("invalid pack name")
    return name.casefold()


def _header(stream: BinaryIO) -> tuple[int, int, int, int, int]:
    magic, flags, count, size, file_count, file_size, _ = struct.unpack("<4s6I", stream.read(28))
    if magic != b"PFH5" or flags & 0x100 or size > 1024 * 1024 or count > 4096:
        raise ValueError("unsupported pack header")
    return flags, count, size, file_count, file_size


def _dependencies(path: Path) -> tuple[int, list[str]]:
    with path.open("rb") as stream:
        flags, count, size, _, _ = _header(stream)
        index = stream.read(size)
        if len(index) != size or index.count(b"\0") != count or (size and index[-1]):
            raise ValueError("invalid dependency index")
        dependencies = [_pack_name(name.decode("utf8")) for name in index.split(b"\0")[:-1]]
        return flags & 0xF, dependencies


def _virtual_files(path: Path) -> list[str]:
    """Read the PFH5 file index, never the file payloads."""
    with path.open("rb") as stream:
        flags, _, dep_size, count, size = _header(stream)
        if flags not in (3, 4, 0x43, 0x44) or count > 200_000 or size > 16 * 1024 * 1024:
            raise ValueError("unsupported file index")
        stream.seek(dep_size, 1)
        index = stream.read(size)
        payload_size = os.fstat(stream.fileno()).st_size - stream.tell()
    # Each entry is u32 length, optional u32 time, u8 compression, then NUL-terminated path.
    prefix = 9 if flags & 0x40 else 5
    cursor = 0
    paths = {}
    for _ in range(count):
        payload_size -= struct.unpack_from("<I", index, cursor)[0]
        cursor += prefix
        if cursor >= len(index) or index[cursor - 1] not in (0, 1):
            raise ValueError("invalid file entry")
        end = index.index(0, cursor)
        name = index[cursor:end].decode("utf-8").replace("\\", "/").lower()
        if re.fullmatch(r"db/[^/]+/[^/]+|script/.+\.lua", name) and ".." not in name.split("/"):
            paths[name] = None
        cursor = end + 1
    if cursor != size or payload_size:
        raise ValueError("inconsistent file sizes")
    return list(paths)


def overrides(scan: Scan) -> dict[str, list[str]]:
    """Map DB and Lua paths to enabled packs. An overlap alone does not prove a conflict."""
    owners: dict[str, list[str]] = {}
    failed = 0
    for row in sorted(scan.rows, key=lambda item: (item.position is None, item.position)):
        if row.enabled is not True:
            continue
        path = scan._files.get((row.key, row.pack))
        try:
            if path is None:
                raise ValueError("missing local file reference")
            paths = _virtual_files(path)
        except (OSError, ValueError, struct.error):
            failed += 1
            continue
        for name in paths:
            owners.setdefault(name, []).append(row.pack)
    if failed:
        scan.warnings.append(_WARNINGS["index"][0].format(failed))
    return owners


def _inventory(game: Path, workshop: Path, result: Scan) -> None:
    data = game / "data"
    manifest = data / "manifest.txt"
    vanilla = set()
    if manifest.is_file():
        for line in manifest.read_text("utf-8-sig").splitlines():
            name = line.split("\t", 1)[0]
            if name.lower().endswith(".pack"):
                vanilla.add(name.casefold())
    else:
        result.warnings.append(_WARNINGS["manifest"][0])

    content = workshop / "content" / APP_ID
    files = [path for path in data.glob("*.pack") if path.name.casefold() not in vanilla]
    items = set()
    if content.is_dir():
        for folder in content.iterdir():
            if re.fullmatch(r"[0-9]+", folder.name) and folder.is_dir():
                for path in folder.glob("*.pack"):
                    items.add(folder.name)
                    files.append(path)
    acf = workshop / f"appworkshop_{APP_ID}.acf"
    if acf.is_file():
        text = acf.read_text("utf-8-sig")
        section = text.partition('"WorkshopItemsInstalled"')[2].partition('"WorkshopItemDetails"')[0]
        if set(re.findall(r'"([0-9]+)"\s*\{', section)) != items:
            result.warnings.append(_WARNINGS["mismatch"][0])
    elif items:
        result.warnings.append(_WARNINGS["workshop"][0])

    unreadable = 0
    for path in sorted(files, key=lambda file: file.name.casefold()):
        local = path.parent == data
        try:
            kind, dependencies = _dependencies(path)
        except (OSError, ValueError, struct.error):
            unreadable += 1
            if local:
                continue  # Cannot distinguish this from a base game pack.
            kind, dependencies = None, []
        if local and kind not in (3, 4):
            continue
        key = "local:" + path.name.casefold() if local else "mod:" + path.parent.name
        result.rows.append(LocalMod(key, path.name, dependencies=dependencies, movie=kind == 4))
        result._files[key, path.name] = path
    if unreadable:
        result.warnings.append(_WARNINGS["header"][0].format(unreadable))
    result.vanilla = sorted(vanilla.intersection(dep for row in result.rows for dep in row.dependencies))


@dataclass
class _Entry:
    enabled: bool
    order: int | None
    title: str = ""
    workshop_id: str = ""
    short: str = ""


def _public_text(value: object) -> str:
    # Launcher metadata is user-editable. Never pass an absolute host path through.
    if not isinstance(value, str) or re.search(r"(?<![a-zA-Z])[a-zA-Z]:[\\/]|\\\\|/(?:Users|home)/", value):
        return ""
    return value.strip()


def _profile(path: Path, source: str) -> dict[str, _Entry]:
    text = path.read_text("utf-8-sig")
    if source == "used_mods":
        names = re.findall(r'^\s*mod\s+"([^"\r\n]+)"\s*;', text, re.I | re.M)
        entries = {_pack_name(name): _Entry(True, i) for i, name in enumerate(names)}
        if len(entries) != len(re.findall(r"^\s*mod\s+", text, re.I | re.M)):
            raise ValueError("invalid mod directive")
        return entries

    values = json.loads(text)
    if source == "wh3mm":
        if values.get("currentGame", "wh3") != "wh3":
            return {}
        if "games" in values:
            values = values["games"]["wh3"]["currentPreset"]["mods"]
        else:
            values = values["gameToCurrentPreset"]["wh3"]["mods"]
    entries = {}
    for item in values:
        if source == "launcher":
            if item.get("game") != "warhammer3":
                continue
            name = _pack_name(item["uuid"])
            parent = PureWindowsPath(item.get("packfile", "")).parent.name
            entry = _Entry(item["active"], item["order"], item.get("name"),
                           parent if parent.isdigit() else "", item.get("short"))
        else:
            if item.get("isDeleted"):
                continue
            name = _pack_name(item["name"])
            # WH3MM may apply sorting at launch. Its preset array order alone is insufficient.
            entry = _Entry(item["isEnabled"], None, item.get("humanName"), str(item.get("workshopId", "")))
        if name in entries or not isinstance(entry.enabled, bool) or (
            entry.order is not None and type(entry.order) is not int
        ):
            raise ValueError("invalid mod state")
        entries[name] = entry
    return entries


def _selection(game: Path, appdata: Path | None, result: Scan) -> None:
    # WH3MM falls back to my_mods.txt when it cannot write used_mods.txt.
    profiles = [("used_mods", game / "used_mods.txt"), ("used_mods", game / "my_mods.txt")]
    if appdata:
        ca = appdata / "The Creative Assembly"
        profiles.append(("launcher", ca / "Launcher" / "20190104-moddata.dat"))
        profiles.append(("wh3mm", appdata / "wh3mm" / "config.json"))
        log = ca / "Warhammer3" / "logs" / "modified.log"
        if log.is_file():
            try:
                names = re.findall(r"^Mod:[ \t]*(.+)$", log.read_text("utf-8-sig"), re.M)
                result.previous = [_pack_name(name.strip()) for name in names]
            except (OSError, ValueError):
                result.warnings.append(_WARNINGS["log"][0])

    entries, metadata = {}, {}
    newest = -1
    for source, path in profiles:
        try:
            timestamp = path.stat().st_mtime_ns
            if source != "launcher" and timestamp <= newest:
                continue
            profile = _profile(path, source)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            result.warnings.append(_WARNINGS["profile"][0].format(source))
            continue
        if source == "launcher":
            metadata = profile
        if profile and timestamp > newest:
            newest, result.source, entries = timestamp, source, profile
            filename = path.name
    if result.source == "none":
        result.warnings.append(_WARNINGS["none"][0])
    if result.source == "used_mods":
        result.warnings.append(_WARNINGS["used"][0].format(filename))
    counts = Counter(row.pack.casefold() for row in result.rows)
    active = {name: entry.order for name, entry in entries.items() if entry.enabled}
    positions = {}
    if active.keys() - counts.keys():
        result.warnings.append(_WARNINGS["missing"][0])
    if None in active.values() or len(set(active.values())) != len(active):
        result.warnings.append(_WARNINGS["order"][0])
    else:
        positions = {name: i for i, name in enumerate(sorted(active, key=active.get), 1)}
    for row in result.rows:
        name = row.pack.casefold()
        if counts[name] > 1:
            continue
        entry = entries.get(name)
        info = metadata.get(name) or entry
        if info and (not info.workshop_id.isdigit() or row.key == "mod:" + info.workshop_id):
            row.title = _public_text(info.title)
            row.short = _public_text(info.short)[:200]
        if row.movie and row.key.startswith("local:"):
            row.enabled = True  # Movie packs in data load implicitly.
        elif entry:
            if entry.workshop_id.isdigit() and row.key != "mod:" + entry.workshop_id:
                continue
            row.enabled = entry.enabled
            row.position = positions.get(name)
        elif result.source == "used_mods":
            row.enabled = False
    if any(count > 1 for count in counts.values()):
        result.warnings.append(_WARNINGS["duplicate"][0])


def scan(*, steam: Path | None = None, appdata: Path | None = None) -> Scan:
    """Read only the local installation and profiles, never returning host paths."""
    result = Scan()
    try:
        steam = steam or _steam_root()
        if not steam:
            return Scan(status="no_steam")
        located = _game(steam)
        if not located:
            return Scan(status="not_installed")
        game, workshop = located
        if appdata is None and os.environ.get("APPDATA"):
            appdata = Path(os.environ["APPDATA"])
        _inventory(game, workshop, result)
        _selection(game, appdata, result)
    except (OSError, ValueError):
        return Scan(status="unavailable", warnings=[_WARNINGS["unavailable"][0]])
    return result
