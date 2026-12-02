#!/usr/bin/env python3
"""Regenerate the scripts/ingest.py half of patch 0003 in an upstream checkout.

Upstream keeps only the newest run per (case, harness, surface, mode), so a
rerun replaces the earlier sample. This patch keeps that `runs` list as is
(the HTML grid reads it) and adds two keys to report/latest.json:

* `trials`: every ingested agent trial, with its model id, deduplicated by
  trial directory, carried across --merge-existing runs.
* `cells`: one row per (case, harness, model, surface, mode) with n, mean
  reward, SD, a 95% t-interval clipped to [0, 1] (null when n < 2), mean cost,
  and per-check pass counts.

A trial whose model differs from the catalog model for its harness and mode
(e.g. run with --model) goes to `trials`/`cells` only, so it never replaces a
catalog cell in the grid.
"""
from __future__ import annotations

import sys
from pathlib import Path

HELPERS = '''

# --- repeated trials (patch 0003) -------------------------------------------
# Two-sided 95% Student-t quantiles for df = 1..30; df > 30 uses 1.96.
_T975 = (
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
    2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
    2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
)


def t975(df: int) -> float:
    if df < 1:
        return float("nan")
    return _T975[df - 1] if df <= len(_T975) else 1.96


def summarize_cell(trials: list[dict]) -> dict:
    rewards = [float(t["reward"]) for t in trials if t.get("reward") is not None]
    n = len(rewards)
    mean = sum(rewards) / n if n else None
    sd = None
    ci = None
    if n >= 2 and mean is not None:
        sd = (sum((x - mean) ** 2 for x in rewards) / (n - 1)) ** 0.5
        half = t975(n - 1) * sd / n**0.5
        ci = [max(0.0, mean - half), min(1.0, mean + half)]
    costs = [float(t["cost"]) for t in trials if t.get("cost") is not None]
    check_pass: dict[str, list[int]] = {}
    for t in trials:
        for cid, ok in (t.get("checks") or {}).items():
            row = check_pass.setdefault(cid, [0, 0])
            row[1] += 1
            if ok:
                row[0] += 1
    return {
        "n": n,
        "rewards": rewards,
        "mean": mean,
        "sd": sd,
        "ci95": ci,
        "costMean": (sum(costs) / len(costs)) if costs else None,
        "checkPass": {cid: {"passed": p, "n": m} for cid, (p, m) in sorted(check_pass.items())},
    }


def trial_checks(trial_dir: Path) -> dict[str, bool]:
    """Applicable check outcomes (skipped checks omitted) for one trial."""
    path = trial_dir / "verifier" / "checks.json"
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, bool] = {}
    for item in payload.get("checks") or []:
        if str(item.get("status") or "").lower() == "skipped":
            continue
        out[str(item.get("name") or "")] = bool(item.get("passed"))
    return out


def model_from_result(result_path: Path) -> str:
    try:
        data = json.loads(result_path.read_text())
    except (OSError, json.JSONDecodeError):
        return ""
    agent = (data.get("config") or {}).get("agent") or {}
    return str(agent.get("model_name") or "")


def catalog_model(catalog: dict, harness: str, mode: str) -> str:
    for agent in catalog.get("agents") or []:
        if agent.get("id") == harness:
            spec = (agent.get("modes") or {}).get(mode) or {}
            return str(spec.get("model") or agent.get("model") or "")
    return ""


def build_cells(trials: list[dict]) -> list[dict]:
    groups: dict[tuple[str, str, str, str, str], list[dict]] = {}
    for t in trials:
        key = (t["caseId"], t["harness"], t.get("model") or "", t["surface"], t["mode"])
        groups.setdefault(key, []).append(t)
    cells_out = []
    for (case_id, harness, model, surface, mode), rows in sorted(groups.items()):
        cells_out.append(
            {
                "caseId": case_id,
                "harness": harness,
                "model": model,
                "surface": surface,
                "mode": mode,
                **summarize_cell(rows),
            }
        )
    return cells_out
'''


def sub(s: str, old: str, new: str, count: int = 1) -> str:
    assert s.count(old) == count, (old, s.count(old))
    return s.replace(old, new)


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    p = root / "scripts" / "ingest.py"
    s = p.read_text()
    s = sub(s, "\n\ndef build_report(", HELPERS + "\n\ndef build_report(")
    s = sub(
        s,
        "    agent_cells: dict[tuple[str, str, str], dict] = {}\n    oracles: dict[str, dict] = {}\n",
        "    agent_cells: dict[tuple[str, str, str], dict] = {}\n    oracles: dict[str, dict] = {}\n"
        "    all_trials: dict[str, dict] = {}\n",
    )
    s = sub(
        s,
        "        for case in existing.get(\"cases\") or []:\n",
        "        for trial in existing.get(\"trials\") or []:\n"
        "            if trial.get(\"trial\"):\n"
        "                all_trials[str(trial[\"trial\"])] = trial\n"
        "        for case in existing.get(\"cases\") or []:\n",
    )
    s = sub(
        s,
        "            prev = agent_cells.get(key)\n            if prev is None or newer(run, prev):\n                agent_cells[key] = run\n",
        "            model = model_from_result(result)\n"
        "            all_trials[str(rec[\"trial\"])] = {\n"
        "                \"caseId\": rec[\"caseId\"],\n"
        "                \"harness\": rec[\"agent\"],\n"
        "                \"model\": model,\n"
        "                \"surface\": rec[\"surface\"],\n"
        "                \"mode\": rec[\"mode\"],\n"
        "                \"reward\": rec[\"reward\"],\n"
        "                \"cost\": rec[\"cost\"],\n"
        "                \"agentSec\": rec[\"agentSec\"],\n"
        "                \"checks\": trial_checks(result.parent),\n"
        "                \"trial\": rec[\"trial\"],\n"
        "                \"job\": rec[\"job\"],\n"
        "                \"finished_at\": rec[\"finished_at\"],\n"
        "            }\n"
        "            expected = catalog_model(catalog, rec[\"agent\"], rec[\"mode\"])\n"
        "            if model and expected and model != expected:\n"
        "                continue  # off-catalog model: trials/cells only\n"
        "            prev = agent_cells.get(key)\n            if prev is None or newer(run, prev):\n                agent_cells[key] = run\n",
    )
    s = sub(
        s,
        '        "runs": list(agent_cells.values()),\n',
        '        "runs": list(agent_cells.values()),\n'
        '        "trials": sorted(all_trials.values(), key=lambda t: (t["caseId"], t["harness"], t["surface"], t.get("finished_at") or "")),\n'
        '        "cells": build_cells(list(all_trials.values())),\n',
    )
    s = sub(
        s,
        '    n_runs = len(payload["runs"])\n',
        '    n_runs = len(payload["runs"])\n'
        '    n_trials = len(payload["trials"])\n'
        '    multi = sum(1 for c in payload["cells"] if c["n"] >= 2)\n'
        '    print(f"{n_trials} trials kept; {multi} cells with n >= 2 have a 95% CI")\n',
    )
    p.write_text(s)
    print("edited scripts/ingest.py")


if __name__ == "__main__":
    main()
