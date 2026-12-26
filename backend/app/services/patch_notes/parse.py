"""Turn a Steam announcement into individual changes.

Mega Crit's posts are consistent: a section heading (BALANCE), a group in bold (Silent),
then a bullet per change, sometimes with nested bullets that belong to it. One top-level
bullet with its children is one change, because that is the smallest piece that still says
what was changed and how.
"""

import re
from dataclasses import dataclass, field

SECTIONS = {
    "content & balance": "balance",
    "content and balance": "balance",
    "balance": "balance",
    "content": "balance",
    "bug fixes": "bugfix",
    "latest beta fixes": "bugfix",
    "art": "art",
    "audio": "audio",
    "writing": "text",
    "localization": "text",
    "user interface & experience": "ui",
    "user experience & interface": "ui",
    "quality of life": "ui",
    "performance": "performance",
    "modding": "modding",
    "内容与平衡": "balance",
    "平衡": "balance",
    "内容": "balance",
    "错误修复": "bugfix",
    "修复": "bugfix",
    "bug": "bugfix",
    "美术": "art",
    "音频": "audio",
    "音效": "audio",
    "文案": "text",
    "文本": "text",
    "用词": "text",
    "本地化": "text",
    "界面": "ui",
    "体验": "ui",
    "便利性": "ui",
    "ui": "ui",
    "性能": "performance",
    "模组": "modding",
    "mod": "modding",
}

KIND_PATTERNS = [
    ("revert", r"\brevert"),
    ("rework", r"^(buffed and )?(slightly )?rework|^redesigned"),
    ("buff", r"^buffed"),
    ("nerf", r"^nerfed"),
    ("fix", r"^(fixed|fixes|resolved)\b"),
    ("add", r"^(added|add|new|introduc)"),
    ("remove", r"^(removed|deprecated|disabled)|has been (removed|deprecated)"),
]


@dataclass
class Block:
    """A heading, group label, paragraph or bullet, in reading order."""

    type: str  # "section" | "group" | "para" | "item"
    text: str
    children: list["Block"] = field(default_factory=list)

    def lines(self, depth: int = 0) -> list[str]:
        out = ["  " * depth + ("- " if depth else "") + self.text]
        for child in self.children:
            out += child.lines(depth + 1)
        return out


# Bold in "Added new multiplayer **Silent** cards:" names a card pool, not what changed.
POOLS = {
    "Ironclad", "Silent", "Regent", "Necrobinder", "Defect", "Fool", "The Fool", "Colorless",
    "铁甲战士", "静默猎手", "储君", "亡灵契约师", "故障机器人", "愚者", "无色",
}  # fmt: skip


@dataclass
class Change:
    section: str
    group: str
    kind: str
    text: str  # **bold** marks the names the developers bolded
    parts: list["Change"] = field(default_factory=list)  # entries of an "Added new cards:" list
    source_url: str | None = None  # article linked by the announcement, when different


def plain(text: str) -> str:
    return text.replace("**", "")


def names_in(text: str) -> list[str]:
    seen = dict.fromkeys(m.strip(" :：") for m in re.findall(r"\*\*(.+?)\*\*", text))
    return [n for n in seen if n]


def _normalise(body: str) -> str:
    s = body.replace("\r", "").replace("\u200b", "").replace("\xa0", " ")
    s = s.replace("\\[", "\ue000").replace("\\]", "\ue001")
    s = re.sub(r"\[img[^\]]*\].*?\[/img\]", "", s, flags=re.S)
    s = re.sub(r"\[/?(?:url|i|u|code|quote|e|expand|strike)(?:=[^\]]*|\s[^\]]*)?\]", "", s)
    s = re.sub(r"\[h\d\]\s*(.*?)\s*\[/h\d\]", r"\n[h]\1\n", s, flags=re.S)
    s = re.sub(r"\[p[^\]]*\]", "", s).replace("[/p]", "\n").replace("[/*]", "\n")
    s = re.sub(r"\[(/?)list\]", r"\n[\1list]\n", s)
    s = re.sub(r"\s*\[\*\]\s*(?:\[\*\]\s*)*", "\n[*]", s)
    # "[b]Name: [/b]" and "[b] Name[/b]" both become a tidy **Name**.
    s = re.sub(r"\[b\](\s*)(.*?)(\s*)\[/b\]", r"\1**\2**\3", s, flags=re.S)
    s = re.sub(r"\[/?b\]", "", s).replace("****", "")
    return s.replace("\ue000", "[").replace("\ue001", "]")


def section_of(heading: str) -> str | None:
    key = plain(heading).strip(" :：").lower()
    if key in SECTIONS:
        return SECTIONS[key]
    if re.search(r"[\u4e00-\u9fff]", key):
        return next((v for k, v in SECTIONS.items() if k in key), None)
    return None


def blocks(body: str) -> list[Block]:
    result: list[Block] = []
    stack: list[Block] = []  # the open bullet at each list depth
    depth = 0
    for raw in _normalise(body).split("\n"):
        line = re.sub(r"\s+", " ", raw).strip()
        if not line:
            continue
        if line == "[list]":
            depth += 1
        elif line == "[/list]":
            depth = max(0, depth - 1)
            del stack[depth:]
        elif line.startswith("[h]"):
            depth, stack = 0, []
            result.append(Block("section", line[3:]))
        elif line.startswith("[*]") or (depth == 0 and re.match(r"[-•] \S", line)):
            text = line[3:].strip() if line.startswith("[*]") else line[2:].strip()
            if not text:
                continue
            block = Block("item", text)
            level = max(depth - 1, 0)
            del stack[level:]
            (stack[-1].children if stack else result).append(block)
            stack.append(block)
        elif depth and stack:
            stack[-1].text += " " + line
        elif re.fullmatch(r"\*\*[^*]+\*\*\s*[:：]?", line):
            kind = "section" if section_of(line) else "group"
            result.append(Block(kind, plain(line)))
        else:
            result.append(Block("para", line))
    return result


def _is_catalogue(block: Block) -> bool:
    """True for "Added new cards: [A, B, C]", where every child is a change of its own.

    Kept together, a question about card C would be answered with a quote about all three.
    """
    return (
        block.text.rstrip().endswith((":", "："))
        and len(block.children) > 1
        and not set(names_in(block.text)) - POOLS
        and all(c.text.startswith("**") for c in block.children)
    )


def kind_of(text: str, section: str) -> str:
    t = plain(text).strip().lower()
    for kind, pattern in KIND_PATTERNS:
        if re.search(pattern, t):
            return kind
    return "fix" if section == "bugfix" else "change"


def changes(body: str) -> list[Change]:
    """Every bullet and every substantial paragraph, tagged with where it was found."""
    section, group = "intro", ""
    out: list[Change] = []
    for block in blocks(body):
        if block.type == "section":
            section = section_of(block.text) or "intro"
            group = "" if section != "intro" else plain(block.text).strip(" :：")
        elif block.type == "group":
            group = plain(block.text).strip(" :：")
        elif block.type == "item":
            kind = kind_of(block.text, section)
            change = Change(section, group, kind, "\n".join(block.lines()))
            if _is_catalogue(block):
                for child in block.children:
                    part = Block("item", f"{block.text} {child.text}", child.children)
                    change.parts.append(Change(section, group, kind, "\n".join(part.lines())))
            out.append(change)
        elif len(plain(block.text)) >= 40 or section != "intro":
            out.append(Change(section, group, "note", block.text))
    return out


VERSION = re.compile(r"v?\.?\s?(0\.\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class Release:
    version: str | None
    branch: str  # "main" | "beta"
    label: str


def release_of(title: str) -> Release | None:
    """Identify a patch post from its title, or None for newsletters and the like."""
    match = VERSION.search(title)
    if not match and "Bug Fixes" not in title:
        return None
    version = match.group(1) if match else None
    if version and version.count(".") == 1:
        version += ".0"
    return Release(version, "beta" if "Beta" in title else "main", title)


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split("."))
