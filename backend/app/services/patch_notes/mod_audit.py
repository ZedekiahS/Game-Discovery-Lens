"""Compare local pack metadata against a public catalog, entirely on the Steam host."""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from itertools import combinations
import re

from app.services.patch_notes import local_mods, workshop
from app.services.patch_notes.local_mods import LocalMod, Scan
from app.services.patch_notes.source_types import Source

_FIRST = re.compile(r"(?:(?:注意|提示)[：:]\s*)?(?:(?:该|本)?(?:mod|模组)排序最上面|"
                    r"(?:请)?把(?:该|本)(?:mod|模组)放到第一位(?:载入)?(?:就行了)?|"
                    r"(?:please )?load (?:this mod |this )?first)", re.I)
_LAST = re.compile(r"(?:(?:该|本)?(?:mod|模组)排序最下面|(?:please )?load (?:this mod |this )?last)", re.I)
_RELATIVE = re.compile(
    r"(?:(?:please )?load (?:this (?:mod|patch) )?(above|before|after|below) @|"
    r"(?:please )?load @ (above|before|after|below) this (?:mod|patch)|"
    r"(?:请)?(?:将|把)?(?:本|该)?(?:mod|模组)?(?:放在|排在|排序在)@(?:的)?(上方|下方|之前|之后))", re.I)


def _url(key: str) -> str:
    return workshop.PAGE + key[4:] if re.fullmatch(r"mod:[0-9]+", key) else ""


def _notes(row: LocalMod, catalog: dict[str, Source]) -> Source:
    source = catalog.get(row.key)
    if source and not source.stale:
        return source
    # The launcher truncates descriptions. Ignore unfinished sentences at the cutoff.
    lines = row.short.splitlines()
    if lines and len(row.short) >= 200 and not lines[-1].endswith((".", "。", "!", "！", "[/h1]")):
        lines.pop()
    passages, required = [], {}
    for line in lines:
        if "[strike" in line.lower():
            continue
        text = workshop._plain(line)
        passages.append(text)
        if workshop.REQUIRED.match(text) or re.match(r"^(?:需要订阅|前置模组[：:])", text):
            for item in workshop.LINK.findall(line):
                required[f"Workshop #{item}"] = workshop.PAGE + item
    return Source("mod", row.key, row.title or row.pack, _url(row.key), "", "", passages,
                  requirements=required)


def _orders(source: Source, other: Source):
    names = sorted({other.title, *other.aliases} - {""}, key=len, reverse=True)
    if not names:
        return
    target = re.compile("|".join(map(re.escape, names)), re.I)
    for line in source.passages:
        text = target.sub("@", line.strip().rstrip("!！。."), count=1)
        match = _RELATIVE.fullmatch(text)
        if match:
            before = (match[1] or match[2] or match[3]).lower() in ("before", "above", "上方", "之前")
            yield (not before if match[2] else before), line


def audit(scan: Scan, catalog: dict[str, Source], current: str, files: dict[str, list[str]]) -> dict:
    if scan.status != "ok":
        return {"status": scan.status}
    active = [r for r in scan.rows if r.enabled]
    ordered = sorted(active, key=lambda r: r.position or 0)
    previous = None
    if scan.previous and all(r.position for r in active):
        previous = [r.pack.casefold() for r in ordered] == scan.previous
    warnings = [local_mods.warning_text(w) for w in scan.warnings]
    if not catalog or not current:
        warnings.append({"zh": "工坊资料或正式版号不可用，部分检查受限。",
                         "en": "The Workshop catalog or release version is unavailable. Checks are limited."})
    notes = {r.pack: _notes(r, catalog) for r in active}
    by_name, by_key = defaultdict(list), defaultdict(list)
    for row in scan.rows:
        by_name[row.pack.casefold()].append(row)
        by_key[row.key].append(row)
    issues = []
    evidence_pairs = set()

    def add(kind, severity, packs, zh, en, evidence="", url=""):
        issues.append(dict(kind=kind, severity=severity, packs=packs, reason={"zh": zh, "en": en},
                           evidence=evidence, url=url))
        for a, b in combinations(packs, 2):
            if a in notes and b in notes and a != b:
                evidence_pairs.add(frozenset((a, b)))

    for group in by_name.values():
        if len(group) > 1:
            add("duplicate", "warning", [group[0].pack], "多个安装位置有同名包，需确认实际加载的副本。",
                "Multiple installations share a pack name. Verify which copy is loaded.")

    # Collapse many shared files into a single finding per set of owners.
    overlaps = defaultdict(list)
    for path, owners in files.items():
        if len(set(owners)) > 1:
            overlaps[tuple(sorted(set(owners)))].append(path)
    for owners, paths in overlaps.items():
        add("overlap", "warning", list(owners),
            f"共同写入 {len(paths)} 个同名脚本或数据文件。请核对覆盖顺序和补丁，文件名相同不足以认定冲突。",
            f"{len(paths)} script or database paths overlap. Verify priority and patches. This does not prove a conflict.",
            "\n".join(sorted(paths)[:3]))

    def requirement(row, targets, name, evidence, url):
        enabled = [t for t in targets if t.enabled]
        if enabled:
            add("dependency", "info", [row.pack, enabled[0].pack], "前置已启用，仍需核对版本。",
                "The dependency is enabled. Check versions separately.", evidence, url)
        elif not targets:
            add("missing", "error", [row.pack], f"缺少前置 {name}。", f"Missing dependency: {name}.", evidence, url)
        elif any(t.enabled is None for t in targets):
            add("unknown", "warning", [row.pack], f"无法确认前置 {name} 是否启用。",
                f"Cannot verify whether {name} is enabled.", evidence, url)
        else:
            add("disabled", "error", [row.pack], f"前置 {name} 已安装但未启用。",
                f"{name} is installed but disabled.", evidence, url)

    for row in active:
        src = notes[row.pack]
        version, quote = workshop.compatibility(src, None, current)
        if version == "outdated":
            add("outdated", "warning", [row.pack], "作者适配声明落后于当前正式版，请核对更新。",
                "The author's stated support predates the current release.", quote, src.url)
        for dependency in sorted(set(row.dependencies) - set(scan.vanilla)):
            requirement(row, by_name[dependency.casefold()], dependency, f"{row.pack} → {dependency}", src.url)
        for name, link in src.requirements.items():
            item = "mod:" + link.removeprefix(workshop.PAGE)
            if _url(item) == link and link:
                requirement(row, by_key[item], name, f"{src.title} → {name}", link)
        if row.position:
            for line in src.passages:
                text = line.strip().rstrip("。.!！")
                first, last = _FIRST.fullmatch(text), _LAST.fullmatch(text)
                if (first and row.position != 1) or (last and row.position < (ordered[-1].position or 0)):
                    label, label_en = ("首位", "first") if first else ("末位", "last")
                    add("order", "warning", [row.pack],
                        f"作者建议放在{label}，当前为第 {row.position} 位。",
                        f"The author recommends loading this {label_en}. Current position: {row.position}.",
                        line, src.url)
                    break

    for a, b in combinations(active, 2):
        if a.key == b.key:
            continue
        for row, target in ((a, b), (b, a)):
            src, other = notes[row.pack], notes[target.pack]
            if row.position and target.position:
                for before, quote in _orders(src, other):
                    if (row.position < target.position) != before:
                        above, below = (row, target) if before else (target, row)
                        add("order", "warning", [row.pack, target.pack],
                            f"作者建议将 {above.pack} 放在 {below.pack} 之前。",
                            f"The author suggests loading {above.pack} before {below.pack}.", quote, src.url)
                    else:
                        evidence_pairs.add(frozenset((row.pack, target.pack)))
            status, quote = workshop.compatibility(src, other, current)
            if status == "requires" and other.url not in src.requirements.values():
                requirement(row, [target], other.title, quote, src.url)
            if status == "conflict":
                add("conflict", "error", [row.pack, target.pack], "作者明确提示不要同时使用。",
                    "The author explicitly warns against using these together.", quote, src.url)
            elif status == "requires_patch":
                add("patch", "warning", [row.pack, target.pack], "作者要求适配补丁，请核对补丁是否适用。",
                    "The author requires a compatibility patch. Verify its applicability.", quote, src.url)
            elif status == "compatible":
                add("compatible", "info", [row.pack, target.pack], "作者声明兼容，未经实机验证。",
                    "Compatible according to the author. Not play-tested.", quote, src.url)
        if a.key in catalog and b.key in catalog:
            for patch in workshop.find_patches(notes[a.pack], notes[b.pack], catalog):
                if patch.stale or any(p.enabled for p in by_key[patch.key]):
                    continue
                add("patch", "warning", [a.pack, b.pack], "有适配补丁，未确认已启用。",
                    "A known compatibility patch is not confirmed active.", patch.title, patch.url)

    count = len(active) * (len(active) - 1) // 2
    rows = [dict(key=r.key, pack=r.pack, title=r.title or (catalog[r.key].title if r.key in catalog else ""),
                 enabled=r.enabled, position=r.position, movie=r.movie, url=_url(r.key),
                 known=bool(r.short or (r.key in catalog and not catalog[r.key].stale))) for r in scan.rows]
    issues.sort(key=lambda i: ("error", "warning", "info").index(i["severity"]))
    return dict(status="ok", scannedAt=datetime.now(UTC).isoformat(), current=current, source=scan.source,
                rows=rows, issues=issues, warnings=warnings, previousMatch=previous,
                pairs=dict(checked=count, confirmed=len(evidence_pairs), unknown=count - len(evidence_pairs)))
