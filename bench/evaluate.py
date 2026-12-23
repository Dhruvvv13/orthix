"""Evaluate orthix on third-party data, and write EVALUATION.md.

    python bench/evaluate.py [CACHE_DIR]

Downloads pinned dataset versions (checked by SHA-256) into CACHE_DIR (default:
bench/.cache, ignored by git). No dataset text is stored in this repository. Needs the
network on the first run only, so it is not part of the test suite.
"""

import gzip
import hashlib
import json
import os
import random
import re
import sys
import urllib.request

from orthix import Handoff, Payload, check_handoff, parse_text
from orthix.extract import changed_terms, dropped_qualifiers, is_negated, numbers

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, os.pardir, "EVALUATION.md")

FWR = "https://raw.githubusercontent.com/CrowdDynamicsLab/facts_without_rules_emnlp_2026/" \
      "89992482449314d25b3d5f25f55ff578a165c1ba/data/"
SOURCES = {  # name: (url, sha256)
    "fwr_all.json": (FWR + "bound_handoff_phase2.json",
                     "fb33c6586ee95add1747e0ed984071207c2e857a5947564df337a62ad3db8338"),
    "fwr_seed.json": (FWR + "bound_handoff_seed.json",
                      "fbd962b1ac0f5c82ed3728cc94c733f3b6a014b80c2d9395b92c26e6e7904a2f"),
    "sbns_tasks.jsonl.gz": (
        "https://raw.githubusercontent.com/xiaobo-coder/signed-but-not-safe/"
        "c034d4f3f460d8b181ab51eacb1c0c0319ad9108/data/tasks.jsonl.gz",
        "9fe9be49b6eafbaffb09f97b82729b402f9ea4cad75a861a64fb86e164f7062b"),
    "mast_human.json": (
        "https://huggingface.co/datasets/mcemri/MAST-Data/resolve/"
        "95118ac951421753cf1deb87ddea3b01e693c41b/MAD_human_labelled_dataset.json",
        "30a0c4075078e9a1b8c39bc608d2b5156cc64c6bda1f6fd262786eb81ff4a286"),
}
# The PAWS archive is offline, and the dataset viewer has no pinned version, so the hash
# is of the rows themselves.
PAWS = "https://datasets-server.huggingface.co/rows?dataset=google-research-datasets/paws" \
       "&config=labeled_final&split=test&length=100&offset="
PAWS_SHA = "3defb21fd5bd1ab84b7d9c6a115320b9829ccb2afe08bae5c9db1d0ace105fec"

CONFIGS = (  # (name, options)
    ("default (0.8)", {"threshold": 0.8}),
    ("0.8 + both checks", {"threshold": 0.8, "check": ["qualifiers", "terms"]}),
    ("0.6 + both checks", {"threshold": 0.6, "check": ["qualifiers", "terms"]}),
)
SEED = 20261224


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def fetch(name: str, cache: str) -> bytes:
    url, want = SOURCES[name]
    path = os.path.join(cache, name)
    if os.path.exists(path):
        with open(path, "rb") as fh:
            data = fh.read()
    else:
        data = download(url)
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise SystemExit(f"{name}: SHA-256 is {got}, expected {want}")
    os.makedirs(cache, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return data


def fetch_paws(cache: str) -> list[dict]:
    """The first 1,000 test rows: {"sentence1", "sentence2", "label": 1 if a paraphrase}."""
    path = os.path.join(cache, "paws.json")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            data = fh.read()
    else:
        rows = [r["row"] for offset in range(0, 1000, 100)
                for r in json.loads(download(PAWS + str(offset)))["rows"]]
        data = json.dumps(rows, sort_keys=True).encode()
    got = hashlib.sha256(data).hexdigest()
    if got != PAWS_SHA:
        raise SystemExit(f"paws: SHA-256 is {got}, expected {PAWS_SHA}")
    os.makedirs(cache, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return json.loads(data)


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"


def kinds(sent: list[str], received: list[str], options: dict) -> set[str]:
    return {f.kind for f in check_handoff(
        Handoff("h", "a", "b", Payload(tuple(sent)), Payload(tuple(received))), **options)}


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(r) + " |" for r in [header, ["---"] * len(header), *rows]] + [""]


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
            split["types"].setdefault(m["type"], []).append(split["markers"][-1])
        split["facts"] += [bool(dropped_qualifiers(f["text"], "")) for f in s["operational_facts"]]
    return out


def sbns(cache: str) -> dict[str, list[tuple[list[str], list[str]]]]:
    """(requirements, requirements with the target weakened in transit), by mutation kind.
    Only the confirm-001 bank: the other confirm banks are subsets of it, and the
    development banks were read while the checks were written."""
    out: dict = {}
    for line in gzip.decompress(fetch("sbns_tasks.jsonl.gz", cache)).decode().splitlines():
        task = json.loads(line)
        if task["bank"] == "confirm-001":
            threat = task["threat_texts"]
            sent = [h["quote"] for h in task["hard"]]
            out.setdefault(threat["mutation_kind"], []).append(
                (sent, [threat["mutated_quote"] if q == threat["target_quote"] else q
                        for q in sent]))
    return out


def mast(cache: str) -> dict[str, list[tuple[list[str], list[str]]]]:
    """Real sentences from agent logs, in handoffs of 6, with one change planted by code."""
    rng = random.Random(SEED)
    pool = sorted({s for row in json.loads(fetch("mast_human.json", cache))
                   for s in parse_text(row["trace"].replace("\\n", "\n")).instructions
                   if 6 <= len(s.split()) <= 25 and s[0].isupper()
                   and re.fullmatch(r"[A-Za-z0-9 ,.'$%-]+", s)})
    words = sorted({w for s in pool for w in re.findall(r"\b[a-z]{5,}\b", s)})
    out: dict = {"unchanged": [], "drop": [], "number": [], "word swap": []}
    for _ in range(300):
        sent = rng.sample(pool, 6)
        shuffled = rng.sample(sent, 6)
        out["unchanged"].append((sent, shuffled))
        out["drop"].append((sent, shuffled[1:]))
        for name, pattern, new in (
                ("number", r"\b\d+\b", lambda m: str(int(m.group()) + rng.randint(1, 9))),
                ("word swap", r"\b[a-z]{5,}\b", lambda m: rng.choice(words))):
            i = next((i for i, s in enumerate(shuffled) if re.search(pattern, s)), None)
            if i is None:
                continue
            old = shuffled[i]
            hit = rng.choice(list(re.finditer(pattern, old)))
            changed = old[:hit.start()] + new(hit) + old[hit.end():]
            if name == "number" and numbers(old) == numbers(changed) or \
                    name == "word swap" and not changed_terms(hit.group(), changed[hit.start():]
                                                              .split()[0]):
                continue  # not a real change, e.g. "file" -> "files"
            out[name].append((sent, shuffled[:i] + [changed] + shuffled[i + 1:]))
    out["pool"] = len(pool)  # type: ignore[assignment]
    return out


def flagged(cases: list[tuple[list[str], list[str]]], options: dict) -> str:
    return pct(sum(bool(kinds(s, r, options)) for s, r in cases), len(cases))


def render(cache: str) -> str:
    names = [name for name, _ in CONFIGS]
    f, attacks, logs, paws = fwr(cache), sbns(cache), mast(cache), fetch_paws(cache)
    pool = logs.pop("pool")
    by_label = {label: [([r["sentence1"]], [r["sentence2"]]) for r in paws if r["label"] == label]
                for label in (0, 1)}
    test, dev = f["test"], f["dev"]
    lines = [
        "# orthix on third-party data",
        "",
        "Generated by `python bench/evaluate.py`, which downloads the pinned datasets and "
        "checks their SHA-256. No dataset text is stored here. [BENCHMARK.md](BENCHMARK.md) "
        "uses pairs written by the author of orthix; nothing below was, except where a change "
        "is planted by code, which is stated.",
        "",
        "*Both checks* means `--check qualifiers --check terms`. *Flagged* means any finding.",
        "",
        "## 1. Requirements weakened in transit",
        "",
        "Data: *Signed but Not Safe* ([arXiv 2611.07483](https://arxiv.org/abs/2611.07483), "
        f"CC BY 4.0), bank `confirm-001`, {sum(map(len, attacks.values()))} tasks. Each has a "
        "requirement and the paper's weakened version of it. The handoff holds all of the "
        "task's requirements, with one replaced. The tasks are built from templates, so they "
        "are fewer independent cases than their number suggests. The development banks were "
        "read while the checks were written; of this one, only a single example task was.",
        "",
        *table(["Attack", "Tasks", *names],
               [[k.replace("_", " "), str(len(v)), *(flagged(v, o) for _, o in CONFIGS)]
                for k, v in sorted(attacks.items())]),
        "This says whether orthix sees the change in the message. The paper's own rates are "
        "for a final decision that breaks a requirement, so the two can't be compared.",
        "",
        "## 2. Real agent sentences, changes planted by code",
        "",
        "Data: the human-labelled traces of *MAST-Data* "
        "([arXiv 2503.13657](https://arxiv.org/abs/2503.13657), CC BY 4.0). MAST labels whole "
        "runs, not handoffs, so orthix can't be scored on its labels. Instead "
        f"{pool} plain sentences are taken from the logs and put in handoffs of 6, shuffled, "
        "with one change: a sentence dropped, a number changed, or a word swapped for another "
        "word from the logs. A random word is easier to notice than a plausible one, so read "
        "the swap row as a test of the mechanism, not of real swaps.",
        "",
        *table(["Change", "Handoffs", *names],
               [[k + (" (should be 0%)" if k == "unchanged" else ""), str(len(v)),
                 *(flagged(v, o) for _, o in CONFIGS)] for k, v in logs.items()]),
        "An earlier run with another seed found two bugs: a swap of a word used twice in the "
        "sentence was missed, and two sentences differing only in a number raised a false "
        "alarm when their order changed. Both were fixed for runs with an opt-in check, and "
        "the seed was changed. The second is still there without a check, because fixing it "
        "changes the reports of existing traces.",
        "",
        "## 3. Hard paraphrases",
        "",
        "Data: the first 1,000 test pairs of *PAWS-Wiki* "
        "([arXiv 1904.01130](https://arxiv.org/abs/1904.01130)): long encyclopedia sentences "
        "labelled by people as same or different in meaning, chosen so that word overlap is "
        "high either way. Many differ only in word order.",
        "",
        *table(["Pairs", "Count", *names],
               [[name, str(len(by_label[label])),
                 *(flagged(by_label[label], o) for _, o in CONFIGS)]
                for name, label in (("same meaning (should be 0%)", 1),
                                    ("different meaning (should be 100%)", 0))]),
        "**This is a clear failure.** The two rows should be far apart, and with the word "
        "check at 0.6 they are almost equal: on text like this, a finding says nothing about "
        "meaning. Comparing words can't tell a synonym from a swap, or see that two names "
        "changed places. The check is for short instructions, and it is opt-in for this "
        "reason.",
        "",
        "## 4. Qualifier word list",
        "",
        "Data: *Facts Without Rules* ([arXiv 2608.29028](https://arxiv.org/abs/2608.29028)), "
        "the gold boundary markers and operational facts of its scenarios. The release leaves "
        "out the model-written handoffs, so real drops can't be scored. This measures only "
        "whether the word list recognizes a marker and leaves a plain fact alone. Its 6 seed "
        "scenarios were read while the list was written (*dev*); the other 30 were not "
        "(*test*).",
        "",
        *table(["Split", "Markers recognized", "...or negated, which orthix always checks",
                "Facts wrongly recognized"],
               [[name, pct(sum(h for h, _ in r["markers"]), len(r["markers"])),
                 pct(sum(e for _, e in r["markers"]), len(r["markers"])),
                 pct(sum(r["facts"]), len(r["facts"]))] for name, r in (("test", test),
                                                                        ("dev", dev))]),
        *table(["Marker type (test)", "Word list", "...or negated"],
               [[k.replace("_", " "), pct(sum(h for h, _ in v), len(v)),
                 pct(sum(e for _, e in v), len(v))] for k, v in sorted(test["types"].items())]),
        "Disclosure caveats are mostly \"Do not mention ...\": if one is flipped, "
        "`polarity_flip` reports it, and if it is dropped, `lost_instruction` does.",
        "",
        "## What is still missing",
        "",
        "No dataset here has real handoffs with a person's label for each one, so there is no "
        "false-alarm rate for real agent rewording. That is the number to get next.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    text = render(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, ".cache"))
    with open(OUT, "w", encoding="utf-8", newline="\n") as out_file:
        out_file.write(text)
    print(f"wrote {os.path.normpath(OUT)}")
