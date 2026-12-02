#!/usr/bin/env python3
"""Regression gate: flag a drop only when it is larger than run-to-run noise.

Self-contained (standard library only) so the same file can be dropped into an
upstream checkout as scripts/regress.py (patch 0004).

Inputs are two sets of trials, a baseline and a candidate. A trial is a dict
with a `cell` key (what must match between the two runs, e.g.
"g1/claude-code/anthropic/claude-haiku-5-5/skills/low"), a `reward`, and
optionally `checks` ({check_id: passed}). Either side may hold several trials
per cell.

Rule (pre-registered in HYPOTHESES.md, part D):
  D = mean over common cells of (mean candidate reward - mean baseline reward)
  p = one-sided stratified permutation p-value: within every cell the
      baseline/candidate labels are shuffled, keeping each side's count.
  The gate FIRES iff p < alpha (0.05) and D <= -delta (0.03).
Per-cell and per-check drops use the same permutation and Holm adjustment.
Per-cell flags are only computed when both sides have n >= 3 in that cell.

Sources accepted on the command line:
  * a report/latest.json written by the patched ingest (uses its `trials`)
  * a Harbor jobs directory (or one job directory)
  * a JSON list of trial dicts
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import random
import sys
from pathlib import Path

ALPHA = 0.05
DELTA = 0.03
NAIVE_DROP = 0.05
DRAWS = 20_000
MIN_N_PER_CELL_FLAG = 3


# ---------------------------------------------------------------- loading ---

def _surface(env: dict) -> str:
    raw = str(env.get("PB1_SURFACE") or "").lower()
    if raw in {"skills", "skill"}:
        return "skills"
    if raw in {"none", "off"}:
        return "none"
    if raw in {"mcp", "on"}:
        return "mcp"
    return "none" if str(env.get("PB1_MCP") or "on").lower() in {"off", "0", "false", "no", "disabled"} else "mcp"


def _trial_from_dir(trial_dir: Path) -> dict | None:
    result = trial_dir / "result.json"
    if not result.is_file():
        return None
    data = json.loads(result.read_text())
    cfg = data.get("config") or {}
    agent = cfg.get("agent") or {}
    env = (cfg.get("environment") or {}).get("env") or {}
    task_path = str(((data.get("task_id") or {}).get("path")) or (cfg.get("task") or {}).get("path") or "")
    case = Path(task_path.rstrip("/")).name
    checks: dict[str, bool] = {}
    checks_path = trial_dir / "verifier" / "checks.json"
    if checks_path.is_file():
        for item in json.loads(checks_path.read_text()).get("checks") or []:
            if str(item.get("status") or "").lower() == "skipped":
                continue
            checks[str(item.get("name"))] = bool(item.get("passed"))
    reward = None
    reward_path = trial_dir / "verifier" / "reward.txt"
    if reward_path.is_file():
        try:
            reward = float(reward_path.read_text().strip())
        except ValueError:
            reward = None
    harness = str(agent.get("name") or "")
    model = str(agent.get("model_name") or "")
    mode = str(env.get("PB1_MODE") or "low")
    surface = _surface(env)
    return {
        "cell": f"{case}/{harness}/{model}/{surface}/{mode}",
        "case": case,
        "surface": surface,
        "reward": reward,
        "checks": checks,
        "trial": str(trial_dir),
    }


def load_trials(source: str | Path) -> list[dict]:
    path = Path(source)
    if path.is_file():
        data = json.loads(path.read_text())
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and "trials" in data:
            out = []
            for t in data["trials"]:
                cell = "/".join(str(t.get(k) or "") for k in ("caseId", "harness", "model", "surface", "mode"))
                out.append({**t, "cell": cell, "case": t.get("caseId")})
            return out
        raise SystemExit(f"{path}: expected a trial list or a latest.json with `trials`")
    trials = []
    for result in sorted(path.rglob("result.json")):
        t = _trial_from_dir(result.parent)
        if t is not None and t["case"] and (result.parent / "verifier").is_dir():
            trials.append(t)
    return trials


# ------------------------------------------------------------- statistics ---

def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def _by_cell(trials: list[dict], key: str = "reward") -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for t in trials:
        v = t.get(key)
        if v is None:
            continue
        out.setdefault(t["cell"], []).append(float(v))
    return out


def stratified_permutation(
    base: dict[str, list[float]],
    cand: dict[str, list[float]],
    *,
    draws: int = DRAWS,
    seed: int = 0,
) -> tuple[float, float, list[str]]:
    """Return (D, one-sided p for D being this low, common cells)."""
    cells = sorted(set(base) & set(cand))
    if not cells:
        return float("nan"), 1.0, []
    pools = [(base[c] + cand[c], len(base[c])) for c in cells]
    d_obs = _mean([_mean(cand[c]) - _mean(base[c]) for c in cells])
    # Exact enumeration when the permutation space is small.
    sizes = [math.comb(len(p), nb) for p, nb in pools]
    total = math.prod(sizes)
    eps = 1e-12
    if total <= 50_000:
        hits = 0
        per_cell = []
        for pool, nb in pools:
            options = []
            for idx in itertools.combinations(range(len(pool)), nb):
                chosen = set(idx)
                b = [pool[i] for i in chosen]
                c = [pool[i] for i in range(len(pool)) if i not in chosen]
                options.append(_mean(c) - _mean(b))
            per_cell.append(options)
        for combo in itertools.product(*per_cell):
            if _mean(list(combo)) <= d_obs + eps:
                hits += 1
        return d_obs, hits / total, cells
    rng = random.Random(seed)
    hits = 0
    for _ in range(draws):
        diffs = []
        for pool, nb in pools:
            shuffled = pool[:]
            rng.shuffle(shuffled)
            diffs.append(_mean(shuffled[nb:]) - _mean(shuffled[:nb]))
        if _mean(diffs) <= d_obs + eps:
            hits += 1
    return d_obs, (hits + 1) / (draws + 1), cells


def holm(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [1.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * pvals[i]))
        adj[i] = running
    return adj


def naive_alarm(base: dict[str, list[float]], cand: dict[str, list[float]], drop: float = NAIVE_DROP) -> bool:
    """What a single-run dashboard does: alarm if any cell fell by more than `drop`."""
    return any(_mean(cand[c]) - _mean(base[c]) < -drop for c in set(base) & set(cand))


def gate(
    baseline: list[dict],
    candidate: list[dict],
    *,
    alpha: float = ALPHA,
    delta: float = DELTA,
    draws: int = DRAWS,
    seed: int = 0,
    per_check: bool = True,
) -> dict:
    base = _by_cell(baseline)
    cand = _by_cell(candidate)
    d, p, cells = stratified_permutation(base, cand, draws=draws, seed=seed)
    fires = bool(cells) and p < alpha and d <= -delta
    out: dict = {
        "cells": len(cells),
        "n_baseline": sum(len(base[c]) for c in cells),
        "n_candidate": sum(len(cand[c]) for c in cells),
        "mean_diff": d,
        "p_one_sided": p,
        "alpha": alpha,
        "delta": delta,
        "fires": fires,
        "naive_single_run_alarm": naive_alarm(base, cand) if cells else False,
        "per_cell": [],
        "per_check": [],
    }
    cell_rows = []
    for c in cells:
        row = {
            "cell": c,
            "n_base": len(base[c]),
            "n_cand": len(cand[c]),
            "base_mean": _mean(base[c]),
            "cand_mean": _mean(cand[c]),
            "diff": _mean(cand[c]) - _mean(base[c]),
        }
        if len(base[c]) >= MIN_N_PER_CELL_FLAG and len(cand[c]) >= MIN_N_PER_CELL_FLAG:
            _, pc, _ = stratified_permutation({c: base[c]}, {c: cand[c]}, draws=draws, seed=seed)
            row["p"] = pc
        cell_rows.append(row)
    flagged = [r for r in cell_rows if "p" in r]
    for r, padj in zip(flagged, holm([r["p"] for r in flagged])):
        r["p_holm"] = padj
        r["flag"] = padj < alpha and r["diff"] <= -delta
    out["per_cell"] = cell_rows
    if per_check:
        check_ids = sorted(
            {cid for t in baseline + candidate for cid in (t.get("checks") or {})}
        )
        rows = []
        for cid in check_ids:
            b = _check_by_cell(baseline, cid)
            k = _check_by_cell(candidate, cid)
            common = set(b) & set(k)
            if not common:
                continue
            dc, pc, _ = stratified_permutation(
                {c: b[c] for c in common}, {c: k[c] for c in common}, draws=min(draws, 5000), seed=seed
            )
            rows.append({"check": cid, "cells": len(common), "pass_rate_diff": dc, "p": pc})
        for r, padj in zip(rows, holm([r["p"] for r in rows])):
            r["p_holm"] = padj
            r["flag"] = padj < alpha and r["pass_rate_diff"] < 0
        out["per_check"] = rows
    return out


def _check_by_cell(trials: list[dict], cid: str) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for t in trials:
        checks = t.get("checks") or {}
        if cid in checks:
            out.setdefault(t["cell"], []).append(1.0 if checks[cid] else 0.0)
    return out


# -------------------------------------------------------------------- CLI ---

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--baseline", required=True)
    p.add_argument("--candidate", required=True)
    p.add_argument("--alpha", type=float, default=ALPHA)
    p.add_argument("--delta", type=float, default=DELTA)
    p.add_argument("--draws", type=int, default=DRAWS)
    p.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = p.parse_args(argv)
    res = gate(
        load_trials(args.baseline),
        load_trials(args.candidate),
        alpha=args.alpha,
        delta=args.delta,
        draws=args.draws,
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"cells={res['cells']} n_base={res['n_baseline']} n_cand={res['n_candidate']} "
            f"mean diff={res['mean_diff']:+.3f} one-sided p={res['p_one_sided']:.4f} -> "
            f"{'REGRESSION' if res['fires'] else 'no regression beyond noise'}"
        )
        if res["naive_single_run_alarm"] and not res["fires"]:
            print("  (a naive any-cell-dropped-by->0.05 rule would have alarmed here)")
        for r in res["per_cell"]:
            extra = f" p_holm={r['p_holm']:.3f}{' FLAG' if r.get('flag') else ''}" if "p_holm" in r else ""
            print(f"  {r['cell']}: {r['base_mean']:.3f} (n={r['n_base']}) -> {r['cand_mean']:.3f} (n={r['n_cand']}) {r['diff']:+.3f}{extra}")
        for r in res["per_check"]:
            if r.get("flag"):
                print(f"  check {r['check']}: pass rate {r['pass_rate_diff']:+.2f} over {r['cells']} cells, p_holm={r['p_holm']:.3f}")
    return 2 if res["fires"] else 0


if __name__ == "__main__":
    sys.exit(main())
