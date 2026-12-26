"""Answer a question from the indexed changes, or say that the posts don't cover it.

Nothing here writes free text about the game. Every statement is a version, a date or a
quote taken from a stored post, so an answer can be wrong about *which* change was meant,
but it cannot invent one.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
import re

import numpy as np

from app.services.patch_notes.glossary import has_han
from app.services.patch_notes import warhammer, warhammer_import
from app.services.patch_notes.index import Hit, PatchIndex, Post, Record
from app.services.patch_notes.knowledge import PROFILES
from app.services.patch_notes.parse import plain, version_key
from app.services.patch_notes.phrases import ATTRIBUTES, BRANCHES, KINDS, RARITIES, SECTIONS, VERBS, Asked, Text, counted, listed
from app.services.patch_notes.query import Query, Understander
from app.services.patch_notes.tokens import tokens
from app.services.patch_notes.values import ValueChange, attribute_of

# When is a hit good enough to be the answer? Set on development questions.
# The small embedding model rates "same topic" almost as high as "same fact", so similarity
# alone never suffices: something in the question must also literally be in the change.
MIN_COSINE_EXACT = 0.55  # the change contains every known term or Latin word asked about
MIN_COSINE_NUMBER = 0.35  # it contains the same long number, which is hardly a coincidence
MIN_COSINE_WORDING = 0.55  # neither, but the wording overlaps ...
MIN_COMBINED = 0.95  # ... enough that similarity + overlap reaches this
MIN_COSINE_ABOUT = 0.40  # the rest of a question about a known card resembles one of its changes
MIN_COVERAGE_ALONE = 0.70  # without vectors, this share of the distinctive words must be there
RARE_PHRASE = 6  # a phrase in at most this many changes identifies what they are about
MAYBE_COSINE = 0.60  # not an answer, but worth showing as the closest thing found
SAME_CHANGE = 0.80  # similarity at which a main-branch bullet repeats a beta one


@dataclass
class ShownValue:
    label: Text
    old: Text
    new: Text


@dataclass
class Item:
    """One cited change as shown to the reader."""

    id: int
    version: str | None
    branch: str
    date: str
    url: str
    kind: str
    section: str
    text: str
    text_zh: str
    text_zh_from: str | None = None  # set when the Chinese wording comes from a later post
    shipped_version: str | None = None
    shipped_date: str | None = None
    values: list[ShownValue] = field(default_factory=list)
    repeats_beta: bool = False  # a main-branch summary of changes already listed from the beta


@dataclass
class CurrentValue:
    label: Text
    value: Text
    since: str | None
    attribute: str | None
    item_id: int


@dataclass
class BranchState:
    """The last values the posts state for one branch."""

    branch: str
    version: str
    values: list[CurrentValue]
    last: Record


@dataclass
class Answer:
    question: str
    status: str  # "answered" | "not_found"
    headline: Text
    when: Text = field(default_factory=Text)  # the dates behind the headline
    detail: Text = field(default_factory=Text)  # what the post says, quoted
    route: str = ""  # "entity" | "version" | "pool" | "free" | "unknown_name"
    items: list[Item] = field(default_factory=list)
    answer_id: int | None = None  # the item the headline is about
    current: list[BranchState] = field(default_factory=list)
    notes: list[Item] = field(default_factory=list)
    related: list[Item] = field(default_factory=list)
    explained: bool = False  # the answer is a developer note rather than a change


# A bullet filed under one verb can also do another thing: "Changed Mirage: reverted back to
# its previous version", or a boss "reworked" into a different boss.
ALSO = {
    "revert": re.compile(r"\brevert(?:ed|ing)?\b", re.I),
    "remove": re.compile(r"\b(?:removed|deprecated|replaced|to a new boss)\b", re.I),
}
# Terms that say what sort of thing is meant rather than what happened to it.
GENERIC_TERMS = {
    "card", "relic", "potion", "event", "enemy", "boss", "character", "mode", "status", "hand",
    "reward", "act", "singleplayer", "multiplayer",
}


def is_kind(record: Record, kind: str) -> bool:
    return record.kind == kind or (
        kind in ALSO and record.kind != "note" and bool(ALSO[kind].search(plain(record.text)))
    )


def _attribute(value: ValueChange) -> str | None:
    return "rarity" if value.old in RARITIES else attribute_of(value.attr)


def _numbers(text: str) -> list[float]:
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]


def _same_amount(one: str, other: str) -> bool:
    """The same numbers, however they are written: "6(8)x2" and "6x2(8x2)"."""
    return set(_numbers(one)) == set(_numbers(other)) if _numbers(one) else one == other


def _shortened(text: str) -> str:
    return text if len(text) <= 180 else text[:178].rstrip() + "……"


class Answerer:
    def __init__(self, index: PatchIndex) -> None:
        self.index = index
        versioned = [p for p in index.posts if p.version]
        self.understander = Understander(
            index.entities, index.manual, [(p.version, p.title) for p in versioned], index.ordinary_words
        )
        self._by_post: dict[int, list[Record]] = defaultdict(list)
        for record in index.records:
            self._by_post[record.post.id].append(record)
        # The beta changes that each main update shipped, in order.
        self._shipped: dict[int, list[Record]] = defaultdict(list)
        for record in sorted(index.records, key=self._order):
            if record.post.shipped_in is not None and record.kind != "note":
                self._shipped[record.post.shipped_in].append(record)
        newest = lambda branch: max(  # noqa: E731
            (p for p in versioned if p.branch == branch), key=lambda p: version_key(p.version), default=None
        )
        self.first: Post = versioned[0]
        self.latest: dict[str, Post] = {b: p for b in BRANCHES if (p := newest(b))}
        self.newest: Post = max(self.latest.values(), key=lambda p: version_key(p.version))

    # ---- presentation -------------------------------------------------------------------

    @staticmethod
    def _version(post: Post) -> str | None:
        return f"v{post.version}" if post.version else None

    def _named(self, post: Post) -> Text:
        version = self._version(post)
        return Text(version, version) if version else Text("无版本号的正式版修复", "an unversioned hotfix")

    def _item(self, record: Record, repeats: set[int] = frozenset()) -> Item:
        shipped = record.post.shipped_in
        main = self.index.posts[shipped] if shipped is not None else None
        chinese, chinese_from = self._chinese(record)
        return Item(
            id=record.id,
            version=self._version(record.post),
            branch=record.post.branch,
            date=record.post.date,
            url=record.post.url,
            kind=record.kind,
            section=record.section,
            text=plain(record.text),
            text_zh=plain(chinese),
            text_zh_from=chinese_from,
            shipped_version=self._version(main) if main else None,
            shipped_date=main.date if main else None,
            values=[ShownValue(self._label(v), self._amount(v.old), self._amount(v.new)) for v in record.values],
            repeats_beta=record.id in repeats,
        )

    def _chinese(self, record: Record) -> tuple[str, str | None]:
        """Official Chinese wording, and the version it was published with if not this one.

        Many betas were only announced in English, but the main update that shipped the change
        restates it in Chinese. Same subject and same numbers means it is the same change.
        """
        if record.text_zh or record.post.shipped_in is None or not record.subjects:
            return record.text_zh, None
        numbers = Counter(re.findall(r"\d+", plain(record.text)))
        for other in self._by_post[record.post.shipped_in]:
            if (
                other.text_zh
                and other.kind == record.kind
                and other.subjects == record.subjects
                and Counter(re.findall(r"\d+", plain(other.text))) == numbers
            ):
                return other.text_zh, self._version(other.post)
        return "", None

    @staticmethod
    def _label(value: ValueChange) -> Text:
        """The attribute's usual name, or the post's own wording for something more specific."""
        general = _attribute(value)
        if general and (general == "rarity" or value.attr.removesuffix(" gain") == general):
            return ATTRIBUTES[general]
        return Text(value.attr, value.attr)

    @staticmethod
    def _amount(text: str) -> Text:
        return RARITIES.get(text, Text(text, text))

    def _dated(self, post: Post) -> Text:
        name = self._named(post)
        return Text(f"{name.zh}（{post.date}）", f"{name.en} ({post.date})")

    def _when(self, record: Record) -> Text:
        """When the change reached each branch: "2026-08-14 先在测试版出现，2026-11-17 随 v0.111.1 进入正式版。" """
        post = record.post
        if post.branch == "main":
            return Text(f"{post.date} 在正式版更新。", f"Released on the main branch on {post.date}.")
        if post.shipped_in is None:
            return Text(f"{post.date} 在测试版出现，还没有进入正式版。", f"In the beta since {post.date}, not on the main branch yet.")
        main = self.index.posts[post.shipped_in]
        return Text(
            f"{post.date} 先在测试版出现，{main.date} 随 v{main.version} 进入正式版。",
            f"In the beta from {post.date}, on the main branch from {main.date} with v{main.version}.",
        )

    def _name(self, entity_id: int) -> Text:
        entity = self.index.entities[entity_id]
        name = entity.name.rstrip("+")
        return Text(f"{entity.zh[0]}（{name}）" if entity.zh else name, name)

    def _summary(self, record: Record, attributes: list[str], wording: str = "") -> Text:
        """The numbers if the post gives them, else the first line of the post's wording."""
        values = [v for v in record.values if not attributes or _attribute(v) in attributes][:3]
        if values and all(has_han(self._label(v).zh) for v in values):
            changes = [(self._label(v), self._amount(v.old), self._amount(v.new)) for v in values]
            english = ", ".join(f"{a.en} {old.en} → {new.en}" for a, old, new in changes)
            return Text(
                "，".join(f"{a.zh} {old.zh} → {new.zh}" for a, old, new in changes),
                english[0].upper() + english[1:],
            )

        def first_line(text: str) -> str:
            lines = plain(text).split("\n")
            joined = lines[0] + (" " + lines[1].strip(" -") if len(lines) > 1 and len(lines[0]) < 40 else "")
            return _shortened(joined)

        return Text(first_line(self._chinese(record)[0] or wording or record.text), first_line(record.text))

    def _wording(self, record: Record) -> Text:
        flat = lambda text: plain(text).replace("\n", " ")  # noqa: E731
        return Text(flat(self._chinese(record)[0] or record.text), flat(record.text))

    @property
    def coverage(self) -> Text:
        first, last = self.first, self.newest
        return Text(
            f"已收录 v{first.version}（{first.date}）到 v{last.version}（{last.date}）的官方补丁公告。",
            f"This covers the official patch notes from v{first.version} ({first.date}) to v{last.version} ({last.date}).",
        )

    # ---- version logic ------------------------------------------------------------------

    def _repeats(self, records: list[Record]) -> set[int]:
        """Main-branch entries that restate a beta change shipping in the same update, when both
        are among `records`."""
        among = {r.id for r in records}
        repeats = set()
        for record in records:
            if record.post.branch != "main" or record.kind == "note":
                continue
            # All of them, since `records` may leave out the one that set the final value.
            told = [
                r for r in self._shipped[record.post.id]
                if r.section == record.section and (r.subjects & record.subjects or not record.subjects)
            ]
            if any(r.id in among for r in told) and self._ends_the_same(record, told):
                repeats.add(record.id)
        return repeats

    def _ends_the_same(self, record: Record, earlier: list[Record]) -> bool:
        """False when the values differ from where the earlier changes left them, which makes it
        a further change. A recap may sum several changes up, so only the end counts."""

        def ends(changes: list[Record]) -> dict[str, str]:
            found: dict[str, str] = {}
            for change in changes:
                found |= {self._label(v).en: v.new for v in change.values}
                found |= {ATTRIBUTES[a].en: value for a, value in change.final.items()}
            return found

        # An entry about several cards does not say which value belongs to which.
        now = ends([record] if len(record.subjects) == 1 else [])
        before = ends([r for r in earlier if r.subjects == record.subjects])
        if not now or not before:
            return True
        if shared := now.keys() & before.keys():
            return all(_same_amount(now[label], before[label]) for label in shared)
        # "Weak application" and "Weak" are worded differently, a cost and a rarity are different things.
        about, about_before = ({attribute_of(label) for label in labels} - {None} for labels in (now, before))
        return not about or not about_before or bool(about & about_before)

    @staticmethod
    def _order(record: Record) -> tuple[int, int]:
        return record.post.timestamp, record.id

    def _state(self, records: list[Record], repeats: set[int], branch: str) -> BranchState | None:
        """Last announced values on a branch.

        The main branch only ever receives beta changes through a main update, and that
        update's own summary wins where both describe the same value.
        """
        track = []
        for r in records:
            if r.kind == "note" or r.section not in ("balance", "text"):
                continue
            if branch == "beta":
                # Betas continue from the main update with the nearest lower version.
                track.append((version_key(r.post.version or "0"), r.post.branch == "main", r))
            elif r.post.branch == "main":
                track.append((version_key(r.post.version or "0"), True, r))
            elif r.post.shipped_in is not None:
                track.append((version_key(self.index.posts[r.post.shipped_in].version), False, r))
        if not track or branch not in self.latest:
            return None
        track.sort(key=lambda t: (t[0], t[1], self._order(t[2])))
        values: dict[str, CurrentValue] = {}
        for _, _, r in track:
            # A main update's recap of a beta rework already includes the later tweaks.
            if r.kind in ("rework", "revert") and r.id not in repeats:
                values.clear()
            elif not r.values and re.search(r"no longer|swapped", r.text, re.I):
                # "no longer gives additional damage" makes the last damage number obsolete.
                values = {
                    label: v for label, v in values.items()
                    if not (v.attribute and self._mentions(r, v.attribute))
                }
            reached = r.post
            if branch == "main" and r.post.shipped_in is not None:
                reached = self.index.posts[r.post.shipped_in]
            stated = [(self._label(v), self._amount(v.new), _attribute(v)) for v in r.values]
            stated += [(ATTRIBUTES[a], self._amount(value), a) for a, value in r.final.items()]
            for label, value, attribute in stated:
                same = values.get(label.en)
                # A main update restating a beta value does not make the value newer.
                since = same.since if same and same.value == value else self._version(reached)
                values[label.en] = CurrentValue(label, value, since, attribute, r.id)
        return BranchState(branch, f"v{self.latest[branch].version}", list(values.values()), track[-1][2])

    # ---- routes -------------------------------------------------------------------------

    def answer(self, question: str) -> Answer:
        if self.index.app_id == warhammer_import.APP_ID or self.index.app_id in PROFILES:
            return self._release_notes(question)
        query = self.understander.parse(question)
        if query.unknown_versions and not query.versions:
            return self._unknown_version(query)
        self._settle_characters(query)
        if name := self._unrecognised_name(query):
            return Answer(question, "not_found", Text(
                f"没认出“{name}”是哪张牌或哪件遗物，官方补丁公告的中文版里没有这个名字。可以换成英文名再问一次。",
                f"“{name}” is not a card or relic named in the official patch notes. Try its other official name.",
            ), route="unknown_name")
        if query.entities:
            if not self._is_really_free_text(query):
                return self._about_entity(query)
            answer = self._free_text(replace(query, entities=[]))
            return answer if answer.status == "answered" else self._about_entity(query)
        narrowed = query.kinds or query.sections or query.pools
        if query.versions and len(query.residue) < (4 if narrowed else 2):
            return self._about_version(query)
        if query.pools and len(query.residue) < 2 and not query.terms:
            return self._about_pool(query)
        return self._free_text(query)

    def _release_notes(self, question: str) -> Answer:
        records = warhammer.search(self.index, question)
        if not records:
            if profile := PROFILES.get(self.index.app_id):
                return Answer(question, "not_found", Text(
                    f"已收录的《{profile.name_zh}》官方补丁没有足够依据。可以换个机制或版本号试试。",
                    f"No sufficient evidence in the indexed {profile.name} patch notes. Try a mechanic or version.",
                ), route="free")
            return Answer(question, "not_found", Text(
                "已收录的《战锤 3》官方补丁没有足够依据。可以换个兵种名、机制或版本号试试。",
                "No sufficient evidence in the indexed Warhammer III patch notes. Try a unit, mechanic or version.",
            ), route="free")
        best = records[0]
        overview = warhammer.scope(self.index, question).overview
        # A hotfix may keep the version of the original release. Include
        # both posts on that version's timeline, preserving each citation.
        grouped = overview and all((r.post.version, r.post.branch) == (best.post.version, best.post.branch)
                                   for r in records)
        selected = records if grouped else records[:8]
        items = []
        for record in selected:
            item = self._item(record)
            item.section = record.group or record.section
            shipped = record.post.shipped_in
            if shipped is not None and not any(r.text == record.text for r in self._by_post[shipped]):
                # The release was promoted. This particular change may not have shipped unchanged.
                item.shipped_version = item.shipped_date = None
            items.append(item)
        if grouped:
            branch = BRANCHES[best.post.branch]
            title = Text(f"{self._version(best.post)} {branch.zh}公告", f"{self._version(best.post)} {branch.en} notes")
        else:
            title = Text("官方公告中的相关改动", "Relevant changes in the official notes")
        when = Text(f"最相关的记录来自 {self._version(best.post)}，发布于 {best.post.date}。仅反映公告所述版本。",
                    f"Best match: {self._version(best.post)}, published {best.post.date}. Applies to the cited version.")
        if overview and not grouped:
            branches = {r.post.branch: r.post for r in selected}
            beta, main = branches.get("beta"), branches.get("main")
            if beta and main and beta.shipped_in == main.id:
                when = Text(f"v{main.version} 于 {beta.date} 开放测试，{main.date} 正式发布。",
                            f"v{main.version} entered beta on {beta.date} and went live on {main.date}.")
        return Answer(
            question, "answered", title, route="version" if grouped else "free",
            when=when, items=items, answer_id=best.id,
        )

    def _settle_characters(self, query: Query) -> None:
        """愚者 is both a character and its card pool. "When was it added" means the character;
        any other change to it means a change to its cards."""
        for entity in list(query.entities):
            for zh in self.index.entities[entity].zh:
                pool = next((p for p, names in self.index.manual.pools.items() if zh in names), None)
                if pool and not {"add", "remove"} & set(query.kinds):
                    query.entities.remove(entity)
                    query.pools.append(pool)
                    break

    def _unrecognised_name(self, query: Query) -> str | None:
        """The name in "《大结局》" or "大结局这张牌" when it matched nothing we know."""
        if query.entities or query.pools:
            return None
        match = re.search(r"[《“「]([^》”」]{1,40})[》”」]", query.text) or re.match(
            r"((?:(?![的给从让把被])[\u4e00-\u9fff]){2,8}?)(?:这张|这个|这件)?"
            r"(?:卡牌|牌|卡|遗物|药水)(?:什么|啥|哪|现|是|被|为|有)",
            query.text,
        )
        if match:
            return match[1] if match[1] not in ("这", "这张", "哪张", "哪些") else None
        # "某某的伤害": the owner of a stat is a name, unless the posts use it as a plain word.
        owner = re.match(r"([\u4e00-\u9fff]{2,8}?)(?:现在)?的", query.text) if query.attrs else None
        if owner and not any(owner[1] in r.text_zh for r in self.index.records):
            return owner[1]
        return None

    def _is_really_free_text(self, query: Query) -> bool:
        """True when a "name" is just an ordinary word in a question about something else.

        同步 is a card, but "存档同步的 bug 什么时候修的" is about save files. If a short name
        comes with other unexplained words, see whether the best match concerns that card.
        """
        names = [z for e in query.entities for z in self.index.entities[e].zh]
        in_text = [z for z in names if z in query.text]
        # At the start of the question, or right after a particle, it is the topic.
        if any(re.search(rf"(?:^|[^\u4e00-\u9fff]|[把对的给和]){re.escape(z)}", query.text) for z in in_text):
            return False
        marked = re.search(r"[《“「\"]|卡牌|这张|遗物|张牌", query.text)
        if marked or len(query.residue) + len(query.terms) < 2:
            return False
        if any(len(z) >= 3 for z in in_text) or not in_text:
            return False
        hits = self.index.search(query.core, [t.replace("|", " ") for t in query.terms], 3)
        wanted = set(query.entities)
        return not any(wanted & (h.record.subjects | h.record.mentions) for h in hits)

    def _unknown_version(self, query: Query) -> Answer:
        wanted = query.unknown_versions[0]
        major = wanted.startswith("#")
        label = Text(f"大型更新 {wanted}", f"Major Update {wanted}") if major else Text(f"v{wanted}", f"v{wanted}")
        near = Text()
        if not major:
            known = sorted({p.version for p in self.index.posts if p.version}, key=version_key)
            below = [v for v in known if version_key(v) < version_key(wanted)][-1:]
            above = [v for v in known if version_key(v) > version_key(wanted)][:1]
            closest = [f"v{v}" for v in below + above]
            near = Text(f"最接近的是 {' 和 '.join(closest)}。", f"The closest are {' and '.join(closest)}. "
                        if len(closest) > 1 else f"The closest is {closest[0]}. ")
        return Answer(query.text, "not_found", Text(
            f"官方补丁公告里没有 {label.zh}。", f"There are no official patch notes for {label.en}. "
        ) + near, self.coverage, route="version")

    def _about_entity(self, query: Query) -> Answer:
        wanted = set(query.entities)
        subject = listed(self._name(e) for e in query.entities)
        every = [r for r in self.index.records if wanted & (r.subjects | r.mentions)]
        notes = sorted((r for r in every if r.kind == "note"), key=self._order)
        if len(wanted) > 1:
            together = [r for r in every if wanted <= (r.subjects | r.mentions)]
            if together and self._filter(together, query)[0]:
                every = together
        records = [r for r in every if wanted & r.subjects] or [r for r in every if r.kind != "note"]
        records.sort(key=self._order)
        repeats = self._repeats(records)
        timeline = [self._item(r, repeats) for r in records]
        # A crash or a missing image that involved the card is not part of its history.
        history = [i for i in timeline if i.section == "balance"] or timeline
        base = Answer(query.text, "answered", Text(), route="entity", items=history)
        base.related = [i for i in timeline if i not in history]
        base.notes = [self._item(r) for r in notes]
        base.current = [s for b in BRANCHES if (s := self._state(records, repeats, b))]

        matching, asked = self._filter(records, query)
        if query.why:
            answer = self._entity_why(base, query, subject, matching or records, notes, repeats)
            # "为什么没法变 0 费了，什么时候改的" can still be told when.
            if answer.status == "answered" or not query.when:
                return answer
            base.status = "answered"
        if asked and not matching:
            return self._entity_without(base, query, subject, asked, records, repeats)
        if query.current:
            return self._entity_current(base, query, subject, records)
        if not records:
            base.status = "not_found" if not notes else "answered"
            base.explained = bool(notes)
            base.headline = Text(
                f"官方补丁公告没有改动过{subject.zh}，只在开发者说明里提到过。",
                f"The official patch notes only mention {subject.en} in a developer note, not in a change.",
            ) if notes else Text(
                f"官方补丁公告里没有{subject.zh}的改动记录。",
                f"The official patch notes contain no changes to {subject.en}.",
            )
            return base

        own = [r for r in matching if r.id not in repeats] or matching
        if not asked and len(wanted) == 1 and self._is_beside_the_point(query, records):
            base.status = "not_found"
            base.headline = Text(
                f"没能把这个问题和{subject.zh}的某一条改动对上。公告里关于它的改动一共 {len(own)} 次，列在下面，可以直接对照。",
                f"None of the changes to {subject.en} clearly matches this question. "
                f"The patch notes list {counted(len(own), 'change')} to it, shown below.",
            )
            return base
        # Someone asking when a card changed means the card, not a crash that involved it.
        if "fix" not in query.kinds:
            own = [r for r in own if r.section == "balance"] or own
        chosen = own[0] if query.position == "first" else own[-1]
        specific = len(query.residue) >= 2
        if specific and len(own) > 1:
            # A main update sometimes words a change more plainly than the beta did.
            ids = {r.id for r in matching if r in own or r.section == own[0].section}
            hits = self.index.search(query.core, self._extra(query), 1, allowed=ids)
            chosen = self._origin(hits[0].record) if hits else chosen
        if len(wanted) > 1 and (origin := self._origin(chosen)) not in own:
            # The beta post may have left one of the names unmarked.
            chosen = origin
            known = self._repeats([*own, origin])
            own = sorted((r for r in [*own, origin] if r.id not in known), key=self._order)
            timeline.append(self._item(origin))

        version, kind, what = self._named(chosen.post), KINDS[chosen.kind], asked.noun + asked.tail
        first = query.position == "first"
        if len(own) == 1 and asked.verb:
            base.headline = Text(
                f"{subject.zh}在 {version.zh} {asked.verb.zh}。", f"{subject.en} was {asked.verb.en} in {version.en}."
            )
        elif len(own) == 1:
            base.headline = Text(
                f"{subject.zh}{asked.zh_link}{asked.zh_change}在 {version.zh}。", f"The {what} to {subject.en} is in {version.en}."
            )
        elif specific:
            base.headline = Text(
                f"{subject.zh}相关的{asked.zh_change}在 {version.zh}。", f"The closest {what} to {subject.en} is in {version.en}."
            )
        elif asked:
            base.headline = Text(
                f"{subject.zh}有 {len(own)} 次{asked.zh_change}，{'第一次' if first else '最近一次'}在 {version.zh}。",
                f"{subject.en} has {counted(len(own), asked.noun)}{asked.tail}, "
                f"the {'first' if first else 'latest'} in {version.en}.",
            )
        else:
            base.headline = Text(
                f"{subject.zh}改过 {len(own)} 次，{'第一次' if first else '最近一次'}是 {version.zh} 的{kind.zh}。",
                f"{subject.en} has changed {len(own)} times, {'first' if first else 'most recently'} "
                f"with the {kind.en} in {version.en}.",
            )
        if query.why:
            base.headline += Text("公告没有解释原因。", " The patch notes do not explain why.")
        base.when, base.answer_id = self._when(chosen), chosen.id
        base.detail = self._summary(chosen, query.attrs)
        kept = {r.id for r in own}
        if len(wanted) == 1 and chosen.section == "balance":
            # Show the change among all the others to the same card, not on its own.
            kept |= {r.id for r in records if r.section == "balance" and r.id not in repeats}
        base.related = [i for i in timeline if i.id not in kept]
        base.items = sorted((i for i in timeline if i.id in kept), key=lambda i: i.id)
        return base

    def _is_beside_the_point(self, query: Query, records: list[Record]) -> bool:
        """True when what the question says about the card is in none of its changes, neither
        in the same words nor in similar ones.

        "招架什么时候联动其他游戏" names a real card, but listing its latest change as the answer
        would be wrong. The name is left out of the comparison, since every change has it.
        """
        words = [w.lower() for w in query.literals]
        for run in re.findall(r"[\u4e00-\u9fff]+", query.residue):
            words += [run[i : i + 2] for i in range(len(run) - 1)]
        written = " ".join(f"{r.text} {r.text_zh}" for r in records).lower()
        if not words or any(w in written for w in words):
            return False
        rest = query.core
        for entity in query.entities:
            for name in [*self.index.entities[entity].zh, self.index.entities[entity].name]:
                rest = re.sub(re.escape(name), "", rest, flags=re.I)
        cosines = self.index.cosines([rest])
        return max(cosines[r.id] for r in records) < MIN_COSINE_ABOUT

    def _filter(self, records: list[Record], query: Query) -> tuple[list[Record], Asked]:
        """Keep the records the question asks for, and say in words what that is."""
        out, zh, noun, tail = records, "", [], ""
        if query.versions:
            out = [r for r in out if r.post.version in query.versions]
            label = "/".join(f"v{v}" for v in query.versions)
            zh, noun = f"{label} ", [label]
        if query.branch and not query.current:
            out = [
                r for r in out
                if r.post.branch == query.branch or (query.branch == "main" and r.post.shipped_in is not None)
            ]
        if query.attrs:
            stated = [r for r in out if any(_attribute(v) in query.attrs for v in r.values)]
            reworded = [
                r for r in out
                if (r.kind == "rework" or not stated)
                and r.section in ("balance", "text")
                and any(self._mentions(r, a) for a in query.attrs)
            ]
            elsewhere = [r for r in out if any(self._mentions(r, a) for a in query.attrs)]
            found = [*stated, *reworded] or elsewhere
            out = sorted({r.id: r for r in found}.values(), key=self._order)
            zh += "、".join(ATTRIBUTES[a].zh for a in query.attrs)
            noun.append("/".join(ATTRIBUTES[a].en for a in query.attrs))
        asked_already = GENERIC_TERMS | {w for a in ATTRIBUTES for w in [a, *a.split()]}
        specific = [t for t in query.terms if t not in asked_already]
        if query.entities and specific and all(t.capitalize() in RARITIES for t in specific):
            out = [r for r in out if all(self._mentions(r, t) for t in specific)]
            if "rarity" not in query.attrs:
                zh += ATTRIBUTES["rarity"].zh
                noun.append(ATTRIBUTES["rarity"].en)
        elif specific and query.entities:
            out = [r for r in out if all(self._mentions(r, t) for t in specific)]
            zh += "与" + "、".join(self._term_zh(t) for t in specific) + "有关的"
            tail = " involving " + ", ".join(t.split("|")[0] for t in specific)
        if query.target_pools:
            out = [r for r in out if self._in_pool(r, query.target_pools)]
            zh += f"改成{'、'.join(self._pool_name(p).zh for p in query.target_pools)}牌的"
            tail += f" into the {' or '.join(query.target_pools)} pool"
        if query.direction:
            out = [r for r in out if self._moves(r, query.direction, query.attrs)]
            zh += "提高" if query.direction == "up" else "降低"
            noun.append("increase" if query.direction == "up" else "decrease")
        if query.kinds:
            out = [r for r in out if any(is_kind(r, k) for k in query.kinds)]
            zh += "、".join(KINDS[k].zh for k in query.kinds)
            noun.append("/".join(KINDS[k].en for k in query.kinds))
        if not query.kinds and not query.direction:
            zh += "改动" if zh else ""
            noun.append("change")
        only_kind = len(query.kinds) == 1 and zh == KINDS[query.kinds[0]].zh and not tail
        return out, Asked(zh.strip(), " ".join(noun), tail, VERBS.get(query.kinds[0]) if only_kind else None)

    @staticmethod
    def _mentions(record: Record, term: str) -> bool:
        """All words of a term, or of any one of its "a|b" alternatives."""
        if term == "ascension" and re.search(r"\bA\d+\b", record.text):
            return True
        words = set(tokens(plain(record.text)))
        return any(set(tokens(option)) <= words for option in term.split("|"))

    def _term_zh(self, term: str) -> str:
        return next((zh for zh, en in self.index.manual.terms.items() if en == term), term)

    @staticmethod
    def _moves(record: Record, direction: str, attributes: list[str]) -> bool:
        rarity = ["Basic", "Common", "Uncommon", "Rare"]
        for v in record.values:
            if attributes and _attribute(v) not in attributes:
                continue
            if v.old in rarity and v.new in rarity:
                delta = rarity.index(v.new) - rarity.index(v.old)
            else:
                old, new = _numbers(v.old), _numbers(v.new)
                if not old or not new:
                    continue
                delta = sum(new) / len(new) - sum(old) / len(old)
            if delta > 0 if direction == "up" else delta < 0:
                return True
        return False

    def _entity_without(
        self, base: Answer, query: Query, subject: Text, asked: Asked, records: list[Record], repeats: set[int]
    ) -> Answer:
        own = [r for r in records if r.id not in repeats]
        balance = [r for r in own if r.section == "balance"]
        base.status = "not_found"
        base.headline = Text(
            f"官方补丁公告里没有找到{subject.zh}{asked.zh_link}{asked.zh}记录。",
            f"The official patch notes contain no {asked.noun}{asked.tail} to {subject.en}.",
        )
        if balance:
            last = balance[-1]
            version, kind = self._dated(last.post), KINDS[last.kind]
            base.headline += Text(
                f"它有 {len(balance)} 次其他改动，最近一次是 {version.zh}的{kind.zh}。",
                f" It has {counted(len(balance), 'other change')}, most recently a {kind.en} in {version.en}.",
            )
        elif own:
            base.headline += Text(
                "公告只在修复、美术或界面条目里提到过它。", " They only mention it under fixes, art or interface changes."
            )
        if "add" in query.kinds:
            base.headline += Text(
                f"补丁公告从 v{self.first.version} 开始，首发就有的内容不会出现在里面。",
                f" The notes start at v{self.first.version}, so they do not list what the game launched with.",
            )
        base.related, base.items = [*base.items, *base.related], []
        return base

    def _entity_why(
        self, base: Answer, query: Query, subject: Text, matching: list[Record], notes: list[Record], repeats: set[int]
    ) -> Answer:
        # An explanation can come with the change itself or in the newsletter-style intro.
        posts = {r.post.id for r in matching}
        close = [n for n in notes if n.post.id in posts] or notes
        if not close:
            last = [r for r in matching if r.id not in repeats][-1:] or matching[-1:]
            base.status = "not_found"
            base.headline = Text(
                f"官方公告没有解释{subject.zh}为什么改动。", f"The official patch notes do not explain the changes to {subject.en}."
            )
            if last:
                version = self._dated(last[0].post)
                base.headline += Text(
                    f"只写了改动本身，最近一次在 {version.zh}。", f" They only state them, most recently in {version.en}."
                )
            return base
        if len(close) > 1:
            hits = self.index.search(query.core, self._extra(query), 1, allowed={n.id for n in close})
            close = [hits[0].record] if hits else close[-1:]
        note = close[0]
        version = self._named(note.post)
        base.explained = True
        base.headline = Text(
            f"开发者在 {version.zh} 的公告里解释过{subject.zh}。", f"The developers explained {subject.en} in {version.en}."
        )
        base.when = self._when(note)
        base.detail = Text(
            self._quote(note.text_zh or note.text, query.entities), self._quote(note.text, query.entities)
        )
        base.notes.sort(key=lambda i: i.id != note.id)
        return base

    @staticmethod
    def _sentences(text: str) -> list[str]:
        return re.findall(r".+?(?:[。！？]|[.!?]+(?=\s|$)|$)\s*", text, flags=re.S)

    def _quote(self, text: str, entities: list[int]) -> str:
        """The sentences of a long note that mention the subject, plus the one after."""
        sentences = self._sentences(plain(text))
        names = [n for e in entities for n in [*self.index.entities[e].zh, self.index.entities[e].name]]
        keep = {j for i, s in enumerate(sentences) if any(n in s for n in names) for j in (i, i + 1)}
        return "".join([s for i, s in enumerate(sentences) if i in keep] or sentences[:2]).strip()

    def _excerpt(self, record: Record, query: Query) -> Text:
        """The sentence of a long paragraph that contains what was asked about."""
        if record.kind != "note":
            return Text()
        exact = [t for t in query.terms if t not in GENERIC_TERMS] + query.literals

        def best(text: str, words: list[str]) -> str:
            sentences = self._sentences(plain(text))
            counts = [len(set(tokens(s)) & set(words)) for s in sentences]
            return sentences[counts.index(max(counts))].strip() if counts and max(counts) else ""

        chinese = best(record.text_zh, [w for w in tokens(query.core) if has_han(w)])
        english = best(record.text, [w for t in [*exact, query.core] for w in tokens(t)])
        return Text(chinese or english, english or chinese) if chinese or english else Text()

    def _entity_current(self, base: Answer, query: Query, subject: Text, records: list[Record]) -> Answer:
        states = [s for s in base.current if query.branch in (None, s.branch)]
        if query.attrs:
            states = [replace(s, values=[v for v in s.values if v.attribute in query.attrs]) for s in states]
        shown = [s for s in states if s.values]
        asked = listed(ATTRIBUTES[a] for a in query.attrs)
        if shown:
            what = asked if len(query.attrs) == 1 else Text("数值", "values")

            def stated(state: BranchState) -> Text:
                named = [(v.label if v.label != what else Text(), v.value) for v in state.values]
                return Text(
                    "，".join(f"{label.zh} {value.zh}".strip() for label, value in named),
                    ", ".join(f"{label.en} {value.en}".strip() for label, value in named),
                )

            lines = [stated(s) for s in shown]
            if len(set(lines)) == 1 and len(shown) == len(self.latest):
                values = lines[0]
            else:
                values = Text(
                    "；".join(f"{BRANCHES[s.branch].zh} {line.zh}" for s, line in zip(shown, lines, strict=True)),
                    "; ".join(f"{line.en} on the {s.branch} branch" for s, line in zip(shown, lines, strict=True)),
                )
            base.headline = Text(
                f"{subject.zh}现在的{what.zh}：{values.zh}。", f"The current {what.en} of {subject.en}: {values.en}."
            )
            since = Text()
            if all(len({v.since for v in s.values}) == 1 for s in shown):
                since = Text(
                    "，".join(f"{BRANCHES[s.branch].zh}从 {s.values[0].since} 起" for s in shown) + "。",
                    ", ".join(f"since {s.values[0].since} on the {s.branch} branch" for s in shown).capitalize() + ". ",
                )
            base.when = since + Text("以公告最后一次写明的数值为准。", "These are the last values the patch notes state.")
            basis = max(v.item_id for s in shown for v in s.values)
        elif states and not query.attrs:
            record = states[-1].last
            version, basis = self._named(record.post), record.id
            base.headline = Text(
                f"{subject.zh}最近一次改动在 {version.zh}。", f"The latest change to {subject.en} is in {version.en}."
            )
            base.when, base.detail = self._when(record), self._wording(record)
        elif worded := [
            r for r in records
            if r.section in ("balance", "text") and any(self._mentions(r, a) for a in query.attrs)
        ]:
            # Card text quoted in a rework gives the number without an "old → new" pair.
            version, basis = self._named(worded[-1].post), worded[-1].id
            base.headline = Text(
                f"公告最后一次写到{subject.zh}的{asked.zh}是在 {version.zh}。",
                f"The patch notes last mention the {asked.en} of {subject.en} in {version.en}.",
            )
            base.when, base.detail = self._when(worded[-1]), self._wording(worded[-1])
        else:
            what = asked or Text("数值", "values")
            base.status = "not_found"
            base.headline = Text(
                f"官方补丁公告没有写过{subject.zh}现在的{what.zh}。公告只记录改动，没改过的数值查不到。",
                f"The official patch notes never state the current {what.en} of {subject.en}. "
                "They only record changes, not values that stayed the same.",
            )
            return base
        base.answer_id = self._first_told([*base.items, *base.related], basis)
        if chosen := next((i for i in base.related if i.id == base.answer_id), None):
            base.items = sorted([*base.items, chosen], key=lambda i: i.id)
            base.related.remove(chosen)
        return base

    @staticmethod
    def _first_told(items: list[Item], item_id: int) -> int:
        """The beta entry for a main-branch one that only repeats it."""
        item = next(i for i in items if i.id == item_id)
        beta = [i.id for i in items if item.repeats_beta and i.shipped_version == item.version and not i.repeats_beta]
        return max(beta, default=item_id)

    def _about_version(self, query: Query) -> Answer:
        records = [r for r in self.index.records if r.post.version in query.versions]
        total = sum(r.kind != "note" for r in records)
        if query.pools:
            records = [r for r in records if self._in_pool(r, query.pools)]
        if query.sections:
            records = [r for r in records if r.section in query.sections]
        if query.kinds:
            records = [r for r in records if any(is_kind(r, k) for k in query.kinds)]
        if query.attrs:
            records = [r for r in records if any(_attribute(v) in query.attrs for v in r.values)]
        shown = [r for r in records if r.kind != "note"]
        posts = [p for p in self.index.posts if p.version in query.versions]
        where = listed(Text(v, v) for v in dict.fromkeys(f"v{p.version}" for p in posts))
        when = Text(
            "，".join(f"{p.date} 发布到{BRANCHES[p.branch].zh}" for p in posts) + "。",
            ", ".join(f"{p.date} on the {p.branch} branch" for p in posts) + ".",
        )
        limits = [
            listed(self._pool_name(p) for p in query.pools), listed(SECTIONS[s] for s in query.sections),
            listed(ATTRIBUTES[a] for a in query.attrs), listed(KINDS[k] for k in query.kinds),
        ]
        zh = "".join(limit.zh for limit in limits)
        zh = zh if query.kinds else f"{zh}改动"
        noun = " ".join(limit.en for limit in limits if limit) + ("" if query.kinds else " change")
        noun = noun.strip()
        if not shown:
            return Answer(query.text, "not_found", Text(
                f"{where.zh} 的公告里没有{zh}记录。这份公告一共有 {total} 条改动。",
                f"The notes for {where.en} contain no {noun}. They list {counted(total, 'change')} in all.",
            ), when, route="version")
        order = {s: i for i, s in enumerate(SECTIONS)}
        shown.sort(key=lambda r: (order[r.section], r.id))
        counts = Counter(r.section for r in shown)
        split = Text(
            "：" + "，".join(f"{SECTIONS[s].zh} {n} 条" for s, n in counts.items()),
            ": " + ", ".join(f"{n} under {SECTIONS[s].en}" for s, n in counts.items()),
        ) if len(counts) > 1 else Text()
        return Answer(
            query.text, "answered",
            Text(
                f"{where.zh} 的公告里有 {len(shown)} 条{zh}{split.zh}。",
                f"The notes for {where.en} list {counted(len(shown), noun)}{split.en}.",
            ),
            when,
            items=[self._item(r) for r in shown],
            notes=[self._item(r) for r in records if r.kind == "note" and r.section == "balance"],
            route="version",
        )

    def _pool_name(self, pool: str) -> Text:
        return Text(self.index.manual.pools[pool][0], pool)

    @staticmethod
    def _in_pool(record: Record, pools: list[str]) -> bool:
        group = record.group.lower()
        return any(p.lower().removesuffix(" & relics").rstrip("s") in group for p in pools)

    def _about_pool(self, query: Query) -> Answer:
        name = listed(self._pool_name(p) for p in query.pools)
        records = [
            r for r in self.index.records
            if r.kind != "note" and self._in_pool(r, query.pools) and (r.section == "balance" or "fix" in query.kinds)
        ]
        records, asked = self._filter(records, query)
        repeats = self._repeats(records)
        own = [r for r in records if r.id not in repeats]
        noun = asked.noun if asked else "balance change"
        if not own:
            return Answer(query.text, "not_found", Text(
                f"官方补丁公告里没有{name.zh}的{asked.zh or '改动'}记录。",
                f"The official patch notes contain no {noun} for {name.en}.",
            ), route="pool")
        posts = sorted({r.post.id for r in own}, key=lambda i: self.index.posts[i].timestamp)
        first = query.position == "first"
        target = posts[0] if first else posts[-1]
        chosen = [r for r in own if r.post.id == target]
        version = self._named(chosen[0].post)
        return Answer(
            query.text, "answered",
            Text(
                f"{name.zh}的{asked.zh or '平衡改动'}出现在 {len(posts)} 个版本里，"
                f"{'第一次' if first else '最近一次'}是 {version.zh}，共 {len(chosen)} 条。",
                f"{counted(len(posts), 'version')} contain{'s' if len(posts) == 1 else ''} a {noun} for {name.en}. "
                f"The {'first' if first else 'latest'} is {version.en}, with {counted(len(chosen), noun)}.",
            ),
            self._when(chosen[0]),
            items=[self._item(r) for r in chosen],
            related=[self._item(r) for r in own if r.post.id != target],
            route="pool",
        )

    # ---- free text ----------------------------------------------------------------------

    def rank(self, query: Query, mode: str = "hybrid", limit: int = 30) -> list[Hit]:
        allowed = None
        if query.versions:
            allowed = {r.id for r in self.index.records if r.post.version in query.versions}
        return self.index.search(query.core, self._extra(query), limit, mode, allowed)

    def _extra(self, query: Query) -> list[str]:
        """English for what the question names in Chinese; most posts are English only."""
        names = [self.index.entities[e].name for e in query.entities]
        terms = [t.replace("|", " ") for t in query.terms]
        return list(dict.fromkeys([*terms, *query.attrs, *query.pools, *names]))

    def _close(self, hit: Hit, least: float) -> bool:
        """Close in meaning; without vectors, containing most of the distinctive words."""
        if self.index.mode == "keyword":
            return hit.coverage >= MIN_COVERAGE_ALONE
        return hit.cosine >= least

    def _candidates(self, query: Query) -> list[Hit]:
        """Hits good enough to answer with.

        Words we can look up exactly (known terms, Latin words, long numbers) must be there:
        however similar the sentence, a post without "Switch" does not answer a question about
        Switch. Without any such word, only a close match in meaning counts.
        """
        # In an English question every word is Latin, so that alone does not make it a name.
        named = query.literals if has_han(query.core) else [w for w in query.literals if w.isdigit()]
        exact = [t for t in query.terms if t not in GENERIC_TERMS] + named
        if exact:
            holding = {
                r.id for r in self.index.records
                if all(self._mentions(r, t) for t in exact)
                and (not query.versions or r.post.version in query.versions)
            }
            least = MIN_COSINE_NUMBER if any(w.isdigit() for w in query.literals) else MIN_COSINE_EXACT
            hits = self.index.search(query.core, self._extra(query), 30, allowed=holding)
            if good := [h for h in hits if self._close(h, least)]:
                return good
        elif good := self._sharing_a_rare_phrase(query):
            return good
        chinese = has_han(query.core)
        words = [w for w in tokens(query.core) if has_han(w) == chinese]
        if not chinese and not query.literals and not query.terms:
            return []  # "How much does the game cost?" has no word of its own, so anything matches
        good = []
        for hit in self.rank(query):
            if not all(self._mentions(hit.record, name) for name in query.names):
                continue
            overlap = self.index.coverage(words, hit.record.id) if hit.record.text_zh or not chinese else 0.0
            if hit.cosine >= MIN_COSINE_WORDING and hit.cosine + overlap >= MIN_COMBINED:
                good.append(hit)
        return good

    def _sharing_a_rare_phrase(self, query: Query) -> list[Hit]:
        """Changes that contain four or more characters of the question in a row, such as the
        name of a modifier that the posts never set in bold."""
        for size in range(8, 3, -1):
            for run in re.findall(rf"[\u4e00-\u9fff]{{{size},}}", query.core):
                for at in range(len(run) - size + 1):
                    phrase = run[at : at + size]
                    ids = {r.id for r in self.index.records if phrase in r.text_zh}
                    rare = 0 < len(ids) <= RARE_PHRASE
                    if query.versions:
                        ids = {i for i in ids if self.index.records[i].post.version in query.versions}
                    if rare and ids:
                        hits = self.index.search(query.core, self._extra(query), 30, allowed=ids)
                        return [h for h in hits if self._close(h, MIN_COSINE_NUMBER)]
        return []

    def _free_text(self, query: Query) -> Answer:
        good = self._candidates(query)
        if not good:
            close = [h.record for h in self.rank(query) if h.cosine >= MAYBE_COSINE][:3]
            headline = Text("官方补丁公告里没有找到写明这件事的记录。", "The official patch notes do not clearly say this.")
            if close:
                headline += Text(
                    "下面是意思最接近的几条，但它们没有直接回答这个问题。",
                    " The closest entries are below, but they do not answer the question directly.",
                )
            return Answer(
                query.text, "not_found", headline, self.coverage, related=[self._item(r) for r in close], route="free"
            )
        best = max(good[:8], key=lambda h: h.cosine + 0.5 * h.coverage + 8 * h.score)
        if query.introduced:
            best = self._first_mention(good, best)
        record = self._origin(best.record)
        others = [h.record for h in good if h.record.id not in (record.id, best.record.id)]
        others.sort(key=lambda r: r.kind == "note")
        shown = [record] if record is best.record else [record, best.record]
        version = self._named(record.post)
        return Answer(
            query.text, "answered",
            Text(f"最相关的记录在 {version.zh}。", f"The closest entry is in {version.en}."),
            self._when(record),
            self._excerpt(record, query) or self._summary(record, [], best.record.text_zh),
            items=[self._item(r) for r in shown],
            answer_id=record.id,
            related=[self._item(r) for r in others[:6]],
            route="free",
        )

    @staticmethod
    def _first_mention(good: list[Hit], best: Hit) -> Hit:
        """For "when was X added", the earliest close match beats the closest wording.

        Later posts fix and extend a feature, and often describe it in more similar words.
        """
        near = [h for h in good if h.cosine >= best.cosine - 0.15]
        first = min(h.record.post.timestamp for h in near)
        same_post = [h for h in near if h.record.post.timestamp == first]
        # Within that post, prefer a line that announces it over one that fixes it.
        return max(same_post, key=lambda h: (h.record.kind != "fix", h.cosine))

    def _origin(self, record: Record) -> Record:
        """The beta bullet that a main-branch bullet repeats, since that came first."""
        if record.post.branch != "main":
            return record
        candidates = [
            r for r in self.index.records
            if r.post.shipped_in == record.post.id
            and r.section == record.section
            and (r.kind == "note") == (record.kind == "note")
        ]
        similarity = self.index.similarities(record, candidates) if candidates else None
        if similarity is None:
            return record
        closest = int(np.argmax(similarity))
        mine, theirs = set(tokens(record.text)), set(tokens(candidates[closest].text))
        if similarity[closest] >= SAME_CHANGE and len(mine & theirs) >= 0.5 * len(mine):
            return candidates[closest]
        return record
