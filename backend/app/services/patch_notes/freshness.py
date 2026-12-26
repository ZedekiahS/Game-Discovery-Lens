"""Check one passage against the installed WH3 *release* notes. Age alone is not a verdict."""
from dataclasses import dataclass, field
from functools import lru_cache
import re

from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.index import PatchIndex, Record
from app.services.patch_notes.phrases import Text
from app.services.patch_notes.tokens import tokens
from app.services.patch_notes.warhammer import _key, _terms


@dataclass
class Evidence:
    title: str
    url: str
    text: str
    version: str
    date: str


@dataclass
class Verdict:
    status: str
    reason: Text
    evidence: list[Evidence] = field(default_factory=list)


def cite(r: Record) -> Evidence:
    p = r.post
    return Evidence(p.title, p.url, r.text, p.version, p.date)


@dataclass(frozen=True)
class Change:
    # The official wording must exist in this installation. The topic and the
    # superseded claim must both appear in the same sentence of the advice.
    official: str
    topic: str
    old: str
    new: str
    summary: Text


CHANGES = (
    Change("mounts now automatically unlock for all mounted characters—no skill points necessary",
           r"坐骑|\bmounts?\b",
           r"(?:解锁)?坐骑(?:的?解锁)?(?:时|还|仍)?(?:需要?|必须|得|要|消耗|花|用|耗费).{0,5}技能点|"
           r"(?:消耗|花费|用|花|耗费).{0,4}技能点.{0,5}(?:解锁|购买)坐骑|"
           r"mounts? (?:still )?(?:costs?|requires?|needs?) (?:\w+ ){0,3}skill points?|"
           r"spend (?:\w+ ){0,3}skill points? (?:on|to unlock) mounts?",
           r"自动解锁|(?:不需要?|无需|不用|不消耗).{0,6}技能点|automatically unlock|no skill points?|no longer require.{0,32}skill points?|without .{0,10}skill points?",
           Text("坐骑改为自动解锁，不消耗技能点。", "Mounts now unlock automatically without skill points.")),
    Change("garrisons are no longer reinforcements",
           r"驻军|守军|\bgarrisons?\b", r"(?:作为|算作|属于|是)援军|(?:are|as|become|count as) reinforcements",
           r"开战时|不再是援军|no longer reinforcements|from the start",
           Text("驻军从开战时就入场。", "Garrisons now enter at the start of the battle.")),
    Change("age of reckonings and their subsequent rewards now last for 15 turns (from 10)",
           r"清算时代|复仇时代|清算之时|ages? of reckoning",
           r"(?:每|持续|为|是|周期|历时|只有)\s*(?:10|十)\s*回合|(?:lasts?|every|duration of|for|is) 10 turns?",
           r"(?<!\d)15\s*(?:回合|turns?)|十五回合",
           Text("矮人清算时代和奖励周期由 10 回合延长至 15 回合。",
                "The Dwarf Age of Reckoning and its rewards went from 10 to 15 turns.")),
    Change("grudge targets are now defined based on the factions you share a land border with",
           r"(?:仇恨|仇怨|复仇)目标|grudge targets?", r"所有.{0,8}派系|all (?:known|met|encountered) factions",
           r"接壤|陆地边界|land border",
           Text("仇恨目标改为按陆地接壤的派系计算。", "Grudge targets now use factions sharing a land border.")),
    Change("fixed an issue where barricades would give units a 10% ammunition replenish",
           r"路障|街垒|拒马|\bbarricades?\b",
           r"(?:路障|街垒|拒马)(?:上|处|后|时|，|,|每次|就|能|可|以|反复|会|自动|都|\s)*(?:补充?|恢复|回满).{0,9}(?:弹药|弹量)|"
           r"(?:docking|redock|dock).{0,65}(?:recover|replenish|refill|gain|get).{0,20}(?:ammo|ammunition)|10% ammunition",
           r"已修复|不再|fixed|no longer",
           Text("反复靠上路障补充 10% 弹药的漏洞已修复。", "The 10% ammunition refill on docking was fixed.")),
    Change("reduced the collision radius of medusa projectiles from 0.75 to 0.2",
           r"美杜莎|medusa", r"(?:碰撞半径|collision radius).{0,20}0\.75\b",
           r"(?:碰撞半径|collision radius).{0,20}0\.2\b",
           Text("美杜莎投射物碰撞半径由 0.75 缩至 0.2。", "Medusa projectile collision radius dropped from 0.75 to 0.2.")),
    Change("the empire's steam tank would fail to fire its main cannon after engaging in melee",
           r"蒸汽坦克|蒸坦|steam tank", r"近战后.{0,10}(?:不能|无法|不会).{0,8}(?:开火|射击|开炮)|(?:fails? to fire|cannot fire).{0,50}after melee",
           r"恢复开火|resume firing|已修复|fixed",
           Text("退出近战后蒸汽坦克主炮无法开火的问题已修复。", "The Steam Tank cannon failing after melee was fixed.")),
    Change("cloak of skulls so that they now only apply when skulltaker himself defeats a lord",
           r"颅骨披风|骷髅披风|cloak of skulls", r"(?:任意|其他|任何)领主.{0,14}(?:触发|生效)|any lord can trigger",
           r"本人|亲自|himself",
           Text("只有恐虐猎颅者亲自击败领主才触发披风效果。", "Skulltaker must defeat the lord himself.")),
    Change("more than 5 gardens of morr", r"莫尔花园|魔尔花园|gardens of morr",
           r"(?:可|能).{0,8}(?:超过|多于)\s*(?:5|五)|can (?:construct|build) more than 5",
           r"至多|最多|no more than",
           Text("可建造超过 5 座莫尔花园的问题已修复。", "Building more than 5 Gardens of Morr was fixed.")),
    Change("reduced the trigger time for screaming skull catapults", r"尖啸骷髅投石机|尖叫骷髅投石机|screaming skull catapults?",
           r"(?:追踪|制导|触发|homing|trigger).{0,36}\b3\s*(?:秒|s)", r"2\s*(?:秒|s)",
           Text("黑金字塔赋予的追踪能力触发时间由 3 秒缩至 2 秒。",
                "The Black Pyramid homing ability now triggers in 2 seconds instead of 3.")),
)


@lru_cache(maxsize=1)
def _proofs(index: PatchIndex) -> dict[Change, tuple[Record, Record | None]]:
    records = sorted((r for r in index.records if r.post.branch == "main" and r.post.version),
                     key=lambda r: _key(r.post.version))
    found = {}
    for record in records:
        line = record.text.lower()
        for rule in CHANGES:
            if rule.official in line:
                found[rule] = (record, None)
            elif rule in found and _key(record.post.version) > _key(found[rule][0].post.version):
                # A later release may reverse the change. Surface both sources
                # rather than treating the earlier rule as permanent.
                if re.search(rule.topic, line) and re.search(rule.old, line):
                    found[rule] = (found[rule][0], record)
    return found


# Historical discussion, questions and negated statements need more context.
AMBIGUOUS = re.compile(
    r"不是|并非|不再|不需|无需|不用|不消耗|不必|不能|不会|不花|不可|无法|没有|原本|以前|曾经|过去|已修复|"
    r"旧版|过时|错误|是否|吗|[?？]|"
    r"\b(?:not|never|no|cannot|without|instead of|formerly|previously|used to|fixed|outdated|before|until|if)\b|n['’]t\b", re.I)


def _later(index: PatchIndex, text: str, version: str, updated: str) -> list[Evidence]:
    """Related changes are a review hint only. Require a specific, shared term."""
    if not (version or updated):
        return []
    subjects = [term.lower() for term in _terms(index, text) if len(term) >= 5]
    # The glossary's English names are also useful for unlocalised guide passages.
    subjects += [term.lower() for term in index.manual.terms.values()
                 if " " in term and term.lower() in text.lower()]
    if not subjects:
        return []
    result = []
    for i in index.keywords.ranking(tokens(" ".join(subjects))):
        r = index.records[i]
        p = r.post
        if p.branch != "main" or not p.version:
            continue
        if not (_key(p.version) > _key(version) if version else p.date > updated):
            continue
        if any(re.search(rf"\b{re.escape(name)}s?\b", r.text, re.I) for name in subjects):
            result.append(cite(r))
            if len(result) == 2:
                break
    return result


def assess(archive: Answerer | None, text: str, version: str = "", updated: str = "") -> Verdict:
    release = archive.latest.get("main") if archive else None
    if not release:
        return Verdict("unknown", Text("缺少正式版公告，暂时无法核查。", "No stable release notes imported."))
    version = version.lower().removeprefix("v")
    if version and (not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", version) or _key(version) > _key(release.version)):
        return Verdict("unknown", Text("攻略版本超出正式版记录或格式不正确。", "Unrecognised version or newer than the archive."))
    sentences = re.split(r"(?<=[.!?])\s+|(?<=[。；！？])|\n", text.lower())
    matching = []
    for rule, (record, later) in _proofs(archive.index).items():
        relevant = [s for s in sentences if re.search(rule.topic, s)]
        if not relevant:
            continue
        if later and any(re.search(rule.old, s) or re.search(rule.new, s) for s in relevant):
            return Verdict("changed", Text("后续正式补丁再次提到该机制，请核对两次改动。",
                                           "A later release revisits this mechanic. Check both changes."),
                           [cite(later), cite(record)])
        if any(re.search(rule.new, s) for s in relevant):
            matching.append(cite(record))
        elif any(re.search(rule.old, s) and not AMBIGUOUS.search(
                     re.sub(r"(?:无法|不能|不会)(?=开火|射击|开炮)|cannot(?= fire)", "", s))
                 for s in relevant):
            return Verdict("outdated", Text(f"正式版 {record.post.version} 已调整。{rule.summary.zh}",
                                           f"Changed in {record.post.version}. {rule.summary.en}"), [cite(record)])
    if matching:
        return Verdict("reference", Text("找到了这项机制的正式说明，请对照原文核查。", "Check this mechanic against the cited release."), matching[:2])
    if version and _key(version) == _key(release.version):
        return Verdict("current", Text("标注版本与资料库一致，未验证文中全部建议。", "The version matches. Individual tips remain unverified."))
    if related := _later(archive.index, text, version, updated):
        return Verdict("changed", Text("后续补丁提到相同对象，尚不能断定建议失效。",
                                       "Later patches mention the same subject. This does not prove the advice obsolete."), related)
    return Verdict("unknown", Text("没有足够的正式补丁证据判断这段建议是否适用。",
                                   "Insufficient release evidence to assess this passage."))
