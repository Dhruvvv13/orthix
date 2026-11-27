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
