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
  The gate itself works from one trial per cell per side.

Secondary flags (which cell, which check), each family Holm-adjusted:
  * Per-cell: one-sided moderated t-test of the cell's drop. The cell's
    variance is shrunk toward the SD pooled over every cell and both sides,
    weighted as PRIOR_DF degrees of freedom (as in limma):
        s2 = (PRIOR_DF * s_pooled**2 + SS_cell) / (PRIOR_DF + df_cell),
    with PRIOR_DF + df_cell degrees of freedom. The pooled SD needs df >= 4,
    i.e. at least 2 trials per side in 2 cells. A cell with n = 1 on a side
    can still be tested once the SD is estimated from other cells.
    Flag iff p_holm < alpha and the drop is at least delta. Shrinking (rather
    than using the pooled SD alone) keeps a cell that is noisier than average
    from being flagged too easily: on the part-B data, 2-vs-2 A/A splits flag
    some cell 7% of the time with the pooled SD alone and 3% with PRIOR_DF=4.
  * Per-check: stratified exact permutation of the check's pass/fail outcomes
    (the gate's test, applied to 0/1), Holm-adjusted over only the checks that
    could reach significance at all (Tarone 1990): a check whose smallest
    attainable p-value is too large is left out of the family. At one trial per
    cell, a check that breaks in k cells has smallest p = 2**-k, so a check
    that breaks in 5 or more cells can be flagged when it is the only one that
    changed (in 7 or more with up to four such checks).
  Exact permutation p-values have a floor (1/20 at 3 vs 3 in one cell), so a
  per-cell permutation test with Holm cannot fire below about 5 trials per
  side; that is why the per-cell flag uses a t-test instead.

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
MIN_DF_PER_CELL_FLAG = 4
PRIOR_DF = 4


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


def _t_cdf(t: float, df: float) -> float:
    """Student-t CDF via the regularized incomplete beta (standard library only)."""
    x = df / (df + t * t)
    ib = _betainc(df / 2, 0.5, x)
    return 1 - 0.5 * ib if t >= 0 else 0.5 * ib


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1 - front * _betacf(b, a, 1 - x) / b


def _betacf(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-12:
            break
    return h


def pooled_sd(groups: list[list[float]]) -> tuple[float, int]:
    """Pooled within-group SD and its degrees of freedom."""
    num, df = 0.0, 0
    for g in groups:
        if len(g) >= 2:
            m = _mean(g)
            num += sum((x - m) ** 2 for x in g)
            df += len(g) - 1
    return (math.sqrt(num / df) if df else float("nan")), df


def per_cell_tests(
    base: dict[str, list[float]], cand: dict[str, list[float]], cells: list[str]
) -> tuple[list[dict], float, int]:
    """One-sided moderated t-test of each cell's drop (see module docstring)."""
    sd, df = pooled_sd([base[c] for c in cells] + [cand[c] for c in cells])

    def ss(xs: list[float]) -> float:
        m = _mean(xs)
        return sum((x - m) ** 2 for x in xs)

    rows = []
    for c in cells:
        diff = _mean(cand[c]) - _mean(base[c])
        row = {"cell": c, "n_base": len(base[c]), "n_cand": len(cand[c]),
               "base_mean": _mean(base[c]), "cand_mean": _mean(cand[c]), "diff": diff}
        if df >= MIN_DF_PER_CELL_FLAG:
            df_cell = len(base[c]) + len(cand[c]) - 2
            var = (PRIOR_DF * sd * sd + ss(base[c]) + ss(cand[c])) / (PRIOR_DF + df_cell)
            se = math.sqrt(var * (1 / len(base[c]) + 1 / len(cand[c])))
            row["p"] = _t_cdf(diff / se, PRIOR_DF + df_cell) if se > 0 else (0.0 if diff < 0 else 1.0)
        rows.append(row)
    return rows, sd, df


def min_attainable_p(base: dict[str, list[float]], cand: dict[str, list[float]], cells: list[str]) -> float:
    """Smallest one-sided p the stratified permutation test can return here.

    It depends only on the pooled values in each cell, which the permutation
    null holds fixed, so screening on it keeps the family-wise error rate.
    """
    out = 1.0
    eps = 1e-12
    for c in cells:
        pool, nb = base[c] + cand[c], len(base[c])
        total = math.comb(len(pool), nb)
        if total > 50_000:
            out *= 1 / total
            continue
        vals = []
        for idx in itertools.combinations(range(len(pool)), nb):
            chosen = set(idx)
            vals.append(_mean([pool[i] for i in range(len(pool)) if i not in chosen]) - _mean([pool[i] for i in chosen]))
        lo = min(vals)
        out *= sum(1 for v in vals if v <= lo + eps) / total
    return out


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
    cell_rows, sd, df = per_cell_tests(base, cand, cells)
    tested = [r for r in cell_rows if "p" in r]
    for r, padj in zip(tested, holm([r["p"] for r in tested])):
        r["p_holm"] = padj
        r["flag"] = padj < alpha and r["diff"] <= -delta
    out["per_cell"] = cell_rows
    out["per_cell_pooled_sd"] = sd
    out["per_cell_df"] = df
    if per_check:
        check_ids = sorted(
            {cid for t in baseline + candidate for cid in (t.get("checks") or {})}
        )
        rows = []
        for cid in check_ids:
            b = _check_by_cell(baseline, cid)
            k = _check_by_cell(candidate, cid)
            common = sorted(set(b) & set(k))
            if not common:
                continue
            bb, kk = {c: b[c] for c in common}, {c: k[c] for c in common}
            check_draws = min(draws, 5000)
            total = math.prod(math.comb(len(bb[c]) + len(kk[c]), len(bb[c])) for c in common)
            floor = 1 / (check_draws + 1) if total > 50_000 else 0.0
            rows.append({
                "check": cid,
                "cells": len(common),
                "pass_rate_diff": _mean([_mean(kk[c]) - _mean(bb[c]) for c in common]),
                "min_p": max(min_attainable_p(bb, kk, common), floor),
                "_data": (bb, kk, check_draws),
            })
        m = len(rows)
        kk_ = 1
        while kk_ <= m and sum(1 for r in rows if r["min_p"] <= alpha / kk_) > kk_:
            kk_ += 1
        for r in rows:
            bb, kk, check_draws = r.pop("_data")
            if r["min_p"] <= alpha / kk_:
                _, r["p"], _ = stratified_permutation(bb, kk, draws=check_draws, seed=seed)
            else:
                r["p"] = None
        family = [r for r in rows if r["p"] is not None]
        for r in rows:
            r["testable"] = r["p"] is not None
            r["flag"] = False
        for r, padj in zip(family, holm([r["p"] for r in family])):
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
        if res["per_cell"] and res["per_cell_df"] < MIN_DF_PER_CELL_FLAG:
            print(f"  (per-cell flags need df >= {MIN_DF_PER_CELL_FLAG} for the pooled SD; here df = {res['per_cell_df']})")
        for r in res["per_cell"]:
            extra = f" p_holm={r['p_holm']:.3f}{' FLAG' if r.get('flag') else ''}" if "p_holm" in r else ""
            print(f"  {r['cell']}: {r['base_mean']:.3f} (n={r['n_base']}) -> {r['cand_mean']:.3f} (n={r['n_cand']}) {r['diff']:+.3f}{extra}")
        for r in res["per_check"]:
            if r.get("flag"):
                print(f"  check {r['check']}: pass rate {r['pass_rate_diff']:+.2f} over {r['cells']} cells, p_holm={r['p_holm']:.3f}")
    return 2 if res["fires"] else 0


if __name__ == "__main__":
    sys.exit(main())
