"""Exploratory: why did the browser checks fail? (not pre-registered)

For each trial, look at the first failing BR check's notes (Playwright's
assertion message and the page's aria snapshot) and put it in one bucket:

- ``composer_other_label``: the page has a textbox, but not one the verifier's
  locator accepts (accessible name "Message input" or placeholder
  "Send a message..."). The app may well work; the check cannot find it.
- ``no_composer``: the snapshot has no textbox at all (blank page, loading
  state, error boundary, or a layout without the chat).
- ``app_not_running``: the app never came up (build/start gate failed), so the
  browser checks were skipped and scored as failures.
- ``passed``: no BR check failed.
- ``other``: anything else.

Input: Harbor job dirs (reads verifier/checks.json).
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import gate

LOCATOR_RE = re.compile(r'name="Message input"|placeholder\("Send a message\.\.\."\)')
TEXTBOX_RE = re.compile(r"^\s*-\s*textbox\b", re.M)
NOT_RUNNING_RE = re.compile(r"did not become ready|build failed|skipped because|npm run build failed|app is not running", re.I)


def classify_note(notes: str) -> str:
    """Bucket the notes of a trial's first failing BR check."""
    if NOT_RUNNING_RE.search(notes) and "Aria snapshot" not in notes:
        return "app_not_running"
    if "Aria snapshot" in notes and LOCATOR_RE.search(notes):
        snapshot = notes.split("Aria snapshot:", 1)[1]
        return "composer_other_label" if TEXTBOX_RE.search(snapshot) else "no_composer"
    return "other"


def classify(checks: list[dict]) -> tuple[str, str | None]:
    br = sorted((c for c in checks if str(c.get("name", "")).startswith("BR-")), key=lambda c: c["name"])
    failed = [c for c in br if not c.get("passed")]
    if not br:
        return "other", None
    if not failed:
        return "passed", None
    first = failed[0]
    return classify_note(str(first.get("notes") or "")), first["name"]


def analyse(jobs: list[str]) -> dict:
    per_cell: dict[str, Counter] = defaultdict(Counter)
    rows = []
    for src in jobs:
        for result in sorted(Path(src).rglob("result.json")):
            trial = result.parent
            cp = trial / "verifier" / "checks.json"
            if not cp.is_file():
                continue
            t = gate._trial_from_dir(trial)
            if t is None:
                continue
            checks = json.loads(cp.read_text()).get("checks") or []
            bucket, first = classify(checks)
            br_weight_lost = sum(2 for c in checks if str(c.get("name", "")).startswith("BR-") and not c.get("passed"))
            cell = f"{t['case']}/{t['surface']}"
            per_cell[cell][bucket] += 1
            rows.append({"cell": cell, "trial": trial.name, "bucket": bucket, "first_failed_br": first, "br_weight_lost": br_weight_lost})
    overall = Counter(r["bucket"] for r in rows)
    return {"trials": rows, "per_cell": {k: dict(v) for k, v in sorted(per_cell.items())}, "overall": dict(overall)}


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("jobs", nargs="+")
    p.add_argument("--out", type=Path)
    args = p.parse_args(argv)
    res = analyse(args.jobs)
    if args.out:
        args.out.write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps({"overall": res["overall"], "per_cell": res["per_cell"]}, indent=2))


if __name__ == "__main__":
    main()
