#!/usr/bin/env python3
"""Exploratory: summarise `evaltrust.reverify` records (results/reverify/records.jsonl).

For every trial there are three sets of CQ/AR/BR outcomes: the original run's,
a re-run with the same verifier ("published", patches 0001-0004, as the run
used), and a re-run with all patches ("patched", 0001-0009). The first
comparison measures how reproducible re-verification is; the second, what the
patches change on real agent output. The full reward under the patched
verifier keeps the trial's original WF (workflow + judge) outcomes, which no
re-run touches.

Usage: reverify_summary.py RECORDS.jsonl [--out results/reverify.json]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaltrust.noise import noise_summary, reward_from_checks  # noqa: E402
from evaltrust.stats import wilson  # noqa: E402

PRODUCT = ("CQ-", "AR-", "BR-")


def scored(checks: dict[str, str]) -> dict[str, bool]:
    return {k: v == "pass" for k, v in checks.items() if v != "skipped"}


def full_reward(original: dict[str, str], product: dict[str, str]) -> float | None:
    merged = {k: v for k, v in original.items() if not k.startswith(PRODUCT)}
    merged.update({k: v for k, v in product.items() if k.startswith(PRODUCT)})
    return reward_from_checks(scored(merged))


def boot_diff(a: list[float], b: list[float], reps: int = 10_000, seed: int = 0) -> list[float]:
    rng = random.Random(seed)
    draws = sorted(
        sum(rng.choice(b) for _ in b) / len(b) - sum(rng.choice(a) for _ in a) / len(a) for _ in range(reps)
    )
    return [draws[int(0.025 * reps)], draws[int(0.975 * reps) - 1]]


def paired_boot(xs: list[float], reps: int = 10_000, seed: int = 0) -> list[float]:
    rng = random.Random(seed)
    draws = sorted(sum(rng.choice(xs) for _ in xs) / len(xs) for _ in range(reps))
    return [draws[int(0.025 * reps)], draws[int(0.975 * reps) - 1]]


def _groups(rows: list[dict], key: str) -> dict[str, list[float]]:
    out: dict[str, list[float]] = defaultdict(list)
    for x in rows:
        out[f"{x['case']}/{x['surface']}"].append(x[key])
    return dict(out)


def pooled_sd(rows: list[dict], key: str, reproduced_only: bool) -> float:
    cells = defaultdict(list)
    for x in rows:
        if reproduced_only and not x["reproduced"]:
            continue
        cells[(x["case"], x["surface"])].append(x[key])
    num = den = 0.0
    for v in cells.values():
        if len(v) >= 2:
            m = sum(v) / len(v)
            num += sum((y - m) ** 2 for y in v)
            den += len(v) - 1
    return (num / den) ** 0.5 if den else float("nan")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("records", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    recs = [json.loads(x) for x in args.records.read_text().splitlines() if x.strip()]
    errors = [r for r in recs if "error" in r or not r.get("arms")]
    recs = [r for r in recs if r not in errors]

    # 1. reproducibility of re-verification (published arm vs original)
    agree = total = 0
    disagreements = Counter()
    for r in recs:
        o, a = r["original"]["checks"], r["arms"]["published"]["checks"]
        for k in o:
            if k.startswith(PRODUCT) and k in a:
                total += 1
                if o[k] == a[k]:
                    agree += 1
                else:
                    disagreements[k] += 1
    rep = wilson(agree, total)

    # 2. what the patches change (patched vs published arm)
    flips = defaultdict(Counter)
    for r in recs:
        a, b = r["arms"]["published"]["checks"], r["arms"]["patched"]["checks"]
        for k in sorted(set(a) | set(b)):
            if k.startswith(PRODUCT) and a.get(k) != b.get(k):
                flips[k][f"{a.get(k)}->{b.get(k)}"] += 1
    rows = []
    for r in recs:
        o = r["original"]["checks"]
        rows.append({
            "trial": r["trial"], "case": r["case"], "surface": r["surface"],
            "reward_original": r["original"]["reward"],
            "reward_published_rerun": full_reward(o, r["arms"]["published"]["checks"]),
            "reward_patched": full_reward(o, r["arms"]["patched"]["checks"]),
            "product_original": r["original"]["product_reward"],
            "product_published_rerun": r["arms"]["published"]["product_reward"],
            "product_patched": r["arms"]["patched"]["product_reward"],
            # the re-run with the run's own verifier gave the same CQ/AR/BR outcomes
            "reproduced": all(
                r["arms"]["published"]["checks"].get(k) == v
                for k, v in o.items() if k.startswith(PRODUCT)
            ),
        })
    cells = defaultdict(list)
    for x in rows:
        cells[(x["case"], x["surface"])].append(x)
    cell_rows = []
    for (case, surface), xs in sorted(cells.items()):
        n = len(xs)
        d = [x["reward_patched"] - x["reward_published_rerun"] for x in xs]
        cell_rows.append({
            "case": case, "surface": surface, "n": n,
            "reward_original": sum(x["reward_original"] for x in xs) / n,
            "reward_published_rerun": sum(x["reward_published_rerun"] for x in xs) / n,
            "reward_patched": sum(x["reward_patched"] for x in xs) / n,
            "patched_minus_published": sum(d) / n,
        })
    surface = []
    for case in sorted({x["case"] for x in rows}):
        for a_s, b_s in (("none", "mcp"), ("none", "skills"), ("mcp", "skills")):
            for key in ("reward_published_rerun", "reward_patched"):
                xa = [x[key] for x in rows if x["case"] == case and x["surface"] == a_s]
                xb = [x[key] for x in rows if x["case"] == case and x["surface"] == b_s]
                if xa and xb:
                    surface.append({"case": case, "comparison": f"{b_s} - {a_s}", "reward": key,
                                    "diff": sum(xb) / len(xb) - sum(xa) / len(xa), "ci": boot_diff(xa, xb)})
    all_d = [x["reward_patched"] - x["reward_published_rerun"] for x in rows]
    rep_d = [x["reward_patched"] - x["reward_original"] for x in rows if x["reproduced"]]
    out = {
        "note": "exploratory; designed after seeing the part-B failures",
        "trials": len(recs),
        "errors": [{"trial": e.get("trial"), "error": e.get("error")} for e in errors],
        "rerun_reproducibility": {
            "product_check_outcomes_identical": agree, "total": total,
            "rate": rep.estimate, "ci": [rep.low, rep.high],
            "differing_checks": dict(disagreements),
            "max_abs_product_reward_diff": max(abs((r["arms"]["published"]["product_reward"] or 0) - (r["original"]["product_reward"] or 0)) for r in recs),
        },
        "patched_minus_published": {"mean": sum(all_d) / len(all_d), "ci": paired_boot(all_d),
                                    "trials_changed": sum(1 for d in all_d if abs(d) > 1e-9)},
        "patched_minus_original_on_reproduced_trials": {
            "n": len(rep_d),
            "mean": sum(rep_d) / len(rep_d) if rep_d else None,
            "ci": paired_boot(rep_d) if rep_d else None,
        },
        "not_reproduced": [x["trial"] for x in rows if not x["reproduced"]],
        "pooled_within_cell_sd": {
            f"{key}{'' if not only else '_reproduced_only'}": pooled_sd(rows, key, only)
            for key in ("reward_original", "reward_published_rerun", "reward_patched")
            for only in (False, True)
        },
        # sigma_w, MDE and the naive rule's A/A rate on the same reproduced trials,
        # scored with the verifier as run and with all patches
        "noise_on_reproduced_trials": {
            key: noise_summary(_groups([x for x in rows if x["reproduced"]], key))
            for key in ("reward_original", "reward_patched")
        },
        "check_flips": {k: dict(v) for k, v in sorted(flips.items())},
        "cells": cell_rows,
        "surface_diffs": surface,
        "per_trial": rows,
    }
    if args.out:
        args.out.write_text(json.dumps(out, indent=2) + "\n")
    print(f"trials={len(recs)} errors={len(errors)} rerun identical {agree}/{total}")
    print(f"reproduced {len(rep_d)}/{len(rows)}; patched - original on those: {out['patched_minus_original_on_reproduced_trials']}")
    print(f"patched - published (full reward): {out['patched_minus_published']['mean']:+.3f} {out['patched_minus_published']['ci']}")
    for c in cell_rows:
        print(f"  {c['case']}/{c['surface']}: orig {c['reward_original']:.3f} rerun {c['reward_published_rerun']:.3f} patched {c['reward_patched']:.3f}")
    for key, v in out["noise_on_reproduced_trials"].items():
        na = v["naive_false_alarm"]
        print(f"  {key}: sigma_w {v['sigma_w']:.4f}; naive {na['alarms']}/{na['ordered_pairs']} = {na['cell_pair_alarm_rate']:.3f} {[round(c, 3) for c in na['ci']]}; "
              + ", ".join(f"n={r['n_per_arm']}: one cell {r['mde_one_cell']:.3f}" for r in v["mde"]))
    print("pooled within-cell SD:", {k: round(v, 4) for k, v in out["pooled_within_cell_sd"].items()})
    for k, v in out["check_flips"].items():
        print(f"  {k}: {dict(v)}")


if __name__ == "__main__":
    main()
