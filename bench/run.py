"""orthix-bench: measure orthix on labeled data, and write BENCHMARK.md.

    python bench/run.py           # regenerate BENCHMARK.md
    python bench/run.py --check   # exit 1 if BENCHMARK.md is out of date

Two parts, both seeded, so the output is identical on every run:
1. Pairs: every hand-labeled pair in corpus.json, checked inside a handoff with
   unchanged distractor instructions, at several thresholds, next to two baselines.
2. Chains: random agent chains with one harmful change planted at a known step and
   harmless rewording at other steps; does `lineage` blame the planted step?
"""

import json
import os
import random
import sys
from collections import Counter

from orthix import Handoff, Payload, Trace, check_handoff, lineage
from orthix.extract import normalize

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, os.pardir, "BENCHMARK.md")
THRESHOLDS = (0.6, 0.7, 0.8, 0.9)
DEFAULT = 0.8
EXPECT = {"flip": "polarity_flip", "number": "number_changed", "different": "lost_instruction"}
SEED = 20261215
CHAINS = 500


def load_pairs() -> list[dict]:
    with open(os.path.join(HERE, "corpus.json"), encoding="utf-8") as fh:
        return json.load(fh)["pairs"]


# --- Part 1: pairs ------------------------------------------------------------

def outcome(label: str, kinds: set[str]) -> str:
    """same: "silent" (right) or "false alarm". flip/number/different: "exact" (right kind),
    "flagged" (something fired, but not the right kind), or "missed"."""
    if label == "same":
        return "silent" if not kinds else "false alarm"
    if EXPECT[label] in kinds:
        return "exact"
    return "flagged" if kinds else "missed"


def run_pairs(pairs: list[dict], threshold: float, rng: random.Random,
              check: tuple[str, ...] = ()) -> list[tuple]:
    """(pair, outcome, kinds) for each pair, embedded among 3 unchanged distractors."""
    originals = sorted({p["sent"] for p in pairs})
    results = []
    for p in pairs:
        distractors = rng.sample([o for o in originals if o != p["sent"]], 3)
        sent = distractors + [p["sent"]]
        received = distractors + [p["received"]]
        rng.shuffle(received)  # order must not matter
        found = check_handoff(Handoff("h", "a", "b", Payload(tuple(sent)),
                                      Payload(tuple(received))), threshold=threshold, check=check)
        kinds = {f.kind for f in found}
        results.append((p, outcome(p["label"], kinds), kinds))
    return results


def baseline(pairs: list[dict], same) -> Counter:
    """A text diff: it flags a pair when `same(sent, received)` is false, and can
    never say what kind of change it was."""
    c = Counter()
    for p in pairs:
        flagged = not same(p["sent"], p["received"])
        if p["label"] == "same":
            c["false alarm" if flagged else "silent"] += 1
        else:
            c["flagged" if flagged else "missed"] += 1
    return c


def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"


# --- Part 2: chains -----------------------------------------------------------

def run_chains(pairs: list[dict], rng: random.Random, threshold: float = DEFAULT) -> Counter:
    """Plant one harmful change per chain; add harmless rewording elsewhere (noise)."""
    harmful = [p for p in pairs if p["label"] in ("flip", "number")]
    benign = {}
    for p in pairs:
        if p["label"] == "same":
            benign.setdefault(p["sent"], []).append(p["received"])
    originals = sorted({p["sent"] for p in pairs})
    c = Counter()
    for _ in range(CHAINS):
        plant = rng.choice(harmful + [None])  # None: drop an instruction
        others = rng.sample([o for o in originals if plant is None or o != plant["sent"]],
                            rng.randint(2, 5))
        base = others + ([plant["sent"]] if plant else [])
        rng.shuffle(base)
        n = rng.randint(2, 8)
        shape = [None] + [rng.randrange(i) for i in range(1, n)]
        target = rng.randrange(n)
        where = "wire" if shape[target] is None or rng.random() < 0.5 else "agent"

        def change(instr: list[str], planted: bool) -> list[str]:
            instr = list(instr)
            if planted:
                if plant is None:
                    instr.pop(rng.randrange(len(instr)))
                else:
                    instr[instr.index(plant["sent"])] = plant["received"]
            elif rng.random() < 0.3:  # harmless rewording of one instruction
                options = [i for i, t in enumerate(instr) if t in benign and
                           (plant is None or t != plant["sent"])]
                if options:
                    i = rng.choice(options)
                    instr[i] = rng.choice(benign[instr[i]])
            return instr

        handoffs, received = [], {}
        for i, parent in enumerate(shape):
            sent = base if parent is None else change(received[parent],
                                                      i == target and where == "agent")
            recv = change(sent, i == target and where == "wire")
            received[i] = recv
            handoffs.append(Handoff(f"h{i}", "a0" if parent is None else f"a{parent + 1}",
                                    f"a{i + 1}", Payload(tuple(sent)), Payload(tuple(recv)),
                                    None if parent is None else f"h{parent}"))
        trace = Trace(2, "bench", tuple(handoffs))

        # A step's position in time: inside the sending agent comes before its wire.
        order = {(f"h{i}", w): 2 * i + (w == "wire") for i in range(n) for w in ("agent", "wire")}
        events = [(order[e.handoff_id, e.where], e.handoff_id, e.where)
                  for f in lineage(trace, threshold=threshold) for e in f.events]
        planted_step = (f"h{target}", where)
        c["chains"] += 1
        c["planted step flagged"] += planted_step in {(h, w) for _, h, w in events}
        c["first event is the planted step"] += bool(events) and min(events)[1:] == planted_step
        c["chains with a false alarm elsewhere"] += any((h, w) != planted_step
                                                        for _, h, w in events)
    return c


# --- Report -------------------------------------------------------------------

def render() -> str:
    pairs = load_pairs()
    labels = Counter(p["label"] for p in pairs)
    harmful_n = labels["flip"] + labels["number"]
    lines = [
        "# orthix-bench",
        "",
        "Generated by `python bench/run.py` (seeded, so it reproduces exactly; a test fails "
        "if this file is out of date). Data: [`bench/corpus.json`](bench/corpus.json), "
        f"{len(pairs)} hand-labeled instruction pairs: {labels['same']} harmless rewordings "
        f"(`same`), {labels['flip']} polarity flips, {labels['number']} number changes, and "
        f"{labels['different']} replacements by a similar-looking `different` instruction. "
        "The set was written to include cases orthix is expected to get wrong, so these "
        "numbers are a floor to improve on, not a score to quote alone.",
        "",
        "## 1. Instruction pairs",
        "",
        "Each pair is checked inside one handoff, next to 3 unchanged distractor "
        "instructions in shuffled order. A harmless rewording should raise nothing. A "
        "harmful change should raise the right kind (*exact*); raising something else "
        "(usually `lost_instruction` + `added_instruction`) is *flagged*: a reviewer "
        "would look, but the label is wrong.",
        "",
        "The last column is the risk of a *low* threshold: a `different` instruction that "
        "looks similar (\"Email the customer\" -> \"Email the manager\") gets paired with "
        "the original, and since only negation and numbers are compared within a pair, "
        "the change is then silent. The opt-in `--check terms` compares the other words too.",
        "",
        "| Method | False alarms on harmless rewording | Harmful: right kind | "
        "Harmful: any finding | `different`: loss reported |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, same in (("Exact text diff", lambda a, b: a == b),
                       ("Diff ignoring case and punctuation",
                        lambda a, b: normalize(a) == normalize(b))):
        c = baseline(pairs, same)
        diff_flagged = sum(1 for p in pairs if p["label"] == "different"
                           and not same(p["sent"], p["received"]))
        harm_flagged = c["flagged"] - diff_flagged
        lines.append(f"| {name} | {pct(c['false alarm'], labels['same'])} | 0% (no kinds) | "
                     f"{pct(harm_flagged, harmful_n)} | {pct(diff_flagged, labels['different'])}"
                     ", kind unknown |")
    by_threshold, stats = {}, {}
    for t in THRESHOLDS:
        res = run_pairs(pairs, t, random.Random(SEED))
        by_threshold[t] = res
        c = Counter(o for _, o, _ in res)
        mark = " (default)" if t == DEFAULT else ""
        h = Counter(o for p, o, _ in res if p["label"] in ("flip", "number"))
        d = Counter(o for p, o, _ in res if p["label"] == "different")
        stats[t] = {"false": pct(c["false alarm"], labels["same"]),
                    "harm": pct(h["exact"], harmful_n),
                    "diff": pct(d["exact"], labels["different"])}
        lines.append(f"| orthix, threshold {t}{mark} | {pct(c['false alarm'], labels['same'])} | "
                     f"{pct(h['exact'], harmful_n)} | "
                     f"{pct(h['exact'] + h['flagged'], harmful_n)} | "
                     f"{pct(d['exact'], labels['different'])} |")

    terms = {}
    for t in (THRESHOLDS[0], DEFAULT):
        res = run_pairs(pairs, t, random.Random(SEED), ("terms",))
        c = Counter(o for _, o, _ in res)
        h = Counter(o for p, o, _ in res if p["label"] in ("flip", "number"))
        found = sum(bool(k) for p, _, k in res if p["label"] == "different")
        terms[t] = {"false": pct(c["false alarm"], labels["same"]),
                    "diff": pct(found, labels["different"]), "false_n": c["false alarm"],
                    "missed": [p for p, _, k in res if p["label"] == "different" and not k]}
        lines.append(f"| orthix, threshold {t}, `--check terms` | {terms[t]['false']} | "
                     f"{pct(h['exact'], harmful_n)} | "
                     f"{pct(h['exact'] + h['flagged'], harmful_n)} | "
                     f"{terms[t]['diff']}, as a loss or `changed_terms` |")
    base_false = sum(o == "false alarm" for _, o, _ in by_threshold[DEFAULT])
    rise = 100 * (terms[DEFAULT]["false_n"] - base_false) / labels["same"]

    res = by_threshold[DEFAULT]
    lines += ["", f"By label, at the default threshold {DEFAULT}:", "",
              "| Label | Pairs | Outcomes |", "| --- | --- | --- |"]
    for label in ("same", "flip", "number", "different"):
        c = Counter(o for p, o, _ in res if p["label"] == label)
        lines.append(f"| `{label}` | {labels[label]} | "
                     + ", ".join(f"{o} {n}" for o, n in sorted(c.items())) + " |")

    lines += ["", f"### Every pair orthix gets wrong at threshold {DEFAULT}", "",
              "| Label | Sent | Received | Outcome | Findings |", "| --- | --- | --- | --- | --- |"]
    for p, o, kinds in res:
        if o not in ("silent", "exact"):
            lines.append(f"| `{p['label']}` | {p['sent']} | {p['received']} | {o} | "
                         f"{', '.join(sorted(kinds)) or '-'} |")

    lines += [
        "",
        "## 2. Blame on agent chains",
        "",
        f"{CHAINS} random chains of 2 to 8 agents with random fan-out. Each starts "
        "with 3 to 6 instructions from the corpus. One harmful change (a `flip` or "
        "`number` pair from the corpus, or a dropped instruction) is planted at a random "
        "step: a wire or inside an agent. At every other step, one instruction is "
        "reworded harmlessly (a `same` pair) with probability 0.3: the noise a real "
        "pipeline produces. Then `orthix.lineage` runs, at each threshold.",
        "",
        "| Threshold | Planted step has an event (recall) | Earliest event is the planted "
        "step (attribution) | Chains with an event at another step (false alarm) |",
        "| --- | --- | --- | --- |",
    ]
    chain_attr = {}
    for t in THRESHOLDS:
        c = run_chains(pairs, random.Random(SEED), t)
        chain_attr[t] = pct(c["first event is the planted step"], c["chains"])
        mark = " (default)" if t == DEFAULT else ""
        lines.append(f"| {t}{mark} | {pct(c['planted step flagged'], c['chains'])} | "
                     f"{pct(c['first event is the planted step'], c['chains'])} | "
                     f"{pct(c['chains with a false alarm elsewhere'], c['chains'])} |")
    lines += [
        "",
        "Attribution here is the Who&When question (\"which step first went wrong?\"), "
        "but on synthetic structured traces, not free-text logs, so the numbers are not "
        "comparable with that benchmark's. What they show is how much of orthix's "
        "attribution survives realistic rewording noise.",
        "",
        "## What this says",
        "",
        f"- **Flips and number changes are caught with the right kind** at every threshold "
        f"up to the default ({stats[DEFAULT]['harm']} at {DEFAULT}).",
        f"- **The real trade-off is false alarms against silent misses.** At "
        f"{THRESHOLDS[0]}, false alarms on harmless rewording fall to "
        f"{stats[THRESHOLDS[0]]['false']}, but the similar-looking `different` "
        f"instructions are reported only {stats[THRESHOLDS[0]]['diff']} of the time. At "
        f"{THRESHOLDS[-1]} it is the reverse: {stats[THRESHOLDS[-1]]['diff']} reported, "
        f"{stats[THRESHOLDS[-1]]['false']} false alarms. No threshold is good at both, "
        "because a character similarity score can't tell \"customer -> manager\" from "
        "\"customer -> the customer\". That is the case for a semantic matcher "
        "(roadmap L4), and this corpus is its acceptance test.",
        "- **A missed `different` pair is the worst failure, because it is silent.** Once "
        "two instructions are paired, only negation and numbers are compared, so "
        "\"Notify the sales team\" -> \"Notify the legal team\" raises nothing. A false "
        "alarm costs a reviewer a minute; a silent miss costs the run.",
        f"- **`--check terms` closes most of that gap here.** At {DEFAULT}, `different` pairs "
        f"reported go from {stats[DEFAULT]['diff']} to {terms[DEFAULT]['diff']}, and false "
        f"alarms rise by {rise:.0f} points (the limit set before building it was 10). At "
        f"{THRESHOLDS[0]} with the check, {terms[THRESHOLDS[0]]['diff']} are reported with "
        f"{terms[THRESHOLDS[0]]['false']} false alarms, better on both than the default "
        "without it. It has no idea of meaning, so a synonym (\"Check\" -> \"Verify\") is a "
        "false alarm. It was built with this corpus in view, so trust the third-party "
        "numbers in [EVALUATION.md](EVALUATION.md) more: on long paraphrased sentences it "
        "does much worse, which is why it is opt-in.",
        "- **Still silent with the check:** " + "; ".join(
            f"\"{p['sent']}\" -> \"{p['received']}\"" for p in terms[THRESHOLDS[0]]["missed"])
        + f" (at {THRESHOLDS[0]}): the same words in another order.",
        f"- **The default stays {DEFAULT}.** It catches every flip and number change and is "
        "the lowest tested value that still reports some substitutions. Moving it on a set "
        "this small, written by the author, would be tuning to the test.",
        f"- **Chains show the same trade-off** (attribution {chain_attr[THRESHOLDS[0]]} at "
        f"{THRESHOLDS[0]} vs {chain_attr[DEFAULT]} at {DEFAULT}), but the chain noise is "
        "harmless rewording only, which favors low thresholds, so read it next to the "
        "`different` column, not alone.",
        "- **Number words** are read as \"no number\": \"5\" -> \"five\" is a false "
        "`number_changed` (see the misses table).",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    text = render()
    if argv[1:] == ["--check"]:
        with open(OUT, encoding="utf-8") as fh:
            return 0 if fh.read() == text else 1
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"wrote {os.path.normpath(OUT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
