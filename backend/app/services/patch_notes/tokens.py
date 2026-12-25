"""Tokens for keyword search: lower-cased, lightly stemmed English words and Chinese bigrams.

SQLite's built-in tokenisers treat a run of Chinese as a single word, so we split it into
overlapping pairs ourselves, on both the index and the query side.
"""

import re

_RUNS = re.compile(r"[a-z]+(?:'[a-z]+)?|\d+(?:\.\d+)*|[\u4e00-\u9fff]+")


def _stem(word: str) -> str:
    word = word.split("'")[0]
    for suffix in ("ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3 and not word.endswith("ss"):
            return word[: -len(suffix)]
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def tokens(text: str) -> list[str]:
    out = []
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text.lower())  # 999,999 and 999999 are the same
    for run in _RUNS.findall(text):
        if "\u4e00" <= run[0] <= "\u9fff":
            out += [run[i : i + 2] for i in range(len(run) - 1)] or [run]
        elif run[0].isdigit():
            out.append(run.replace(".", "_"))
        else:
            out.append(_stem(run))
    return out


def tokenise(text: str) -> str:
    return " ".join(tokens(text))
