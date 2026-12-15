"""Plain-text handoffs: turn a prose message into a Payload, deterministically.

    Do not email the customer. Cite at least 3 sources.
    - Keep the report under 800 words
    budget_usd: 500
    region = EU

gives instructions ("Do not email the customer", "Cite at least 3 sources", "Keep the report
under 800 words") and values {"budget_usd": 500, "region": "EU"}. Rules:

- A line `key: value` or `key = value` is a value when the key is one word (letters,
  digits, `_`, `.`, `-`) and the value is a number, `true`/`false`, or at most 3 words.
  Otherwise ("Note: never share raw data") the whole line is an instruction.
- Every other line is split into sentences, and each sentence is an instruction. Bullets
  (`-`, `*`, `+`, `1.`, `2)`) are removed first. Markdown headings and short lines ending
  in ":" ("Constraints:") are labels, not instructions.
- Tasks are not read from text; use the JSON form for tasks.

This module imports only orthix.model.
"""

import re
from decimal import Decimal

from orthix.model import Payload, Value

_BULLET = re.compile(r"^\s*(?:[-*+\u2022]|\d{1,3}[.)])\s+")
_PAIR = re.compile(r"^([A-Za-z_][\w.\-]*)\s*[:=]\s*(\S.*)$")
# A sentence ends at . ! or ? followed by space and a capital letter, digit, or quote, so
# "2.4 hours" and "e.g. this" stay whole. ponytail: "Mr. Smith" splits; add an
# abbreviation list if real messages hit it.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\u201c])")
_NUMBER = re.compile(r"^[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")


def parse_text(text: str) -> Payload:
    """The Payload a plain-text message describes. Never raises for any string."""
    instructions: list[str] = []
    values: dict[str, Value] = {}
    for raw in text.splitlines():
        line = _BULLET.sub("", raw).strip()
        if not line or line.startswith("#") or _is_label(line):
            continue
        pair = _PAIR.match(line)
        if pair and _is_value(pair.group(2)):
            # ponytail: a repeated key keeps the last value, like JSON would; trace JSON
            # rejects duplicates, but prose has no syntax to reject.
            values[pair.group(1).lower()] = _value(pair.group(2).strip())
            continue
        # A sentence's final period is punctuation, not part of the instruction (matching
        # ignores it anyway; reports quote the text).
        for sentence in _SENTENCE_END.split(line):
            sentence = sentence.strip().removesuffix(".").rstrip()
            if sentence:
                instructions.append(sentence)
    return Payload(tuple(instructions), values)


def _is_label(line: str) -> bool:
    return line.endswith(":") and len(line.split()) <= 4


def _is_value(text: str) -> bool:
    text = text.strip()
    return bool(_NUMBER.match(text)) or text.lower() in ("true", "false") \
        or len(text.split()) <= 3


def _value(text: str) -> Value:
    if text.lower() in ("true", "false"):
        return text.lower() == "true"
    if _NUMBER.match(text):
        number = Decimal(text.replace(",", ""))
        return int(number) if number == number.to_integral_value() and "." not in text \
            else float(number)
    return text
