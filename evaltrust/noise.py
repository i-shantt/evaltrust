"""Run-to-run noise analysis for repeated Harbor trials (HYPOTHESES.md, parts B and D).

Input: Harbor job directories (or a latest.json from the patched ingest).
Output: per-cell means with CIs, pooled within-cell SD, per-check flip rates,
MDE tables, the naive single-run false-alarm rate, and the regression gate's
A/A false-alarm rate and power on synthetic regressions.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path

from . import gate as gate_mod
from .stats import bootstrap, mde_two_sample, mean, pooled_within_sd, t_mean_ci, wilson

DOUBLE = ("AR-", "BR-")
JUDGE_CHECKS = ("WF-E-01", "WF-E-02", "WF-T-01", "WF-T-02")


def check_group(cid: str) -> str:
    if cid in JUDGE_CHECKS:
        return "WF-judge"
    if cid.startswith("WF-"):
        return "WF-rule"
    return cid.split("-")[0]


def reward_from_checks(checks: dict[str, bool], exclude: tuple[str, ...] = ()) -> float | None:
    """Upstream reward: weighted pass rate, AR/BR weight 2, others 1.

    `checks` holds applicable checks only (planned-N/A skips removed), which
    is what report.py scores."""
    rows = [(cid, ok) for cid, ok in checks.items() if cid not in exclude]
    if not rows:
        return None
    w = [(2 if cid.startswith(DOUBLE) else 1, ok) for cid, ok in rows]
    return sum(x for x, ok in w if ok) / sum(x for x, _ in w)


def cell_label(t: dict) -> str:
    return f"{t['case']}/{t['surface']}"


def prepare(trials: list[dict]) -> list[dict]:
    out = []
    for t in trials:
        t = dict(t)
        t["reward_recomputed"] = reward_from_checks(t.get("checks") or {})
        t["reward_no_judge"] = reward_from_checks(t.get("checks") or {}, JUDGE_CHECKS)
        out.append(t)
    return out


def per_cell(trials: list[dict], key: str = "reward") -> list[dict]:
    groups: dict[str, list[float]] = defaultdict(list)
    for t in trials:
        if t.get(key) is not None:
            groups[cell_label(t)].append(float(t[key]))
    rows = []
    for cell, xs in sorted(groups.items()):
        tci = t_mean_ci(xs)
        bci = bootstrap(xs, mean, reps=5000, seed=1) if len(xs) >= 2 else None
        rows.append(
            {
                "cell": cell,
                "n": len(xs),
                "rewards": xs,
                "mean": mean(xs),
                "sd": statistics.stdev(xs) if len(xs) >= 2 else None,
                "t_ci": [max(0.0, tci.low), min(1.0, tci.high)] if len(xs) >= 2 else None,
                "boot_ci": [bci.low, bci.high] if bci else None,
                "min": min(xs),
                "max": max(xs),
            }
        )
    return rows


def flip_rates(trials: list[dict]) -> dict:
    by_cell_check: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for t in trials:
        for cid, ok in (t.get("checks") or {}).items():
            by_cell_check[(cell_label(t), cid)].append(bool(ok))
    per_check: dict[str, dict] = {}
    group_pairs: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for (cell, cid), outcomes in by_cell_check.items():
        if len(outcomes) < 2:
            continue
        row = per_check.setdefault(cid, {"cells": 0, "flipping_cells": 0, "pairs": 0, "discordant": 0, "pass": 0, "n": 0})
        row["cells"] += 1
        row["flipping_cells"] += int(len(set(outcomes)) > 1)
        k = sum(outcomes)
        n = len(outcomes)
        pairs = n * (n - 1) // 2
        disc = k * (n - k)
        row["pairs"] += pairs
        row["discordant"] += disc
        row["pass"] += k
        row["n"] += n
        g = check_group(cid)
        group_pairs[g][0] += disc
        group_pairs[g][1] += pairs
    rows = []
    for cid, r in sorted(per_check.items()):
        fr = wilson(r["flipping_cells"], r["cells"])
        rows.append(
            {
                "check": cid,
                "group": check_group(cid),
                "cells": r["cells"],
                "flipping_cells": r["flipping_cells"],
                "flip_rate": fr.estimate,
                "flip_ci": [fr.low, fr.high],
                "pairwise_disagreement": r["discordant"] / r["pairs"] if r["pairs"] else None,
                "pass_rate": r["pass"] / r["n"] if r["n"] else None,
            }
        )
    groups = {
        g: {"discordant_pairs": d, "pairs": p, "disagreement": d / p if p else None}
        for g, (d, p) in sorted(group_pairs.items())
    }
    return {"per_check": rows, "groups": groups}


def group_disagreement_ci(trials: list[dict], *, reps: int = 2000, seed: int = 3) -> dict:
    """Bootstrap over cells for the WF vs CQ pairwise-disagreement comparison (B2)."""
    cells = sorted({cell_label(t) for t in trials})
    by_cell = defaultdict(list)
    for t in trials:
        by_cell[cell_label(t)].append(t)

    def stat(sample_cells: list[str]) -> float:
        pooled = [t for c in sample_cells for t in by_cell[c]]
        g = flip_rates(pooled)["groups"]
        wf_d = sum(g.get(k, {}).get("discordant_pairs", 0) for k in ("WF-rule", "WF-judge"))
        wf_p = sum(g.get(k, {}).get("pairs", 0) for k in ("WF-rule", "WF-judge"))
        cq = g.get("CQ", {})
        if not wf_p or not cq.get("pairs"):
            return 0.0
        return wf_d / wf_p - cq["discordant_pairs"] / cq["pairs"]

    ci = bootstrap(cells, stat, reps=reps, seed=seed)
    return {"wf_minus_cq_disagreement": ci.estimate, "ci": [ci.low, ci.high], "cells": len(cells)}


def mde_table(sigma_w: float, n_cells: int, ns=(1, 2, 3, 5, 10)) -> list[dict]:
    rows = []
    for n in ns:
        single = mde_two_sample(sigma_w, n)
        # mean over n_cells paired cells: SD of D = sigma_w * sqrt(2 / (n * C))
        overall = single / math.sqrt(n_cells)
        rows.append({"n_per_arm": n, "mde_one_cell": single, f"mde_mean_over_{n_cells}_cells": overall})
    return rows


def naive_false_alarm_groups(groups: dict[str, list[float]], drop: float = gate_mod.NAIVE_DROP,
                             *, reps: int = 5000, seed: int = 3) -> dict:
    """A/A for a hypothetical single-run rule: compare two different repeats of the
    same cell and alarm if the second is lower by more than `drop`.

    The ordered pairs within a cell share trials, so the interval is a cluster
    bootstrap over cells (cells resampled with replacement), not a binomial one.
    """
    def counts(xs: list[float]) -> tuple[int, int]:
        a = t = 0
        for i, j in itertools.permutations(range(len(xs)), 2):
            t += 1
            a += int(xs[j] - xs[i] < -drop)
        return a, t

    per = {c: counts(xs) for c, xs in groups.items() if len(xs) >= 2}
    alarms = sum(a for a, _ in per.values())
    total = sum(t for _, t in per.values())
    rng = random.Random(seed)
    keys = sorted(per)
    draws = []
    for _ in range(reps):
        pick = [per[rng.choice(keys)] for _ in keys]
        tt = sum(t for _, t in pick)
        draws.append(sum(a for a, _ in pick) / tt if tt else 0.0)
    draws.sort()
    # whole-grid view: two single runs of every cell, alarm if any cell drops
    rng = random.Random(7)
    grid_alarms = 0
    sims = 5000
    usable = [groups[c] for c in keys]
    for _ in range(sims):
        hit = False
        for xs in usable:
            a, b = rng.sample(xs, 2)
            if b - a < -drop:
                hit = True
                break
        grid_alarms += int(hit)
    return {
        "cell_pair_alarm_rate": alarms / total if total else float("nan"),
        "alarms": alarms,
        "ordered_pairs": total,
        "ci": [draws[int(0.025 * reps)], draws[int(0.975 * reps) - 1]],
        "ci_method": "cluster bootstrap over cells",
        "whole_grid_any_cell_alarm_rate": grid_alarms / sims,
        "grid_cells": len(usable),
    }


def naive_false_alarm(trials: list[dict], drop: float = gate_mod.NAIVE_DROP, key: str = "reward") -> dict:
    groups: dict[str, list[float]] = defaultdict(list)
    for t in trials:
        if t.get(key) is not None:
            groups[cell_label(t)].append(float(t[key]))
    return naive_false_alarm_groups(groups, drop)


def noise_summary(groups: dict[str, list[float]]) -> dict:
    """sigma_w, MDE table and the naive rule's A/A rate for one set of cell rewards."""
    sigma_w = pooled_within_sd(list(groups.values()))
    return {
        "trials": sum(len(v) for v in groups.values()),
        "cells": len(groups),
        "sigma_w": sigma_w,
        "mde": mde_table(sigma_w, len(groups)),
        "naive_false_alarm": naive_false_alarm_groups(groups),
    }


def _split(trials_by_cell: dict[str, list[dict]], rng: random.Random, n_side: int | None):
    base, cand = [], []
    for cell, ts in trials_by_cell.items():
        ts = ts[:]
        rng.shuffle(ts)
        if n_side is None:
            half = len(ts) // 2
            b, c = ts[:half], ts[half : 2 * half]
        else:
            if len(ts) < 2 * n_side:
                continue
            b, c = ts[:n_side], ts[n_side : 2 * n_side]
        base += [{**t, "cell": cell} for t in b]
        cand += [{**t, "cell": cell} for t in c]
    return base, cand


def gate_aa(trials: list[dict], *, splits: int = 1000, n_side: int | None = None, seed: int = 11,
            flags: bool = False) -> dict:
    """A/A: split each cell's trials at random into baseline and candidate.

    The interval is Monte Carlo error over the random splits of this one data
    set; it does not cover batch effects such as runs on different days.
    """
    by_cell: dict[str, list[dict]] = defaultdict(list)
    for t in trials:
        if t.get("reward") is not None:
            by_cell[cell_label(t)].append(t)
    rng = random.Random(seed)
    fires = naive = cell_flag = check_flag = 0
    for i in range(splits):
        base, cand = _split(by_cell, rng, n_side)
        res = gate_mod.gate(base, cand, draws=2000, seed=i, per_check=flags)
        fires += int(res["fires"])
        naive += int(res["naive_single_run_alarm"])
        cell_flag += int(any(r.get("flag") for r in res["per_cell"]))
        check_flag += int(any(r.get("flag") for r in res["per_check"]))
    f = wilson(fires, splits)
    nv = wilson(naive, splits)
    out = {
        "splits": splits,
        "n_per_side": n_side or "half",
        "gate_false_alarm": f.estimate,
        "gate_ci": [f.low, f.high],
        "naive_false_alarm": nv.estimate,
        "naive_ci": [nv.low, nv.high],
        "ci_note": "Monte Carlo error over random splits only",
        "any_cell_flag_rate": cell_flag / splits,
    }
    if flags:
        out["any_check_flag_rate"] = check_flag / splits
    return out


def inject(trial: dict, check: str, q: float, rng: random.Random) -> dict:
    checks = dict(trial.get("checks") or {})
    if check in checks and checks[check] and rng.random() < q:
        checks[check] = False
    out = {**trial, "checks": checks}
    out["reward"] = reward_from_checks(checks)
    return out


def gate_power(trials: list[dict], check: str, q: float, n_side: int, *, sims: int = 300, seed: int = 21) -> dict:
    by_cell: dict[str, list[dict]] = defaultdict(list)
    for t in trials:
        if t.get("reward") is not None:
            # use recomputed reward so injected and clean trials are scored the same way
            by_cell[cell_label(t)].append({**t, "reward": reward_from_checks(t.get("checks") or {})})
    rng = random.Random(seed)
    fires = naive = flagged = 0
    for i in range(sims):
        base, cand = _split(by_cell, rng, n_side)
        cand = [inject(t, check, q, rng) for t in cand]
        res = gate_mod.gate(base, cand, draws=2000, seed=i, per_check=True)
        fires += int(res["fires"])
        naive += int(res["naive_single_run_alarm"])
        flagged += int(any(r["check"] == check and r["flag"] for r in res["per_check"]))
    return {"check": check, "q": q, "n_per_side": n_side, "power": fires / sims,
            "per_check_flag_power": flagged / sims, "naive_alarm_rate": naive / sims, "sims": sims}


def surface_effect(trials: list[dict], a: str = "none", b: str = "skills", *, reps: int = 5000, seed: int = 5) -> dict:
    """B4: mean over cases of (mean b - mean a), hierarchical bootstrap (trials within cells)."""
    by = defaultdict(list)
    for t in trials:
        if t.get("reward") is not None:
            by[(t["case"], t["surface"])].append(float(t["reward"]))
    cases = sorted({c for c, s in by if (c, a) in by and (c, b) in by})
    if not cases:
        return {}
    est = mean([mean(by[(c, b)]) - mean(by[(c, a)]) for c in cases])
    rng = random.Random(seed)
    draws = []
    for _ in range(reps):
        diffs = []
        for c in cases:
            xa = [rng.choice(by[(c, a)]) for _ in by[(c, a)]]
            xb = [rng.choice(by[(c, b)]) for _ in by[(c, b)]]
            diffs.append(mean(xb) - mean(xa))
        draws.append(mean(diffs))
    draws.sort()
    base = [{"cell": c, "reward": x} for c in cases for x in by[(c, a)]]
    cand = [{"cell": c, "reward": x} for c in cases for x in by[(c, b)]]
    _, p_low, _ = gate_mod.stratified_permutation(
        {c: by[(c, a)] for c in cases}, {c: by[(c, b)] for c in cases}, draws=20000, seed=seed
    )
    return {
        "comparison": f"{b} - {a}",
        "cases": cases,
        "mean_diff": est,
        "ci": [draws[int(0.025 * reps)], draws[int(0.975 * reps) - 1]],
        "per_case": {c: mean(by[(c, b)]) - mean(by[(c, a)]) for c in cases},
        "p_two_sided_perm": min(1.0, 2 * min(p_low, 1 - p_low + 1e-12)),
        "n_trials": len(base) + len(cand),
    }


def analyse(trials: list[dict], *, aa_splits: int = 1000, power_sims: int = 300, power_checks=("AR-04", "BR-03", "CQ-P-04")) -> dict:
    trials = prepare([t for t in trials if t.get("checks")])
    cells = per_cell(trials)
    groups = [c["rewards"] for c in cells]
    sigma_w = pooled_within_sd(groups)
    out = {
        "n_trials": len(trials),
        "n_trials_with_reward": sum(1 for t in trials if t.get("reward") is not None),
        "cells": cells,
        "cells_no_judge": per_cell(trials, "reward_no_judge"),
        "sigma_w": sigma_w,
        "sigma_w_no_judge": pooled_within_sd([c["rewards"] for c in per_cell(trials, "reward_no_judge")]),
        "flips": flip_rates(trials),
        "wf_vs_cq": group_disagreement_ci(trials),
        "mde": mde_table(sigma_w, len(cells)) if not math.isnan(sigma_w) else [],
        "naive_false_alarm": naive_false_alarm(trials),
        "surface_effects": [surface_effect(trials, "none", "skills"), surface_effect(trials, "none", "mcp"), surface_effect(trials, "mcp", "skills")],
    }
    if aa_splits:
        out["gate_aa_half"] = gate_aa(trials, splits=aa_splits)
        out["gate_aa_n1"] = gate_aa(trials, splits=aa_splits, n_side=1)
        out["gate_aa_flags_n2"] = gate_aa(trials, splits=max(aa_splits // 5, 1), n_side=2, seed=13, flags=True)
    if power_sims:
        rows = []
        for check in power_checks:
            for n in (1, 2):
                rows.append(gate_power(trials, check, 1.0, n, sims=power_sims))
        out["gate_power"] = rows
    return out


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sources", nargs="+", help="Harbor jobs dirs / job dirs / latest.json")
    p.add_argument("--out", type=Path)
    p.add_argument("--aa-splits", type=int, default=1000)
    p.add_argument("--power-sims", type=int, default=300)
    args = p.parse_args(argv)
    trials = []
    for s in args.sources:
        trials += gate_mod.load_trials(s)
    res = analyse(trials, aa_splits=args.aa_splits, power_sims=args.power_sims)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2) + "\n")
    print(f"trials={res['n_trials']} sigma_w={res['sigma_w']:.3f}")
    for c in res["cells"]:
        ci = c["t_ci"]
        print(f"  {c['cell']:<14} n={c['n']} mean={c['mean']:.3f} " + (f"[{ci[0]:.3f}, {ci[1]:.3f}]" if ci else ""))


if __name__ == "__main__":
    main()
