from __future__ import annotations

import unittest

from app.services.patch_notes.align import mine_names, pair_changes
from app.services.patch_notes.parse import changes, release_of, version_key
from app.services.patch_notes.values import attribute_of, card_texts, stated_values, value_changes


class PatchParsingTests(unittest.TestCase):
    def test_version_and_branch_come_from_the_title(self):
        for title, version, branch in (
            ("Beta Patch Notes - v0.105.0", "0.105.0", "beta"),
            ("Major Update #2 - v0.107.1", "0.107.1", "main"),
            ("Beta Patch Notes - v0.98", "0.98.0", "beta"),
        ):
            with self.subTest(title=title):
                release = release_of(title)
                self.assertEqual((release.version, release.branch), (version, branch))
        self.assertIsNone(release_of("Neowsletter - April Issue!"))

    def test_versions_sort_by_number_not_by_text(self):
        self.assertLess(version_key("0.98.1"), version_key("0.103.2"))

    def test_a_bullet_and_its_children_are_one_change(self):
        found = changes("""[h2]BALANCE[/h2]
[b]Silent:[/b]
[list]
[*]Reworked [b]Fan Dance[/b] card:
[list]
[*]Old: Deal 5 damage
[*]New: Deal 7 damage
[/list]
[*]Nerfed [b]Iron Wall[/b] card: Block decreased from 14 -> 11
[/list]""")
        self.assertEqual(
            [(c.section, c.group, c.kind) for c in found],
            [("balance", "Silent", "rework"), ("balance", "Silent", "nerf")],
        )
        self.assertIn("Old: Deal 5 damage", found[0].text)
        self.assertIn("New: Deal 7 damage", found[0].text)

    def test_old_and_new_values(self):
        for text, attribute, old, new in (
            ("Buffed Beam: damage increased from 26(34) -> 28(36)", "damage", "26(34)", "28(36)"),
            ("Guard card: rarity increased from Common -> Uncommon", "rarity", "Common", "Uncommon"),
            ("Boss HP decreased from 1,200 to 1,100", "hp", "1,200", "1,100"),
            ("Beam card: damage changed from 14(18) -> 6x2(8x2)", "damage", "14(18)", "6x2(8x2)"),
            ("Ink card: enchantment damage decreased from +2 -> +1", "damage", "+2", "+1"),
        ):
            with self.subTest(text=text):
                (change,) = value_changes(text)
                self.assertEqual((attribute_of(change.attr), change.old, change.new), (attribute, old, new))
        self.assertEqual(value_changes("Reworked Drum: now draws cards when Exhausted"), [])

    def test_a_rework_that_only_shows_both_card_texts(self):
        text = """Reworked Beam card:
Old: Rare - 2 - Deal 30(38) damage to ALL enemies. Lose 3 Focus.
New: Rare - 1 - Deal 24(30) damage to ALL enemies. Gain 2 Block for each enemy hit."""
        found = {change.attr: (change.old, change.new) for change in value_changes(text)}
        self.assertEqual(found, {"cost": ("2", "1"), "damage": ("30(38)", "24(30)")})
        # The amount per enemy is not how much Block the card gives.
        self.assertEqual(stated_values(card_texts(text)[1]), {"rarity": "Rare", "cost": "1", "damage": "24(30)"})

    def test_official_chinese_names_are_learnt_from_the_translation(self):
        english = changes("""[h2]BALANCE[/h2]
[list]
[*]Nerfed [b]Slow Step[/b] card: damage decreased from 7 -> 6
[*]Buffed [b]Fan Dance[/b] card: damage increased from 9 -> 12
[*]Nerfed [b]Iron Wall[/b] card: Block decreased from 14 -> 11
[/list]""")
        # The translators left out the first bullet, so position alone would pair the wrong ones.
        chinese = changes("""[h2]平衡[/h2]
[list]
[*]增强卡牌[b]扇舞[/b]：伤害由 9 提高至 12
[*]削弱卡牌[b]铁壁[/b]：格挡由 14 降低至 11
[/list]""")
        names = mine_names([(en, zh) for en, zh in pair_changes(english, chinese) if zh])
        self.assertEqual({n: list(found) for n, found in names.items()}, {"Fan Dance": ["扇舞"], "Iron Wall": ["铁壁"]})
