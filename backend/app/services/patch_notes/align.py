"""Pair each English change with the developers' own Chinese wording of it.

The Chinese posts are bullet-for-bullet translations with the odd bullet added or dropped,
so a small global alignment per section, scored on the numbers and structure both languages
share, is enough. Bold names in paired bullets then give us an official glossary for free.

The glossary in turn exposes wrong pairs, so posts are aligned twice: the second pass knows
which names translate which, picks up bullets the translators moved, and drops any pair that
is about two different things. Showing no translation is better than showing a wrong one.
"""

import re
from collections import Counter, defaultdict

from app.services.patch_notes.parse import Change, names_in, plain

GAP = -0.4


def _numbers(text: str) -> Counter:
    return Counter(re.findall(r"\d+", plain(text)))


def _name_evidence(en: Change, zh: Change, glossary: dict[str, dict[str, int]]) -> int:
    """1 if both bullets share a known name, -1 if they name different things, else 0."""
    known = [glossary[n] for n in names_in(en.text) if n in glossary]
    if not known:
        return 0
    text = plain(zh.text)
    if any(z in text for options in known for z in options):
        return 1
    return -1 if names_in(zh.text) else 0


def _similarity(en: Change, zh: Change, glossary: dict[str, dict[str, int]]) -> float:
    if (en.kind == "note") != (zh.kind == "note"):
        return -5.0
    a, b = _numbers(en.text), _numbers(zh.text)
    union = sum((a | b).values())
    overlap = sum((a & b).values()) / union if union else 0.3
    same_shape = en.text.count("\n") == zh.text.count("\n")
    same_names = len(names_in(en.text)) == len(names_in(zh.text))
    names = 2 * _name_evidence(en, zh, glossary)
    return 2 * overlap + 0.5 * same_shape + 0.5 * same_names + names - 0.3


def _align_section(en: list[int], zh: list[int], score) -> list[tuple[int, int]]:
    rows, cols = len(en), len(zh)
    best = [[(j or i) * GAP for j in range(cols + 1)] for i in range(rows + 1)]
    for i in range(1, rows + 1):
        for j in range(1, cols + 1):
            best[i][j] = max(
                best[i - 1][j - 1] + score(en[i - 1], zh[j - 1]),
                best[i - 1][j] + GAP,
                best[i][j - 1] + GAP,
            )
    pairs, i, j = [], rows, cols
    while i and j:
        if best[i][j] == best[i - 1][j - 1] + score(en[i - 1], zh[j - 1]):
            pairs.append((en[i - 1], zh[j - 1]))
            i, j = i - 1, j - 1
        elif best[i][j] == best[i - 1][j] + GAP:
            i -= 1
        else:
            j -= 1
    return pairs[::-1]


def pair_changes(
    en: list[Change], zh: list[Change], glossary: dict[str, dict[str, int]] | None = None
) -> list[tuple[Change, Change | None]]:
    """Every English change with its Chinese counterpart, lists of additions split up."""
    glossary = glossary or {}
    partner: dict[int, int] = {}
    for section in dict.fromkeys(c.section for c in en):
        left = [i for i, c in enumerate(en) if c.section == section]
        right = [i for i, c in enumerate(zh) if c.section == section]

        def score(i: int, j: int) -> float:
            return _similarity(en[i], zh[j], glossary)

        # When the translators skipped bullets, position alone proves nothing: a pair must
        # share a name or a number.
        complete = len(left) == len(right)

        def trusted(i: int, j: int, complete: bool = complete) -> bool:
            evidence = _name_evidence(en[i], zh[j], glossary)
            shared = _numbers(en[i].text) & _numbers(zh[j].text)
            return evidence == 1 or (evidence == 0 and (complete or bool(shared)))

        pairs = [p for p in _align_section(left, right, score) if trusted(*p)]
        partner.update(pairs)
        taken = set(partner.values())
        spare = [j for j in right if j not in taken]
        for i in left:
            if i in partner or not spare:
                continue
            j = max(spare, key=lambda j, i=i: score(i, j))
            if _name_evidence(en[i], zh[j], glossary) == 1 and score(i, j) >= 2:
                partner[i] = j
                spare.remove(j)
    out: list[tuple[Change, Change | None]] = []
    for i, change in enumerate(en):
        match = zh[partner[i]] if i in partner else None
        if not change.parts:
            out.append((change, match))
        elif match and len(match.parts) == len(change.parts):
            out += [
                (part, other if _name_evidence(part, other, glossary) >= 0 else None)
                for part, other in zip(change.parts, match.parts, strict=True)
            ]
        else:
            out += [(part, None) for part in change.parts]
    return out


def mine_names(pairs: list[tuple[Change, Change]]) -> dict[str, dict[str, int]]:
    """English name -> official Chinese names and how many bullets support each.

    A bullet with one bold name on each side is an unambiguous translation. Those settle
    the easy names; removing them from bullets with several names often leaves one unknown
    on each side, which settles another. Order only decides what is still left, because
    word order differs between the languages.
    """
    rows = []
    for en, zh in pairs:
        left = names_in(en.text)
        right = [n for n in names_in(zh.text) if re.search(r"[\u4e00-\u9fff]", n)]
        if left and len(left) == len(right):
            rows.append((left, right))
    votes: dict[str, Counter] = defaultdict(Counter)
    for left, right in rows:
        if len(left) == 1:
            votes[left[0]][right[0]] += 1
    while True:
        known = {name: set(c) for name, c in votes.items()}
        found: dict[str, Counter] = defaultdict(Counter)
        for left, right in rows:
            rest_right = [z for z in right if not any(z in known.get(e, ()) for e in left)]
            rest_left = [e for e in left if not known.get(e, set()) & set(right)]
            if len(rest_left) == len(rest_right) == 1 and rest_left[0] not in known:
                found[rest_left[0]][rest_right[0]] += 1
        if not found:
            break
        votes.update(found)
    # A Chinese name belongs to whichever English name has the most evidence for it, and on a
    # tie to the one that has no other candidate.
    strongest: Counter = Counter()
    for counter in votes.values():
        for zh, n in counter.items():
            strongest[zh] = max(strongest[zh], n)
    sole = {next(iter(c)) for c in votes.values() if len(c) == 1}
    for name in list(votes):
        kept = {zh: n for zh, n in votes[name].items() if n == strongest[zh]}
        own = {zh: n for zh, n in kept.items() if zh not in sole}
        votes[name] = Counter(own or kept or votes[name])
    claimed = set(strongest)
    ordered: dict[str, Counter] = defaultdict(Counter)
    for left, right in rows:
        rest_left = [e for e in left if e not in votes]
        rest_right = [z for z in right if z not in claimed]
        if len(rest_left) == len(rest_right):
            for e, z in zip(rest_left, rest_right, strict=True):
                ordered[e][z] += 1
    for name, counter in ordered.items():
        votes[name] = Counter(dict(counter.most_common(1)))
    return {name: dict(counter.most_common()) for name, counter in votes.items()}
