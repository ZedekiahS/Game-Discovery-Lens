"""The whole path from sentences to an answer, with a stand-in for the embedding model."""

import json
import sys
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError as error:
    raise unittest.SkipTest("needs requirements.txt") from error

import build_index

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.vibe_search import VibeIndex  # noqa: E402

AXES = json.loads((build_index.HERE / "axes.json").read_text(encoding="utf-8"))
REVIEWS = 200


class Embedder:
    """Dimensions: farming, shooting, dark, cozy, hard, easy. Each pole's prototype sentences share one."""

    def encode(self, texts: list[str]) -> np.ndarray:
        sides = [AXES[axis][side] for axis in ("dark", "hard") for side in ("positive", "negative")]
        poles = {text: position for position, side in enumerate(sides, 2) for text in side}
        return np.array([np.eye(6)[poles[text]] if text in poles else [1, 1, 0, 0, 0, 0] for text in texts])


def corpus(plays: list[float], mood: str, share: float) -> list[tuple[str, list[float]]]:
    """One gameplay sentence per review; a share of the reviews also talks about the mood."""
    moods = {"dark": ("The whole place feels grim and unsettling at night.", [0, 0, 1, 0, 0, 0]),
             "cozy": ("A warm and gentle place to spend the evening.", [0, 0, 0, 1, 0, 0])}
    return [("You spend every day working through the core loop.", [*plays, 0, 0, 0, 0])] * REVIEWS + [moods[mood]] * int(share * REVIEWS)


class BuildTests(unittest.TestCase):
    def test_similar_and_darker_beats_only_similar_and_only_darker(self) -> None:
        games = {"Farm Story": corpus([1, .1], "cozy", .1), "Grave Farm": corpus([1, .2], "dark", .1),
                 "Sunny Farm": corpus([1, .1], "cozy", .1), "Night Blade": corpus([.1, 1], "dark", .1)}
        records, rows, vectors = [], [], []
        for app, (name, sentences) in enumerate(games.items(), 1):
            records.append({"appId": app, "name": name})
            for position, (text, vector) in enumerate(sentences):
                rows.append({"game": app - 1, "review": f"{app}-{position % REVIEWS}", "text": text})
                vectors.append(vector)
        rows[-1]["text"] = "Bleaker than Farm Story, and I mean that kindly."
        built = build_index.build(records, rows, np.array(vectors, dtype=np.float32), Embedder(), "2026-12-25")
        vocabulary = json.loads((build_index.CATALOG / "vibe-vocabulary.json").read_text(encoding="utf-8"))
        # Through JSON, because that is what the app reads.
        index = VibeIndex(json.loads(json.dumps(built)), vocabulary)

        answer = index.search("like Farm Story but darker")
        self.assertEqual([result["name"] for result in answer["results"]], ["Grave Farm"])
        self.assertEqual(answer["results"][0]["share"], {"side": "more", "game": 10, "reference": 0})
        self.assertEqual(answer["results"][0]["quotes"], ["The whole place feels grim and unsettling at night."])
        self.assertEqual([result["name"] for result in index.search("like Farm Story")["results"]][0], "Sunny Farm")

    def test_short_chinese_names_belong_to_one_game(self) -> None:
        titles = {1: {"巫师3：狂猎"}, 2: {"生化危机：安魂曲"}, 3: {"生化危机4"}, 4: {"王国：两位君主"}}
        self.assertEqual(build_index.short_chinese_names(titles), {1: "巫师3"})


if __name__ == "__main__":
    unittest.main()
