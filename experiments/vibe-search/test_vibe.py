import json

import numpy as np
import pytest

import clean
import vibe
from evaluate import score

GAMES, AXES = vibe.load("games.json"), vibe.load("axes.json")


@pytest.mark.parametrize("text, expected", [
    ("像星露谷,但更阴暗一点", ("stardew", "dark", 1)),
    ("像星露谷物语，但更难", ("stardew", "hard", 1)),
    ("像暗黑地牢,但更简单", ("darkest_dungeon", "hard", -1)),
    ("like Hollow Knight but cozier", ("hollow_knight", "dark", -1)),
    ("和哈迪斯差不多的", ("hades", None, 0)),
])
def test_parse_query(text, expected):
    query = vibe.parse_query(text, GAMES, AXES)
    assert (query.reference, query.axis, query.direction) == expected


def test_parse_query_needs_a_known_game():
    with pytest.raises(ValueError):
        vibe.parse_query("更阴暗一点的游戏", GAMES, AXES)


def test_every_evaluation_query_parses_and_expects_known_games():
    queries = vibe.load("queries.json")
    for case in queries["dev"] + queries["test"] + queries["holdout"]:
        query = vibe.parse_query(case["q"], GAMES, AXES)
        assert query.axis and query.reference not in case["expect"]
        assert set(case["expect"]) <= set(GAMES)


@pytest.mark.parametrize("text, reason", [
    ("great game 10/10", "too short"),
    ("game good " * 30, "repeated words"),
    ("---{ Graphics }---\n☑ Good\n☐ Bad\n---{ Audio }---\n☐ Good\n☑ Bad", "checkbox template"),
    ("I love how the farm slowly comes back to life while the town keeps hiding something awful below it.", None),
])
def test_reject_reason(text, reason):
    assert clean.reject_reason(text) == reason


def test_sentences_drop_fragments_and_markup():
    text = clean.plain("[b]Wow.[/b] The farming loop kept me up all night. https://x.y/z Ok.")
    assert clean.sentences(text) == ["The farming loop kept me up all night."]


def test_quotes_skip_slurs_and_long_sentences():
    assert clean.quotable("Grim and dark version of the farming game.")
    assert not clean.quotable("Its some pretty dark shit TBH.")
    assert not clean.quotable("dark " * 60)


def test_negated_sentences_are_recognised():
    assert clean.negated("Not a horror though.") and clean.negated("It isn’t scary at all.")
    assert not clean.negated("Grim and dark version of the farming game.")


def test_small_differences_are_not_a_direction(monkeypatch):
    """5% against 3% of 400 reviews could be chance; 12% against 3% could not."""
    index = object.__new__(vibe.Index)
    index.keys = ["cozy", "noise", "darker"]
    index.review_game = np.repeat([0, 1, 2], 400)
    index.shares = {"dark": [np.array([.03, .05, .12]), np.array([.25, .25, .10])]}
    shift = index.shift(vibe.Query("cozy", "dark", 1))
    assert np.isinf(shift[1]) and shift[2] > 0


class AxisEmbedder:
    """Dark prototypes point one way, cozy ones the other; both stay clear of the gameplay dimensions."""

    def encode(self, texts):
        spec = AXES["dark"]
        rows = {**dict.fromkeys(spec["positive"], [1, 0, 0, 0]), **dict.fromkeys(spec["negative"], [0, 1, 0, 0])}
        return np.array([rows.get(text, [0, 0, 0.1, 1]) for text in texts], dtype=float)


def test_directed_ranking_wants_similar_and_darker(monkeypatch):
    games = {"farm": [1, "Farm", []], "dark_farm": [2, "Dark Farm", []],
             "cozy_farm": [3, "Cozy Farm", []], "dark_shooter": [4, "Dark Shooter", []]}
    monkeypatch.setattr(vibe, "load", lambda name: games if name == "games.json" else {"dark": AXES["dark"]})
    monkeypatch.setattr(vibe, "POLE_SHARE", 0.4)
    # dark, cozy, farming, shooting
    vectors = np.array([[0, .4, .9, 0], [0, .1, 1, 0], [.8, 0, .6, 0], [.1, 0, 1, 0],
                        [0, .8, .6, 0], [0, .1, 1, 0], [.8, 0, 0, .6], [.1, 0, 0, 1]], dtype=float)
    rows = [{"game": i // 2, "review": str(i), "positive": True, "text": str(i)} for i in range(8)]
    index = vibe.Index(vectors, rows, AxisEmbedder())
    monkeypatch.setattr(vibe, "SIGNIFICANT", 0.5)  # two reviews per game cannot be significant
    ranked = [key for key, _ in index.rank_directed(vibe.Query("farm", "dark", 1))]
    assert ranked[0] == "dark_farm" and "cozy_farm" not in ranked
    assert index.evidence(vibe.Query("farm", "dark", 1), "dark_farm")["shift"][0]["text"] == "2"


def test_score():
    assert score([("a", 1), ("b", 1), ("c", 1)], ["b", "z"]) == (0.5, 0.5)
