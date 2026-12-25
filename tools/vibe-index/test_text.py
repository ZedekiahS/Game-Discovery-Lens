"""Rules for cleaning reviews and recognising titles. Standard library only, so CI runs them."""

import unittest

from names import TitleIndex, title_forms

from app.services.reviews import clean
from app.services.reviews.titles import own_title_pattern


class CleaningTests(unittest.TestCase):
    def test_noise_is_rejected(self) -> None:
        for text, reason in (
            ("great game 10/10", "too short"),
            ("game good " * 30, "repeated words"),
            ("---{ Graphics }---\n☑ Good\n☐ Bad\n---{ Audio }---\n☐ Good\n☑ Bad", "checkbox template"),
            ("I love how the farm slowly comes back to life while the town keeps hiding something awful below it.", None),
        ):
            with self.subTest(text=text[:30]):
                self.assertEqual(clean.reject_reason(text), reason)

    def test_sentences_drop_fragments_and_markup(self) -> None:
        text = clean.plain("[b]Wow.[/b] The farming loop kept me up all night. https://x.y/z Ok.")
        self.assertEqual(clean.sentences(text), ["The farming loop kept me up all night."])

    def test_quotes_skip_slurs_and_long_sentences(self) -> None:
        self.assertTrue(clean.quotable("Grim and dark version of the farming game."))
        self.assertFalse(clean.quotable("Its some pretty dark shit TBH."))
        self.assertFalse(clean.quotable("dark " * 60))

    def test_quotes_lose_list_markers_and_line_breaks(self) -> None:
        self.assertEqual(clean.quote("+ Moody and\r\n unsettling.\r"), "Moody and unsettling.")

    def test_negated_sentences_are_recognised(self) -> None:
        self.assertTrue(clean.negated("Not a horror though."))
        self.assertTrue(clean.negated("It isn’t scary at all."))
        self.assertFalse(clean.negated("Grim and dark version of the farming game."))


class TitleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.titles = TitleIndex({
            1: ("Portal", []), 2: ("Portal 2", []), 3: ("The Witcher® 3: Wild Hunt", []), 4: ("Dark Souls™ III", []),
            5: ("Rust", []), 6: ("Slay the Spire", ["sts"]),
        })

    def test_the_longest_title_wins(self) -> None:
        self.assertEqual(self.titles.find("It is basically Portal 2 with friends."), {2})

    def test_short_and_numbered_forms_count(self) -> None:
        self.assertEqual(self.titles.find("better than the witcher 3 and dark souls 3"), {3, 4})
        self.assertIn(("dark", "souls", "3"), title_forms("Dark Souls™ III"))

    def test_everyday_words_only_count_when_written_as_names(self) -> None:
        self.assertEqual(self.titles.find("My gun started to rust again."), set())
        self.assertEqual(self.titles.find("I have 900 hours in Rust already."), {5})

    def test_a_title_does_not_make_its_own_game_dark(self) -> None:
        text = own_title_pattern("Darkest Dungeon®").sub("this game", "Darkest Dungeon is about stress.")
        self.assertEqual(text, "this game is about stress.")


if __name__ == "__main__":
    unittest.main()
