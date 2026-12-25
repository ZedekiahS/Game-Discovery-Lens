"""Turn raw reviews into sentences worth embedding."""

import re
from collections import Counter
from collections.abc import Iterable

MIN_REVIEW_WORDS = 15
MIN_SENTENCE_WORDS = 5
MAX_SENTENCE_WORDS = 60
MAX_SENTENCES_PER_REVIEW = 8

BBCODE = re.compile(r"\[/?[a-z0-9*]+(?:=[^\]]*)?\]", re.IGNORECASE)
URL = re.compile(r"https?://\S+")
CHECKBOX = re.compile(r"[☐☑☒✅✔❌⬜🔲🔳]|---\s*\{")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*")

# Steam masks some words with hearts. The rest is what should not be shown as a reason.
UNQUOTABLE = re.compile(
    r"♥|\b(?:fuck\w*|shit\w*|cunt\w*|bitch\w*|retard\w*|fag\w*|nigg\w*|rape\w*|rapist|pedo\w*|slut\w*|whore\w*"
    r"|porn\w*|dick|cock|penis|suicid\w*|kill (?:myself|yourself))\b", re.IGNORECASE)
MAX_QUOTE_CHARS = 240


def quotable(sentence: str) -> bool:
    return len(sentence) <= MAX_QUOTE_CHARS and not UNQUOTABLE.search(sentence)


def quote(sentence: str) -> str:
    """Drop list markers and stray line breaks around a sentence before showing it."""
    return " ".join(sentence.split()).strip(" +-*•>~")


NEGATION = re.compile(r"\b(?:not|no|never|nothing|none|without|cannot|less|isnt|dont|wasnt|\w+n['’]t)\b", re.IGNORECASE)


def negated(sentence: str) -> bool:
    """Embeddings put "not scary" next to "scary", so such sentences say nothing safe about a game."""
    return bool(NEGATION.search(sentence))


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


def review_sentences(reviews: Iterable[dict]) -> tuple[list[dict], Counter]:
    """The usable sentences of one game's reviews, and how many reviews were kept or dropped and why."""
    rows, dropped, seen = [], Counter(), set()
    for review in reviews:
        text = plain(review["review"] or "")
        reason = reject_reason(text) or ("duplicate" if text in seen else None)
        dropped[reason or "kept"] += 1
        if reason:
            continue
        seen.add(text)
        rows += [{"review": review["recommendationid"], "positive": review["voted_up"], "text": sentence}
                 for sentence in sentences(text)]
    return rows, dropped
