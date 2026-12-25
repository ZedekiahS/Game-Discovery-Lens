"""Turn raw reviews into sentences worth embedding."""

import re

MIN_REVIEW_WORDS = 15
MIN_SENTENCE_WORDS = 5
MAX_SENTENCE_WORDS = 60
MAX_SENTENCES_PER_REVIEW = 8

BBCODE = re.compile(r"\[/?[a-z0-9*]+(?:=[^\]]*)?\]", re.IGNORECASE)
URL = re.compile(r"https?://\S+")
CHECKBOX = re.compile(r"[☐☑☒✅✔❌⬜🔲🔳]|---\s*\{")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")


def plain(text: str) -> str:
    return re.sub(r"[ \t]+", " ", URL.sub(" ", BBCODE.sub(" ", text))).strip()


def reject_reason(text: str) -> str | None:
    """Why a review is noise, or None when it is usable."""
    if len(CHECKBOX.findall(text)) >= 4:
        return "checkbox template"
    words = [word.lower() for word in WORD.findall(text)]
    if len(words) < MIN_REVIEW_WORDS:
        return "too short"
    letters = sum(char.isalpha() for char in text)
    if letters < 0.6 * len(re.sub(r"\s", "", text)):
        return "symbols or ASCII art"
    if len(set(words)) < 0.3 * min(len(words), 200):
        return "repeated words"
    return None


def sentences(text: str) -> list[str]:
    found = []
    for part in SENTENCE_END.split(text):
        part = part.strip(" -*•\t")
        words = WORD.findall(part)
        if len(words) < MIN_SENTENCE_WORDS:
            continue
        if len(words) > MAX_SENTENCE_WORDS:
            part = " ".join(part.split()[:MAX_SENTENCE_WORDS])
        found.append(part)
        if len(found) == MAX_SENTENCES_PER_REVIEW:
            break
    return found
