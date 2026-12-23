"""Pure text helpers: normalization, numbers, negation, and matching skeletons.

This module imports nothing from orthix, so it can be tested in isolation.
"""

import re
from decimal import Decimal

_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})

# Irregular contractions first; the generic "n't" rule would turn "won't" into "wo not".
_IRREGULAR = {"won't": "will not", "can't": "can not", "shan't": "shall not"}
_IRREGULAR_RE = re.compile(r"\b(?:won't|can't|shan't)\b")
_NT_RE = re.compile(r"n't\b")

# "do not" is one negation phrase, so "Do not email" and "Email" share the skeleton "email".
# Order matters: the "do|does|did not" alternative must be tried before bare "not".
_NEGATION_RE = re.compile(r"\b(?:(?:do|does|did)\s+not|not|no|never|without|avoid|cannot|nor)\b")

# A number: digits, optional thousands groups of exactly 3, optional decimals,
# optional k/m suffix that is not the start of a word ("5km" is 5, not 5000).
# A "-" is a minus sign only when no word character precedes it, so "5-10" is a range.
_NUMBER_RE = re.compile(
    r"(?:(?<!\w)-)?\d+(?:,\d{3}(?!\d))*(?:\.\d+)?(?:[km](?![a-z]))?",
    re.ASCII | re.IGNORECASE,
)
# ponytail: "5m" reads as 5 million even when it means 5 minutes; harmless when both
# sides say "5m". Add unit-aware parsing if real traces mix "m" meanings.
_SCALE = {"k": Decimal(1000), "m": Decimal(1000000)}

_TRAILING_PUNCT = ".!?;:,"


def normalize(s: str) -> str:
    """Lowercase, straighten quotes, expand "n't", collapse whitespace, strip trailing punctuation."""
    s = s.translate(_QUOTES).lower()
    s = _IRREGULAR_RE.sub(lambda m: _IRREGULAR[m.group()], s)
    s = _NT_RE.sub(" not", s)
    s = " ".join(s.split())
    return s.rstrip(_TRAILING_PUNCT).rstrip()


def numbers(s: str) -> list[float]:
    """All numbers in `s`, as sorted floats. "$1,200" -> [1200.0], "1.2k" -> [1200.0]."""
    found = []
    for token in _NUMBER_RE.findall(s):
        scale = _SCALE.get(token[-1].lower(), Decimal(1))
        digits = token.rstrip("kKmM").replace(",", "")
        # Decimal keeps "1.005k" exact (float math gives 1004.9999999999999).
        found.append(float(Decimal(digits) * scale))
    return sorted(found)


def is_negated(s: str) -> bool:
    """True if `s` contains an odd number of negations."""
    # ponytail: odd-count heuristic; misreads scope words like "unless" and "except".
    # Upgrade to clause-level parsing only if the golden set shows real misses.
    return len(_NEGATION_RE.findall(normalize(s))) % 2 == 1


def skeleton(s: str) -> str:
    """Normalized text with negations removed and numbers replaced by "#", for matching."""
    s = _NUMBER_RE.sub("#", normalize(s))
    s = _NEGATION_RE.sub(" ", s)
    return " ".join(s.split())


# --- Qualifiers (opt-in check "qualifiers") -----------------------------------

# Scope and caution markers, grouped by meaning: "unconfirmed" -> "not confirmed" keeps
# the qualifier, so only losing the whole group counts. Matched as whole words in
# normalized text. Users extend this with `qualifiers=` / --qualifier.
# ponytail: a word list, so a marker phrased in other words is not seen.
QUALIFIERS: dict[str, tuple[str, ...]] = {
    "only": ("only", "solely", "exclusively", "nobody else", "no one else"),
    "confidential": ("confidential", "confidentially", "confidence", "internal", "internally",
                     "private", "privately", "secret", "sensitive", "restricted",
                     "off the record", "need-to-know"),
    "unconfirmed": ("unconfirmed", "not confirmed", "not been confirmed", "unverified",
                    "not verified", "not been verified", "uncertain", "not certain",
                    "not decided", "undecided", "tentative", "tentatively", "preliminary",
                    "provisional", "may", "might", "possibly", "perhaps", "probably", "likely",
                    "suspected", "suspects", "alleged", "allegedly", "appears", "seems"),
    "approximate": ("approximately", "approx", "about", "around", "roughly", "estimated",
                    "estimate", "nearly", "almost"),
    "except": ("except", "excluding", "exception", "unless", "other than", "apart from"),
}
_BINDING_RE = re.compile(r"\b(?:must|shall|required|mandatory)\b")
_SOFT_RE = re.compile(r"\b(?:should|may|could|ideally|optional|optionally|advisory|"
                      r"acceptable|preferably|recommended|suggested)\b")


def _phrase_re(phrases: tuple[str, ...]) -> re.Pattern[str]:
    # Longest first; lookarounds instead of \b so a custom marker may end in punctuation.
    ordered = sorted(phrases, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, ordered)) + r")(?!\w)")


_QUALIFIER_RES = {group: _phrase_re(p) for group, p in QUALIFIERS.items()}


def dropped_qualifiers(a: str, b: str, extra: tuple[str, ...] = ()) -> list[str]:
    """The words in `a` that limited it and have no counterpart in `b`.

    One entry per group of QUALIFIERS (its first marker in `a`), then one per `extra`
    marker, then "must" and the like when `b` replaced it with something weaker.
    """
    a, b = normalize(a), normalize(b)
    found = []
    for pattern in _QUALIFIER_RES.values():
        hit = pattern.search(a)
        if hit and not pattern.search(b):
            found.append(hit.group())
    for marker in dict.fromkeys(normalize(m) for m in extra):
        pattern = _phrase_re((marker,))
        if marker and marker not in found and pattern.search(a) and not pattern.search(b):
            found.append(marker)
    # "You must cite" -> "Cite" is still an order, so only an added softener counts.
    binding = _BINDING_RE.search(a)
    if binding and not _BINDING_RE.search(b) and _SOFT_RE.search(b) and not _SOFT_RE.search(a):
        found.append(binding.group())
    return found
