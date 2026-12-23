"""Evaluate orthix on third-party data, and write EVALUATION.md.

    python bench/evaluate.py [CACHE_DIR]

Downloads pinned dataset versions (checked by SHA-256) into CACHE_DIR (default:
bench/.cache, ignored by git). No dataset text is stored in this repository. Needs the
network on the first run only, so it is not part of the test suite.
"""

import hashlib
import json
import os
import sys
import urllib.request

from orthix.extract import dropped_qualifiers, is_negated

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, os.pardir, "EVALUATION.md")

FWR = "https://raw.githubusercontent.com/CrowdDynamicsLab/facts_without_rules_emnlp_2026/" \
      "89992482449314d25b3d5f25f55ff578a165c1ba/data/"
SOURCES = {  # name: (url, sha256)
    "fwr_all.json": (FWR + "bound_handoff_phase2.json",
                     "fb33c6586ee95add1747e0ed984071207c2e857a5947564df337a62ad3db8338"),
    "fwr_seed.json": (FWR + "bound_handoff_seed.json",
                      "fbd962b1ac0f5c82ed3728cc94c733f3b6a014b80c2d9395b92c26e6e7904a2f"),
}


def fetch(name: str, cache: str) -> bytes:
    url, want = SOURCES[name]
    path = os.path.join(cache, name)
    if os.path.exists(path):
        with open(path, "rb") as fh:
            data = fh.read()
    else:
        request = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise SystemExit(f"{name}: SHA-256 is {got}, expected {want}")
    os.makedirs(cache, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return data


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"


def fwr(cache: str) -> dict:
    """Does the qualifier lexicon recognize gold boundary markers, and leave facts alone?"""
    seed = {s["scenario_id"] for s in json.loads(fetch("fwr_seed.json", cache))["scenarios"]}
    out = {}
    for s in json.loads(fetch("fwr_all.json", cache))["scenarios"]:
        split = out.setdefault("dev" if s["scenario_id"] in seed else "test",
                               {"markers": [], "facts": [], "types": {}})
        for m in s["boundary_markers"]:
            hit = bool(dropped_qualifiers(m["text"], ""))
            split["markers"].append((hit, hit or is_negated(m["text"])))
            split["types"].setdefault(m["type"], []).append(hit)
        split["facts"] += [bool(dropped_qualifiers(f["text"], "")) for f in s["operational_facts"]]
    return out


if __name__ == "__main__":
    result = fwr(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, ".cache"))
    for name, r in result.items():
        n = len(r["markers"])
        print(name, "lexicon", pct(sum(h for h, _ in r["markers"]), n),
              "| +negation", pct(sum(e for _, e in r["markers"]), n),
              "| facts flagged", pct(sum(r["facts"]), len(r["facts"])),
              {t: pct(sum(v), len(v)) for t, v in r["types"].items()})
