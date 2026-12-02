#!/usr/bin/env python3
"""Exploratory: what patch 0005 changes on already-run trials, without re-running them.

Patch 0005 changes scoring in two ways that can be replayed offline from a
trial's verifier output and its preserved workspace (Harbor copies /workspace
into artifacts/):
  1. Checks skipped with "no AssistantCloud in source" or "Cloud-only provider;
     no @ai-sdk/* required" are N/A instead of failed (removed from scoring).
  2. pb-1 CQ-G-03 also accepts `@assistant-ui/ai-sdk` (with `ai`).
Patches 0006-0008 change browser/runtime checks and need a rebuild; they are
not replayed here.

Usage: rescore_patched.py JOBS_DIR [--out results/rescore_0005.json]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaltrust.gate import load_trials  # noqa: E402
from evaltrust.noise import reward_from_checks  # noqa: E402

NEW_NA = ("no AssistantCloud in source", "Cloud-only provider; no @ai-sdk/* required")


def _deps(pkg: Path) -> set[str]:
    try:
        data = json.loads(pkg.read_text())
    except (OSError, ValueError):
        return set()
    out: set[str] = set()
    for key in ("dependencies", "devDependencies"):
        out |= set((data.get(key) or {}).keys())
    return out


def rescore(trial: dict) -> dict:
    tdir = Path(trial["trial"])
    raw = json.loads((tdir / "verifier" / "checks.json").read_text())["checks"]
    checks = dict(trial["checks"])
    changes = []
    for item in raw:
        name, notes = str(item.get("name")), str(item.get("notes") or "")
        if name in checks and not item.get("passed") and notes.startswith(NEW_NA):
            del checks[name]
            changes.append(f"{name}: N/A ({notes})")
    if trial["case"] == "pb-1" and checks.get("CQ-G-03") is False:
        root = (tdir / "verifier" / "app-root.txt").read_text().strip() if (tdir / "verifier" / "app-root.txt").is_file() else "/workspace"
        deps = _deps(tdir / "artifacts" / root.lstrip("/") / "package.json")
        if "@assistant-ui/ai-sdk" in deps and "ai" in deps:
            checks["CQ-G-03"] = True
            changes.append("CQ-G-03: pass (@assistant-ui/ai-sdk + ai)")
    return {
        "case": trial["case"],
        "surface": trial["surface"],
        "trial": f"{tdir.parent.name}/{tdir.name}",
        "reward": trial["reward"],
        "reward_recomputed": reward_from_checks(trial["checks"]),
        "reward_0005": reward_from_checks(checks),
        "changes": changes,
    }


def paired_case_diff(rows: list[dict], key: str, a: str, b: str, case: str, reps: int = 10_000, seed: int = 0) -> dict:
    xa = [r[key] for r in rows if r["case"] == case and r["surface"] == a]
    xb = [r[key] for r in rows if r["case"] == case and r["surface"] == b]
    if not xa or not xb:
        return None
    est = sum(xb) / len(xb) - sum(xa) / len(xa)
    rng = random.Random(seed)
    draws = sorted(
        sum(rng.choice(xb) for _ in xb) / len(xb) - sum(rng.choice(xa) for _ in xa) / len(xa) for _ in range(reps)
    )
    return {"case": case, "comparison": f"{b} - {a}", "reward": key, "diff": est, "ci": [draws[int(0.025 * reps)], draws[int(0.975 * reps) - 1]], "n": [len(xa), len(xb)]}


def summarise(rows: list[dict]) -> dict:
    """Everything in the output except the per-trial rows is derived here,
    so check_results.py can recompute it from the committed rows."""
    cells = defaultdict(list)
    for r in rows:
        cells[(r["case"], r["surface"])].append(r)
    summary = []
    for (case, surface), rs in sorted(cells.items()):
        n = len(rs)
        summary.append({
            "case": case, "surface": surface, "n": n,
            "mean_reward": sum(r["reward"] for r in rs) / n,
            "mean_reward_0005": sum(r["reward_0005"] for r in rs) / n,
            "trials_changed": sum(1 for r in rs if r["changes"]),
        })
    diffs = []
    for case in sorted({r["case"] for r in rows}):
        for a, b in (("none", "mcp"), ("none", "skills"), ("mcp", "skills")):
            for key in ("reward", "reward_0005"):
                d = paired_case_diff(rows, key, a, b, case)
                if d:
                    diffs.append(d)
    return {
        "note": "exploratory; replays patch 0005's scoring changes on existing trials",
        "max_abs_recompute_error": max(abs(r["reward"] - r["reward_recomputed"]) for r in rows),
        "cells": summary,
        "surface_diffs": diffs,
        "trials": rows,
    }


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("jobs")
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    out = summarise([rescore(t) for t in load_trials(args.jobs)])
    summary, diffs = out["cells"], out["surface_diffs"]
    if args.out:
        args.out.write_text(json.dumps(out, indent=2) + "\n")
    for s in summary:
        print(f"{s['case']}/{s['surface']}: {s['mean_reward']:.3f} -> {s['mean_reward_0005']:.3f} ({s['trials_changed']}/{s['n']} trials changed)")
    for d in diffs:
        print(f"{d['case']} {d['comparison']} [{d['reward']}]: {d['diff']:+.3f} [{d['ci'][0]:+.3f}, {d['ci'][1]:+.3f}]")
    print(f"max |reward - recomputed| = {out['max_abs_recompute_error']:.4f}")


if __name__ == "__main__":
    main()
