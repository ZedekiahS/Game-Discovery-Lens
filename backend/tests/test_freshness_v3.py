"""The same official release parser is used for fixtures and production."""
import unittest

from app.services.patch_notes.answer import Answerer
from app.services.patch_notes.freshness import assess
from app.services.patch_notes.glossary import Manual
from app.services.patch_notes.index import PatchIndex, SourcePost
from app.services.patch_notes.store import WARHAMMER

PAGE = "https://example.org/notes/"


def archive(*entries):
    posts = []
    for day, (version, unit, text) in enumerate(entries, 1):
        content = f"[h2]Battle Balance[/h2][h3]{unit}[/h3][list][*]{text}[/list]"
        posts.append(SourcePost(str(day), "Hotfix " + version, None, PAGE + str(day), 86400 * day, content, ""))
    return Answerer(PatchIndex(posts, Manual.load(WARHAMMER.glossary), app_id=WARHAMMER.app_id))


class BattleStatTests(unittest.TestCase):
    def test_named_stat_requires_the_exact_subject_attribute_and_old_value(self):
        data = archive(("5.0.3", "Thunderbarge", "Armour: 120 -> 90"),
                       ("8.1", "Toad Dragon", "+2000 HP (11970 > 13970)"),
                       ("9.0.5", "Warp-Doom Magma Cannon", "Range: 480 → 450."),
                       ("9.0.6", "Miao Ying", "Melee Attack increased from 60 to 65."))
        for text, day, name in (
            ("雷霆驳船的护甲是120。", 1, "Thunderbarge"),
            ("Thunderbarge has 120 armor", 1, "Thunderbarge"),
            ("蟾蜍龙的生命值为11970", 2, "Toad Dragon"),
            ("Warp-Doom Magma Cannon range is 480.", 3, "Warp-Doom Magma Cannon"),
            ("妙影龙形态的近战攻击是60。", 4, "Miao Ying"),
            ("Miao Ying's dragon form has 60 melee attack.", 4, "Miao Ying"),
        ):
            with self.subTest(text=text):
                v = assess(data, text)
                self.assertEqual(v.status, "outdated")
                self.assertEqual(v.evidence[0].url, PAGE + str(day))
                self.assertIn(name, v.evidence[0].title)
        self.assertEqual(assess(data, "雷霆驳船护甲90").status, "reference")
        for text in ("雷霆驳船近防120", "雷霆驳船护甲120%", "雷霆驳船护甲120秒", "Thunderbarge armour was 120, now 90",
                     "蟾蜍龙额外生命值11970", "妙影人形态的近攻60", "Miao Ying melee attack is 60.",
                     "妙影龙形态近攻不是60", "Warp-Doom Magma Cannon range is 480?",
                     "SFO mod: Thunderbarge armour is 120.", "Thunderbarge armour is 120 under this buff."):
            with self.subTest(text=text):
                self.assertNotEqual(assess(data, text).status, "outdated")

    def test_weapon_variants_and_campaign_costs_are_distinct(self):
        data = archive(("5.1", "Alith Anar", "Recruitment Cost (SP): 1200 -> 1000"),
                       ("5.1", "Alith Anar", "Recruitment Cost (MP): 1100 -> 1000"),
                       ("6.2.2", "Alith Anar", "Recruitment Cost (MP): 1000 -> 900"),
                       ("9.0.6", "Infernal Guard", "Melee Attack increased from 32 to 35."),
                       ("9.0.6", "Infernal Guard (Great Weapons)", "Melee Attack increased from 32 to 38."))
        claim = assess(data, "影王多人招募费用是1100")
        self.assertEqual(claim.status, "outdated")
        self.assertEqual([e.url for e in claim.evidence], [PAGE + "3", PAGE + "2"])
        self.assertNotEqual(assess(data, "影王战役招募费用1100").status, "outdated")
        self.assertNotEqual(assess(data, "Alith Anar recruitment cost is 1100").status, "outdated")
        self.assertIn("32 → 35", assess(data, "地狱守卫近战攻击32").reason.zh)
        self.assertIn("32 → 38", assess(data, "Infernal Guard (Great Weapons) melee attack is 32").reason.en)

    def test_automatic_new_version_and_beta_or_reversal(self):
        initial = ("9.9", "New Unit", "Charge Bonus: 45 → 60")
        beta = ("10.0 Beta", "New Unit", "Charge Bonus: 60 → 45")
        returned = ("10.0.1", "New Unit", "Charge Bonus decreased from 60 to 45.")
        claim = "New Unit charge bonus is 45."
        self.assertEqual(assess(archive(initial, beta), claim).status, "outdated")
        self.assertEqual(assess(archive(initial, beta, returned), claim).status, "reference")
        self.assertEqual(assess(archive(initial, beta, returned), "New Unit charge bonus is 60.").status, "outdated")
        self.assertNotEqual(assess(archive(initial), claim, "10.0").status, "outdated")
        self.assertNotEqual(assess(archive(beta), claim).status, "outdated")

    def test_ambiguous_official_rows_do_not_adjudicate_single_stat(self):
        data = archive(("5.0", "Dragonback Slayers", "Effective Range: 90 → 170"),
                       ("5.0", "Dragonback Slayers", "Effective Range: 75 → 100"))
        v = assess(data, "Dragonback Slayers effective range is 75.")
        self.assertEqual(v.status, "changed")
        self.assertEqual(len(v.evidence), 2)

    def test_later_delta_only_update_cannot_confirm_a_current_value(self):
        data = archive(("6.2.2", "Mangler Squigs", "Base Weapon Damage: 30 -> 40"),
                       ("9.0.6", "Mangler Squigs", "Base weapon damage increased by +2."))
        v = assess(data, "Mangler Squigs base weapon damage is 40.")
        self.assertEqual(v.status, "changed")
        self.assertEqual(v.evidence[0].version, "9.0.6")

    def test_english_name_and_abbreviation_survive_sentence_split(self):
        data = archive(("8.0", "The Green Knight", "Bonus vs. Large: 10 -> 20"))
        self.assertEqual(assess(data, "The Green Knight bonus vs. large is 10.").status, "outdated")


class MechanicTests(unittest.TestCase):
    def test_mechanic_evidence_and_scope(self):
        data = archive(("5.0.3", "Dwarfs", "Grudge Settler units are no longer free to recruit."),
                       ("8.1", "Lizardmen", "Astromancy stance will no longer take 25 campaign moment range on each turn."),
                       ("9.0", "Skaven", "Technologies for Skaven no longer require buildings as prerequisites to be researched."),
                       ("9.0.1", "Nagash", "It is no longer possible for the Black Pyramid End Game scenario to trigger while you are playing as Nagash."))
        for claim, version in (("Grudge Settler units are free to recruit.", "5.0.3"),
                               ("占星姿态每回合消耗25移动力", "8.1"),
                               ("斯卡文科技需要建筑前置", "9.0"),
                               ("Skaven technologies require buildings.", "9.0"),
                               ("扮演纳加什时会触发黑金字塔终局", "9.0.1")):
            with self.subTest(claim=claim):
                v = assess(data, claim)
                self.assertEqual(v.status, "outdated")
                self.assertEqual(v.evidence[0].version, version)
        for claim in ("鼠人科技不需要建筑前置", "鼠人科技需要建筑前置吗？", "测试版鼠人科技需要建筑前置",
                      "以前鼠人科技需要建筑前置", "战锤2鼠人科技需要建筑前置", "使用模组后鼠人科技需要建筑前置",
                      "If Grudge Settler units are free to recruit, buy them.", "扮演纳加什时不会触发黑金字塔终局"):
            with self.subTest(claim=claim):
                self.assertNotEqual(assess(data, claim).status, "outdated")
