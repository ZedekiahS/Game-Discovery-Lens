"""Version and branch filters for Warhammer III and other numbered Steam releases."""
from __future__ import annotations

from dataclasses import dataclass
import re

from app.services.patch_notes.index import Hit, PatchIndex, Record
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.parse import version_key
from app.services.patch_notes.tokens import tokens

VERSION = re.compile(r"(?<![\d.])v?(\d+\.\d+(?:\.\d+)?)(?!\d|\.\d)", re.I)
BETA = re.compile(r"\bbeta\b(?!\s+tag)|测试(?:版|服|分支)?|公测|抢先体验", re.I)
MAIN = re.compile(r"\b(?:main|stable|live|released to all)\b|正式(?:版|服|分支)?|转正|全体玩家|全玩家", re.I)
LATEST = re.compile(r"最新(?:版本?|补丁|更新|(?=正式|测试))|当前版本|"
                    r"\blatest\s+(?:patch|update|version|release|(?=stable|beta))\b", re.I)
UNSUPPORTED = re.compile(
    r"最强|最优|最佳|配兵|开局路线|购买建议|值得买|多少钱|打折|激活码|下载地址|什么时候发售|"
    r"下一部|预测|系统配置|帧数能|推荐配置|能跑吗|模组兼容|mod.{0,5}兼容|兼容.{0,5}mod|"
    r"强度榜|胜率|谁更强|昨天|昨晚|我.{0,8}(?:电脑|配置|崩溃|掉线|闪退|退了)|源码|源代码|"
    r"(?:自制|第三方).{0,15}(?:mod|模组)|(?:mod|模组).{0,10}生效|"
    r"\b(?:best|optimal|optimum|tier list|should i buy|price on steam|pc requirements|predict|"
    r"source code|win rate|mod compatibility)\b", re.I)
# Keep gameplay terms. Strip only the scaffolding of a question or a timeline link.
OVERVIEW = re.compile(
    r"什么时候|补丁|版本|更新|主要|内容|亮点|热修复?|公告|哪些|什么|做了|有什么|变化|改动|修复|调整|介绍|上线|发布|"
    r"这次|这个|游戏|战锤\s*3|何时|时间|日期|哪天|的|了|吗|是|有|在|从|到|和|跟|与|对|"
    r"\b(?:the|a|in|on|and|to|for|what|was|did|when|how|has|is|new|update|patch|hotfix|version|"
    r"released?|notes?|changes?|changed|fixes|fixed|add|introduced|overview|of|from)\b", re.I)


@dataclass
class Scope:
    topic: str
    allowed: set[int]
    overview: bool
    both: bool


def _key(version: str) -> tuple[int, ...]:
    parts = version_key(version)
    return parts + (0,) * (3 - len(parts))


def scope(index: PatchIndex, question: str) -> Scope:
    profile = PROFILES.get(index.app_id)
    if profile:
        question = re.sub(r"\bexperimental\b|实验版", " beta ", question, flags=re.I)
    beta, main = bool(BETA.search(question)), bool(MAIN.search(question))
    # "What did the beta announcement say about release?" asks about the beta text.
    if re.search(r"(?:\bbeta\b|测试(?:版|服)?)\s*(?:的)?(?:公告|说明|notes?)", question, re.I):
        main = False
    both = (beta and main) or "转正" in question
    branch = None if both else "beta" if beta else "main" if main else None
    matches = list(VERSION.finditer(question))
    versions = [m[1] for m in matches]
    latest = LATEST.search(question)
    if profile and latest and not branch and not both:
        branch = "main"
    posts = [p for p in index.posts if p.version and (not branch or p.branch == branch)]
    if versions:
        keys = [_key(v) for v in versions]
        if len(keys) == 1:
            before, after = question[:matches[0].start()], question[matches[0].end():]
            if re.search(r"\bafter\s*$", before, re.I) or re.match(r"\s*(?:版)?之后", after):
                posts = [p for p in posts if _key(p.version) > keys[0]]
            elif re.search(r"\bsince\s*$", before, re.I) or re.match(r"\s*(?:版)?(?:以后|以来|后)", after):
                posts = [p for p in posts if _key(p.version) >= keys[0]]
            elif re.search(r"\bbefore\s*$", before, re.I) or re.match(r"\s*(?:版)?(?:之前|以前)", after):
                posts = [p for p in posts if _key(p.version) < keys[0]]
            else:
                posts = [p for p in posts if _key(p.version) == keys[0]]
        elif re.search(r"至|到|[-~–—]|through|\bto\b", question[matches[0].end():matches[1].start()], re.I):
            posts = [p for p in posts if min(keys) <= _key(p.version) <= max(keys)]
        else:
            posts = [p for p in posts if _key(p.version) in keys]
    if latest and posts:
        last = max(_key(p.version) for p in posts)
        posts = [p for p in posts if _key(p.version) == last]
    topic = VERSION.sub(" ", question)
    if profile:
        topic = re.sub(f"{re.escape(profile.name)}|{re.escape(profile.name_zh)}|官方公告", " ", topic, flags=re.I)
    else:
        topic = re.sub(r"全面战争|战锤(?:三|3)|官方公告|total war|warhammer (?:iii|3)", " ", topic, flags=re.I)
    for pattern in (LATEST, BETA, MAIN):
        topic = pattern.sub(" ", topic)
    overview = bool(versions or latest) and not tokens(OVERVIEW.sub(" ", topic))
    if overview and not both and not branch and any(p.branch == "main" for p in posts):
        posts = [p for p in posts if p.branch == "main"]
    ids = {p.id for p in posts}
    return Scope(topic.strip(), {r.id for r in index.records if r.post.id in ids}, overview, both)


def _terms(index: PatchIndex, text: str) -> list[str]:
    """Translate longest terms first so e.g. monstrous infantry stays a unit type."""
    terms = []
    for name in sorted(index.manual.terms, key=len, reverse=True):
        if name in text:
            terms.append(index.manual.terms[name])
            text = text.replace(name, " ")
    if re.search(r"什么时候.{0,5}(?:发|上线)|何时发布", text):
        terms.append("release")
    return terms


def search(index: PatchIndex, question: str, mode: str = "hybrid") -> list[Record]:
    selected = scope(index, question)
    if not selected.allowed or UNSUPPORTED.search(question):
        return []
    if selected.overview:
        records = [index.records[i] for i in sorted(selected.allowed)]
        records.sort(key=lambda r: r.post.branch != "main")
    else:
        terms = _terms(index, selected.topic)
        # A named mode/mechanic is a necessary condition. A match on its faction
        # alone says nothing about the existence of a mode the user asks about.
        for name in re.findall(r"([\u4e00-\u9fff]{2})模式", selected.topic):
            if (name not in index.manual.terms and name + "模式" not in index.manual.terms
                    and not any(name in index.records[i].text_zh for i in selected.allowed)):
                return []
        hits = index.search(selected.topic, terms, mode=mode, limit=80, allowed=selected.allowed)
        # RRF finds candidates in both languages. Boost records containing the actual unit
        # or mechanic: similar-sounding units often share nearly identical patch text.
        english = re.sub(r"[^a-zA-Z' ]", " ", OVERVIEW.sub(" ", selected.topic))
        words = tokens(" ".join([*terms, english]))
        # A bilingual glossary is necessarily incomplete. For unfamiliar terms require
        # a stronger semantic hit than when we also have exact words in the post.
        threshold = 0.50 if words else 0.68

        def score(hit: Hit) -> float:
            if mode != "hybrid":
                return hit.score
            coverage = index.coverage(words, hit.record.id) if words else 0
            main = hit.record.post.branch == "main"
            return hit.score + 0.025 * coverage + 0.045 * hit.cosine + (0.003 if main else 0)

        records = []
        for hit in sorted(hits, key=score, reverse=True):
            overlap = index.coverage(words, hit.record.id) if words else 0
            if mode == "hybrid" and overlap < 0.20 and hit.cosine < threshold:
                continue
            if mode == "vector" and hit.cosine < 0.30:
                continue
            records.append(hit.record)
        # If a named multi-word mechanic matches, keep "pipe GUI" distinct
        # from every other reference to a pipe or a GUI in the same update.
        if index.app_id in PROFILES:
            names = [name.casefold() for name in PROFILES[index.app_id].aliases
                     if " " in name and (name in terms or name.casefold() in selected.topic.casefold())]
            exact = [r for r in records if any(name in r.text.casefold() for name in names)]
            records = exact or records
    if selected.both and records:
        other = next((r for r in records if r.post.branch != records[0].post.branch), None)
        if other:
            records.remove(other)
            records.insert(1, other)
    return records
