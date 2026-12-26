"""Check a passage against the selected game's stable releases. Age alone is not a verdict."""
from dataclasses import dataclass, field
from functools import lru_cache
import re

from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.battle_stats import ATTRIBUTES, DRAGONS, StatChange, compare
from app.services.patch_notes.index import PatchIndex, Record
from app.services.patch_notes.knowledge import PROFILES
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


def _stat_verdict(status: str, changes: list[StatChange]) -> Verdict:
    latest = changes[0]
    proof = [Evidence(f"{c.record.post.title} · {c.record.group}", c.record.post.url, c.record.text,
                      c.record.post.version, c.record.post.date) for c in changes]
    if status == "changed":
        reason = Text("同名对象的数值或适用条件未能唯一匹配，请核查补丁中的变体、形态和模式。",
                      "The value or scope does not match uniquely. Check variants, forms and modes in the patch.")
    else:
        dragon = latest.name.casefold() in DRAGONS
        values = f"{latest.before} → {latest.after}"
        label = f"{latest.record.post.version} · {latest.name}"
        reason = Text(f"{label}{'（龙形态）' if dragon else ''} 的{ATTRIBUTES[latest.stat][0]}变动为 {values}。",
                      f"{label}{' (dragon form)' if dragon else ''} · {latest.stat} changed {values}.")
    return Verdict(status, reason, proof)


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
    Change("units with the always flying attribute can no longer melee attack buildings",
           r"永远飞行|始终飞行|always flying",
           r"(?:可|能).{0,4}近战攻击(?:建筑|城门|城墙)|can (?:still )?(?:melee attack|attack) (?:gates|walls|buildings) in melee|can melee attack buildings",
           r"无法|不能|no longer|cannot",
           Text("始终飞行的单位无法再近战攻击建筑。", "Always Flying units can no longer melee attack buildings.")),
    Change("grudge settler units are no longer free to recruit",
           r"仇恨清算者|复仇清算者|仇恨清算部队|grudge settlers?\b",
           r"免费招募|招募(?:是|仍然)?免费|are free to recruit|recruit grudge settlers? for free",
           r"不再免费|需要费用|no longer free",
           Text("招募仇恨清算部队需要费用。", "Grudge Settler recruitment now costs money.")),
    Change("the cap for grudge settler units in your army has been reduced from 5 -> 3",
           r"仇恨清算者|仇恨清算部队|grudge settlers?\b",
           r"(?:每支军队|单军|一支军队).{0,18}(?:上限|最多|至多).{0,4}(?:5|五)\s*(?:队|支|个)|"
           r"(?:cap of|maximum of|up to) 5 grudge settler units per army",
           r"(?:3|三)\s*(?:队|支|个)|3 grudge settler",
           Text("单支军队的仇恨清算部队上限从 5 降至 3。", "The per-army Grudge Settler unit cap fell from 5 to 3.")),
    Change("lords can no longer be teleport withdrawn in domination",
           r"统治模式|domination",
           r"领主(?:可|能).{0,3}传送撤退|lords can (?:be )?teleport withdraw",
           r"不能|无法|no longer|cannot",
           Text("统治模式的领主不能再传送撤退。", "Lords can no longer teleport withdraw in Domination.")),
    Change("the player can no longer lose the nemesis crown to rebel armies",
           r"复仇王冠|复仇之冠|nemesis crown",
           r"(?:叛军|叛乱军).{0,5}(?:夺走|抢走|夺取)|can lose the nemesis crown to rebels?",
           r"不再|无法|cannot|no longer",
           Text("叛军无法再夺走玩家的复仇王冠。", "Players no longer lose the Nemesis Crown to rebels.")),
    Change("atamans can no longer be recruited as a standard field lord",
           r"阿塔曼|阿塔蛮|atamans?",
           r"(?:可以|能够).{0,8}(?:作为|当作)(?:普通|常规)(?:野战)?领主|can be recruited as (?:a )?(?:normal|standard) (?:field )?lords?",
           r"不能|无法|no longer|cannot",
           Text("阿塔曼不能再作为普通野战领主招募。", "Atamans can no longer be recruited as standard field lords.")),
    Change("the shadowcrown no longer requires a nearby enemy",
           r"暗影王冠|暗影之冠|shadowcrown",
           r"需要附近有敌|附近必须有敌|(?:requires|needs) a nearby enemy",
           r"无需|不需要|no longer",
           Text("暗影王冠无需附近有敌人即可生效。", "The Shadowcrown now works without a nearby enemy.")),
    Change("the percentage increase in cost for increasing army capacity has been raised from 50% to 75%",
           r"古墓王|tomb kings",
           r"(?:提升|增加|扩大).{0,4}军队(?:容量|上限).{0,12}(?:增加|提高|上涨|递增)\s*50%|army capacity cost.{0,15}(?:rises?|increases?) by 50%",
           r"75%",
           Text("古墓王提高军队上限的费用涨幅已从 50% 提至 75%。", "Tomb Kings army capacity costs now rise by 75% instead of 50%.")),
    Change("astromancy stance will no longer take 25 campaign",
           r"占星姿态|星象姿态|astromancy stance",
           r"每回合.{0,8}(?:消耗|扣除)\s*25|(?:costs?|takes?) 25.{0,30}(?:each|every|per) turn",
           r"进入时|切换时|on entering|when entering",
           Text("占星姿态只在进入时扣除移动力。", "Astromancy now costs movement only on entering the stance.")),
    Change("technologies for skaven no longer require buildings as prerequisites",
           r"鼠人|斯卡文|skaven",
           r"(?:科技|技术).{0,8}(?:需要|依赖|必须有).{0,4}建筑|(?:科技|技术).{0,6}有建筑前置|"
           r"(?:technologies|tech|research).{0,18}(?:require|need)s? (?:specific )?buildings",
           r"无需|不需要|取消建筑前置|no longer|without buildings",
           Text("斯卡文科技研究已移除建筑前置条件。", "Skaven technologies no longer require prerequisite buildings.")),
    Change("black pyramid end game scenario to trigger while you are playing as nagash",
           r"纳加什|nagash\b",
           r"(?:扮演|游玩|使用)纳加什.{0,18}(?:能|会|可以)触发黑金字塔(?:终局|末日)|"
           r"black pyramid end ?game (?:scenario )?can trigger (?:when|while) playing as nagash",
           r"不能|不会|no longer|cannot",
           Text("扮演纳加什时黑金字塔终局事件不再触发。", "Nagash campaigns no longer trigger the Black Pyramid endgame.")),
    Change("morathi’s objectives no longer require you to rank up supreme sorceress lords",
           r"莫拉丝|莫拉西|morathi",
           r"(?:目标|胜利条件).{0,8}(?:要求|需要).{0,6}(?:升级|培养)(?:至尊|至高)女术士|"
           r"objectives? (?:requires?|needs?).{0,15}(?:level|rank) up supreme sorceress",
           r"英雄|heroes|no longer",
           Text("莫拉丝的任务改为提升女术士英雄等级。", "Morathi's objectives now require ranking up Sorceress heroes.")),
    Change("the castle drachenfels library landmark can no longer be constructed multiple times",
           r"德拉肯菲尔斯城堡图书馆|castle drachenfels library",
           r"(?:能|可).{0,4}(?:重复|多次)建造|can (?:be )?(?:built|constructed) multiple times",
           r"只能|仅可|no longer|only once",
           Text("德拉肯菲尔斯城堡图书馆地标不能再重复建造。", "Castle Drachenfels Library can no longer be built repeatedly.")),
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
            elif rule in found and re.search(rule.topic, line) and re.search(rule.old, line):
                # A later release may reverse the change. Surface both sources
                # rather than treating the earlier rule as permanent.
                if _key(record.post.version) > _key(found[rule][0].post.version):
                    found[rule] = (found[rule][0], record)
    return found


# Historical discussion, questions and negated statements need more context.
AMBIGUOUS = re.compile(
    r"不是|并非|不再|不需|无需|不用|不消耗|不必|不能|不会|不花|不可|无法|没有|不依赖|不要求|禁止|原本|以前|曾经|过去|已修复|"
    r"旧版|过时|错误|是否|如果|假设|可能|吗|[?？]|"
    r"\b(?:not|never|no|cannot|without|instead of|formerly|previously|used to|fixed|outdated|before|until|if|might|"
    r"possibly|historically|originally|prior to|in the past)\b|n['’]t\b", re.I)
OTHER_SCOPE = re.compile(
    r"测试(?:版|分支|服)|公测|抢先体验|模组|开了.{0,8}补丁|战锤\s*(?:1|2|一|二)(?!\d)|"
    r"\b(?:beta|mods?|modded|sfo|radious|warhammer (?:i|ii|1|2))\b", re.I)


def _later(index: PatchIndex, text: str, version: str, updated: str) -> list[Evidence]:
    """Related changes are a review hint only. Require a specific, shared term."""
    if not (version or updated):
        return []
    subjects = [term.lower() for term in _terms(index, text) if len(term) >= 5]
    # The glossary's English names are also useful for unlocalised guide passages.
    subjects += [term.lower() for term in index.manual.terms.values()
                 if (" " in term or (index.app_id in PROFILES and len(term) >= 5))
                 and re.search(rf"\b{re.escape(term)}s?\b", text, re.I)]
    if not subjects:
        return []
    result = []
    for i in index.keywords.ranking(tokens(" ".join(subjects))):
        r = index.records[i]
        p = r.post
        if p.branch != "main" or not p.version or (index.app_id in PROFILES and r.kind == "note"):
            continue
        if not (_key(p.version) > _key(version) if version else p.date > updated):
            continue
        if any(re.search(rf"\b{re.escape(name)}s?\b", r.text, re.I) for name in subjects):
            result.append(cite(r))
            if len(result) == 2:
                break
    return result


def _version_verdict(archive: Answerer, text: str, version: str, updated: str) -> Verdict:
    if version and _key(version) == _key(archive.latest["main"].version):
        return Verdict("current", Text("标注版本与资料库一致，未验证文中全部建议。", "The version matches. Individual tips remain unverified."))
    if related := _later(archive.index, text, version, updated):
        return Verdict("changed", Text("后续补丁提到相同对象，尚不能断定建议失效。",
                                       "Later patches mention the same subject. This does not prove the advice obsolete."), related)
    return Verdict("unknown", Text("没有足够的正式补丁证据判断这段建议是否适用。",
                                   "Insufficient release evidence to assess this passage."))


def assess(archive: Answerer | None, text: str, version: str = "", updated: str = "") -> Verdict:
    release = archive.latest.get("main") if archive else None
    if not release:
        return Verdict("unknown", Text("缺少正式版公告，暂时无法核查。", "No stable release notes imported."))
    version = version.lower().removeprefix("v")
    if version and (not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", version) or _key(version) > _key(release.version)):
        return Verdict("unknown", Text("攻略版本超出正式版记录或格式不正确。", "Unrecognised version or newer than the archive."))
    if OTHER_SCOPE.search(text) or (archive.index.app_id in PROFILES and re.search(r"实验版|\bexperimental\b", text, re.I)):
        return Verdict("unknown", Text("这段话可能涉及测试版、模组或其他游戏，无法直接套用正式版改动。",
                                       "This may concern a beta, mod or other game. Stable changes may not apply."))
    if archive.index.app_id in PROFILES:
        return _version_verdict(archive, text, version, updated)
    sentences = re.split(r"(?<!\bvs\.)(?<=[.!?;])\s+|(?<=[。；！？])|\n", text.lower())
    matching = []
    review = None
    for sentence in sentences:
        if not AMBIGUOUS.search(sentence) and (result := compare(archive.index, sentence)):
            statement = _stat_verdict(*result)
            if statement.status == "outdated":
                return statement
            if statement.status == "changed":
                review = statement
            else:
                matching.extend(statement.evidence)
    for rule, (record, later) in _proofs(archive.index).items():
        relevant = [s for s in sentences if re.search(rule.topic, s)]
        if not relevant:
            continue
        if later and any(re.search(rule.old, s) or re.search(rule.new, s) for s in relevant):
            review = Verdict("changed", Text("后续正式补丁再次提到该机制，请核对两次改动。",
                                             "A later release revisits this mechanic. Check both changes."),
                             [cite(later), cite(record)])
            continue
        if any(re.search(rule.new, s) for s in relevant):
            matching.append(cite(record))
        elif any(re.search(rule.old, s) and not AMBIGUOUS.search(
                     re.sub(r"(?:无法|不能|不会)(?=开火|射击|开炮)|cannot(?= fire)", "", s))
                 for s in relevant):
            return Verdict("outdated", Text(f"正式版 {record.post.version} 已调整。{rule.summary.zh}",
                                           f"Changed in {record.post.version}. {rule.summary.en}"), [cite(record)])
    if review:
        return review
    if matching:
        return Verdict("reference", Text("找到了这项机制的正式说明，请对照原文核查。", "Check this mechanic against the cited release."), matching[:2])
    return _version_verdict(archive, text, version, updated)
