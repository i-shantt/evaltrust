#!/usr/bin/env python3
"""Build a blind labelling workspace for judge items (HYPOTHESES.md part C).

Copies, per item, the evidence file and the trial's compact transcript, plus
the four rubric prompts and the case instruction, into OUT/. No judge output is
copied, so a labeller working only inside OUT/ cannot see verdicts. Items are
split into BATCHES files (batch-<k>.txt, one item id per line), keeping all
items of one trial in the same batch.

Usage: prepare_labelling.py --upstream U --jobs JOBS --judge-dir WORK/judge --split test --out OUT [--batches 3]
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--upstream", type=Path, required=True)
    p.add_argument("--jobs", type=Path, required=True)
    p.add_argument("--judge-dir", type=Path, required=True)
    p.add_argument("--split", default="test")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--batches", type=int, default=3)
    args = p.parse_args()

    items = [json.loads(x) for x in (args.judge_dir / f"items-{args.split}.jsonl").read_text().splitlines() if x.strip()]
    out = args.out
    if out.exists():
        shutil.rmtree(out)
    (out / "items").mkdir(parents=True)
    (out / "rubrics").mkdir()
    (out / "instructions").mkdir()
    for it in items:
        folder = it["case"]
        judge = args.upstream / "tasks" / folder / "tests" / "judge" / "prompts"
        for name in ("SYSTEM.md", "OUTPUT.md", f"{it['check']}.md"):
            dst = out / "rubrics" / name
            if not dst.exists():
                shutil.copy(judge / name, dst)
        inst = out / "instructions" / f"{folder}.md"
        if not inst.exists():
            shutil.copy(args.upstream / "tasks" / folder / "instruction.md", inst)
        d = out / "items" / it["item"]
        d.mkdir()
        shutil.copy(args.judge_dir / "evidence" / f"{it['item']}.md", d / "evidence.md")
        shutil.copy(args.jobs / it["trial"] / "verifier" / "compact-transcript.txt", d / "compact-transcript.txt")
        (d / "meta.json").write_text(json.dumps({"item": it["item"], "check": it["check"], "case": folder}, indent=2))
    # Batch by trial, so one labeller reads each transcript once for all of
    # that trial's checks. Trials are dealt round-robin in sorted order.
    by_trial: dict[str, list[str]] = {}
    for it in items:
        by_trial.setdefault(it["trial"], []).append(it["item"])
    trials = sorted(by_trial)
    for k in range(args.batches):
        ids = sorted(i for t in trials[k :: args.batches] for i in by_trial[t])
        (out / f"batch-{k + 1}.txt").write_text("".join(i + "\n" for i in ids))
    leaked = [str(f) for f in out.rglob("*") if "judge-output" in f.name or "verdict" in f.name]
    if leaked:
        raise SystemExit(f"verdict files leaked into the workspace: {leaked}")
    print(f"{len(items)} items in {args.batches} batches -> {out}")


if __name__ == "__main__":
    main()
