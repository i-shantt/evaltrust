#!/usr/bin/env python3
"""Per-trial evidence behind README counts that need the raw trial files.

Reads the part-B Harbor jobs (agent trajectories, verifier notes) and the
re-verification outputs, which are not committed, and writes two small files
that are:

  results/noise/cli_guard.json        every `assistant-ui create|init|add` call an agent
                                      made, the first line of its output, and whether
                                      the CLI's coding-agent gate answered
  results/reverify/br_evidence.json   for BR-01..04 in each trial: pass/fail in the
                                      original run, re-run and patched verifier, and
                                      what a failing check was waiting for

scripts/check_results.py re-derives every summary count from the per-trial rows.

Usage: collect_evidence.py JOBS_DIR REVERIFY_DIR
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from evaltrust.gate import _trial_from_dir  # noqa: E402
GATE_TEXT = "running as a coding agent"
CLI_RE = re.compile(r"assistant-ui(?:@\S+)?\s+((?:create|init|add)\b[^|;<>&]*)")
TEXTBOX_RE = re.compile(r'textbox "([^"]*)"')
SEND_RE = re.compile(r'button "([^"]*[Ss]end[^"]*)"')


def first_line(text: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("Exit code"):
            return line[:160]
    return ""


def cli_calls(trajectory: Path) -> list[dict]:
    data = json.loads(trajectory.read_text())
    out = []
    for step in data.get("steps") or []:
        results = {r.get("source_call_id"): str(r.get("content") or "")
                   for r in ((step.get("observation") or {}).get("results") or [])}
        for call in step.get("tool_calls") or []:
            args = call.get("arguments") or {}
            cmd = args.get("command") if isinstance(args, dict) else None
            m = CLI_RE.search(cmd or "")
            if not m:
                continue
            output = results.get(call.get("tool_call_id"), "")
            args_s = re.sub(r"\s*\d?>&?\d?\s*$", "", m.group(1)).strip()
            out.append({
                "args": args_s,
                "help": "--help" in args_s,
                "gate": GATE_TEXT in output,
                "unknown_option": bool(re.search(r"unknown option", output)),
                "output_first_line": first_line(output),
            })
    return out


def waiting_for(notes: str) -> str:
    if "skipped because" in notes:
        return "skipped (app did not start)"
    m = re.search(r"waiting for (.*)", notes)
    target = m.group(1) if m else ""
    if 'name="Message input"' in target or "COMPOSER" in target or 'get_by_role("textbox"' in target:
        return "composer"
    if 'get_by_role("button"' in target:
        return "send button"
    if target:
        return "reply or error"
    return "other"


def br_row(checks_path: Path) -> dict:
    checks = {c["name"]: c for c in json.loads(checks_path.read_text()).get("checks") or []}
    row = {}
    for k in ("BR-01", "BR-02", "BR-03", "BR-04"):
        c = checks.get(k)
        if c is None:
            continue
        notes = str(c.get("notes") or "")
        snap = notes.split("Aria snapshot:", 1)[1] if "Aria snapshot:" in notes else ""
        row[k] = {
            "passed": bool(c.get("passed")),
            **({} if c.get("passed") else {
                "waiting_for": waiting_for(notes),
                "snapshot_textboxes": TEXTBOX_RE.findall(snap),
                "snapshot_send_buttons": SEND_RE.findall(snap),
            }),
        }
    return row


def main(argv: list[str]) -> None:
    jobs, reverify = Path(argv[0]), Path(argv[1])
    items = [json.loads(x) for x in (HERE / "results/judge/items-test.jsonl").read_text().splitlines() if x.strip()]
    wf_e01 = {i["trial"] for i in items if i["check"] == "WF-E-01"}

    cli_rows, br_rows = [], []
    for traj in sorted(jobs.glob("*/*/agent/trajectory.json")):
        trial_dir = traj.parent.parent
        trial = f"{trial_dir.parent.name}/{trial_dir.name}"
        case = trial_dir.name.split("__")[0]
        surface = (_trial_from_dir(trial_dir) or {}).get("surface")
        calls = cli_calls(traj)
        real = [c for c in calls if not c["help"] and c["args"].startswith("create")]
        cli_rows.append({
            "trial": trial, "case": case, "surface": surface,
            "calls": calls,
            "gate_hit": any(c["gate"] for c in calls),
            "first_attempt_unknown_option": bool(real) and real[0]["unknown_option"],
            "wf_e01_item": trial in wf_e01,
        })
        row = {"trial": trial, "case": case, "original": br_row(trial_dir / "verifier/checks.json")}
        for arm in ("published", "patched"):
            p = reverify / trial / arm / "verifier/checks.json"
            if p.is_file():
                row[arm] = br_row(p)
        br_rows.append(row)

    cli = {"trials": cli_rows, "summary": cli_summary(cli_rows)}
    br = {"trials": br_rows, "summary": br_summary(br_rows)}
    (HERE / "results/noise/cli_guard.json").write_text(json.dumps(cli, indent=2) + "\n")
    (HERE / "results/reverify/br_evidence.json").write_text(json.dumps(br, indent=2) + "\n")
    print(json.dumps({"cli": cli["summary"], "br": br["summary"]}, indent=2))


def cli_summary(rows: list[dict]) -> dict:
    e01 = [r for r in rows if r["wf_e01_item"]]
    return {
        "trials": len(rows),
        "gate_hit": sum(r["gate_hit"] for r in rows),
        "gate_hit_by_command": dict(Counter(
            c["args"].split()[0] for r in rows for c in r["calls"] if c["gate"])),
        "gate_hit_by_case": dict(Counter(r["case"] for r in rows if r["gate_hit"])),
        "gate_hit_by_surface": dict(Counter(r["surface"] for r in rows if r["gate_hit"])),
        "wf_e01_items": len(e01),
        "wf_e01_items_gate_hit": sum(r["gate_hit"] for r in e01),
        "wf_e01_items_first_attempt_unknown_option": sum(r["first_attempt_unknown_option"] for r in e01),
    }


def br_summary(rows: list[dict]) -> dict:
    out: dict = {}
    orig_br01_fail = [r for r in rows if not r["original"]["BR-01"]["passed"]]
    out["original_br01_fail"] = len(orig_br01_fail)
    out["original_br01_fail_textbox_in_snapshot"] = sum(
        1 for r in orig_br01_fail if r["original"]["BR-01"]["snapshot_textboxes"])
    out["original_br01_pass"] = len(rows) - len(orig_br01_fail)
    out["original_br03_waiting_for"] = dict(Counter(
        r["original"]["BR-03"].get("waiting_for", "passed") for r in rows))
    out["original_br03_send_button_names"] = dict(Counter(
        n for r in rows if r["original"]["BR-03"].get("waiting_for") == "send button"
        for n in r["original"]["BR-03"]["snapshot_send_buttons"]))
    flips = Counter()
    for r in rows:
        if "published" not in r or "patched" not in r:
            continue
        for k in ("BR-01", "BR-02", "BR-03", "BR-04"):
            a, b = r["published"].get(k), r["patched"].get(k)
            if a and b and not a["passed"] and b["passed"]:
                flips[f"{k} fail->pass, rerun waiting for {a.get('waiting_for')}"] += 1
    out["patched_flips_by_cause"] = dict(sorted(flips.items()))
    return out


if __name__ == "__main__":
    main(sys.argv[1:])
