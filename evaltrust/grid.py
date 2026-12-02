"""Re-analyse a committed coding-agent-evals grid (report/latest.json).

The grid holds one run per (case, harness, surface, mode). Cases are the unit
of replication here: for each harness we pair the surfaces by case and report
the mean paired difference with a bootstrap CI over cases, the win/tie/loss
count and an exact sign test. This says how consistently one surface beats
another *across cases*; it cannot say whether a single cell's score would
repeat, because each cell was run once.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from .stats import paired_bootstrap, sign_test_p

PAIRS = (("none", "skills"), ("mcp", "skills"), ("none", "mcp"))
TIE_EPS = 1e-9


def load_runs(path: Path, mode: str = "low") -> list[dict]:
    data = json.loads(Path(path).read_text())
    return [r for r in data.get("runs") or [] if r.get("mode", "low") == mode]


def cells(runs: list[dict]) -> dict[str, dict[str, dict[str, float]]]:
    """harness -> surface -> case -> reward."""
    out: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for r in runs:
        if r.get("reward") is None:
            continue
        out[r["harness"]][r["surface"]][r["caseId"]] = float(r["reward"])
    return out


def paired_surface_diffs(runs: list[dict], *, reps: int = 10_000, seed: int = 0) -> list[dict]:
    rows = []
    for harness, by_surface in sorted(cells(runs).items()):
        for a, b in PAIRS:
            common = sorted(set(by_surface.get(a, {})) & set(by_surface.get(b, {})), key=_case_key)
            if len(common) < 3:
                continue
            xa = [by_surface[a][c] for c in common]
            xb = [by_surface[b][c] for c in common]
            ci = paired_bootstrap(xa, xb, reps=reps, seed=seed)
            wins = sum(1 for x, y in zip(xa, xb) if y - x > TIE_EPS)
            losses = sum(1 for x, y in zip(xa, xb) if x - y > TIE_EPS)
            rows.append(
                {
                    "harness": harness,
                    "comparison": f"{b} - {a}",
                    "n_cases": len(common),
                    "mean_diff": ci.estimate,
                    "ci_low": ci.low,
                    "ci_high": ci.high,
                    "better": wins,
                    "worse": losses,
                    "tied": len(common) - wins - losses,
                    "sign_test_p": sign_test_p(wins, losses),
                }
            )
    return rows


def failed_check_decomposition(runs: list[dict], *, reps: int = 10_000, seed: int = 0) -> list[dict]:
    """Paired surface differences in the number of failed checks, split into
    product checks (CQ/AR/BR) and workflow checks (WF-*). A negative value
    means the second surface failed fewer checks. Cascade-skipped checks
    count as failed, as in the upstream reward."""
    per: dict[tuple[str, str], dict[str, tuple[int, int]]] = defaultdict(dict)
    for r in runs:
        failed = set(r.get("failed") or [])
        prod = sum(1 for c in failed if c[:2] in ("CQ", "AR", "BR"))
        wf = sum(1 for c in failed if c.startswith("WF"))
        per[(r["harness"], r["surface"])][r["caseId"]] = (prod, wf)
    rows = []
    for harness in sorted({h for h, _ in per}):
        for a, b in PAIRS:
            common = sorted(set(per.get((harness, a), {})) & set(per.get((harness, b), {})), key=_case_key)
            if len(common) < 3:
                continue
            for idx, kind in ((0, "product (CQ/AR/BR)"), (1, "workflow (WF)")):
                xa = [per[(harness, a)][c][idx] for c in common]
                xb = [per[(harness, b)][c][idx] for c in common]
                ci = paired_bootstrap(xa, xb, reps=reps, seed=seed)
                fewer = sum(1 for x, y in zip(xa, xb) if y < x)
                more = sum(1 for x, y in zip(xa, xb) if y > x)
                rows.append(
                    {
                        "harness": harness,
                        "comparison": f"{b} - {a}",
                        "checks": kind,
                        "n_cases": len(common),
                        "mean_diff_failed": ci.estimate,
                        "ci_low": ci.low,
                        "ci_high": ci.high,
                        "fewer_failures": fewer,
                        "more_failures": more,
                        "sign_test_p": sign_test_p(fewer, more),
                    }
                )
    return rows


def family_decomposition(runs: list[dict], *, reps: int = 10_000, seed: int = 0) -> list[dict]:
    """Exploratory. Paired surface differences in failed-check counts per check
    family (CQ, AR, BR, WF)."""
    per: dict[tuple[str, str], dict[str, dict[str, int]]] = defaultdict(dict)
    for r in runs:
        failed = set(r.get("failed") or [])
        per[(r["harness"], r["surface"])][r["caseId"]] = {
            fam: sum(1 for c in failed if c.startswith(fam + "-")) for fam in ("CQ", "AR", "BR", "WF")
        }
    rows = []
    for harness in sorted({h for h, _ in per}):
        for a, b in PAIRS:
            common = sorted(set(per.get((harness, a), {})) & set(per.get((harness, b), {})), key=_case_key)
            if len(common) < 3:
                continue
            for fam in ("CQ", "AR", "BR", "WF"):
                xa = [per[(harness, a)][c][fam] for c in common]
                xb = [per[(harness, b)][c][fam] for c in common]
                ci = paired_bootstrap(xa, xb, reps=reps, seed=seed)
                rows.append({"harness": harness, "comparison": f"{b} - {a}", "family": fam, "n_cases": len(common),
                             "mean_diff_failed": ci.estimate, "ci_low": ci.low, "ci_high": ci.high})
    return rows


def composer_locator_buckets(runs: list[dict]) -> dict:
    """Exploratory. For each run, bucket the first failing browser check by its
    Playwright notes (see evaltrust.failures): did the verifier fail to find a
    composer that the page snapshot shows under a different label?"""
    from .failures import classify_note

    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    examples = []
    for r in runs:
        det = {f["id"]: (f.get("notes") or "") for f in r.get("failedDetail") or []}
        brs = sorted(k for k in det if k.startswith("BR-"))
        bucket = classify_note(det[brs[0]]) if brs else "no_browser_check_failed"
        counts[f"{r['harness']}/{r['surface']}"][bucket] += 1
        if bucket == "composer_other_label":
            snap = det[brs[0]].split("Aria snapshot:", 1)[1]
            names = re.findall(r'textbox "([^"]*)"', snap)
            examples.append({"case": r["caseId"], "harness": r["harness"], "surface": r["surface"], "textboxes": names})
    total = sum(sum(v.values()) for v in counts.values())
    other = sum(v.get("composer_other_label", 0) for v in counts.values())
    return {
        "runs": total,
        "composer_other_label": other,
        "by_harness_surface": {k: dict(v) for k, v in sorted(counts.items())},
        "examples": examples,
    }


def _case_key(cid: str) -> int:
    digits = "".join(ch for ch in cid if ch.isdigit())
    return int(digits) if digits else 0


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("latest_json", type=Path)
    p.add_argument("--mode", default="low")
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    runs = load_runs(args.latest_json, args.mode)
    result = {
        "source": "report/latest.json (upstream, pinned commit)",
        "n_runs": len(runs),
        "paired_surface_diffs": paired_surface_diffs(runs),
        "failed_check_decomposition": failed_check_decomposition(runs),
        "family_decomposition": family_decomposition(runs),
        "exploratory_composer_locator": composer_locator_buckets(runs),
    }
    text = json.dumps(result, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")
    for row in result["paired_surface_diffs"]:
        print(
            f"{row['harness']:<12} {row['comparison']:<14} n={row['n_cases']:<3}"
            f" {row['mean_diff']:+.3f} [{row['ci_low']:+.3f}, {row['ci_high']:+.3f}]"
            f"  better {row['better']} / worse {row['worse']} / tied {row['tied']}"
            f"  sign p={row['sign_test_p']:.4f}"
        )
    for row in result["failed_check_decomposition"]:
        print(
            f"{row['harness']:<12} {row['comparison']:<14} {row['checks']:<19} failed checks"
            f" {row['mean_diff_failed']:+.2f} [{row['ci_low']:+.2f}, {row['ci_high']:+.2f}]"
            f"  fewer {row['fewer_failures']} / more {row['more_failures']}  sign p={row['sign_test_p']:.4f}"
        )


if __name__ == "__main__":
    main()
