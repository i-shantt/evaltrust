#!/usr/bin/env python3
"""Copy mutation-run outputs into results/ (records, mutant diffs, repair diffs).

Usage: collect_mutation.py SRC_DIR DEST_DIR [case ...]
SRC_DIR/<case>/ is an `evaltrust.mutate --out` directory. Copies records.jsonl,
repair.diff, solve-repair.diff and each variant's mutant.diff. Diffs are
stored without context lines (only the changed lines), and diffs over 400
lines as a per-file summary, so that little upstream code is reproduced here.
Verifier logs and app source are not copied.
"""

import re
import shutil
import sys
from pathlib import Path

def changes_only(text: str) -> str:
    lines = text.splitlines()
    if len(lines) > 400:
        out, cur, plus, minus = [], None, 0, 0
        for line in lines + ["+++ END"]:
            if line.startswith("+++ "):
                if cur:
                    out.append(f"{cur}: +{plus} -{minus}")
                cur, plus, minus = line[4:].split("\t")[0], 0, 0
            elif line.startswith("+") and not line.startswith("+++"):
                plus += 1
            elif line.startswith("-") and not line.startswith("---"):
                minus += 1
        return "summary (diff too long to store):\n" + "\n".join(o for o in out if not o.startswith("END")) + "\n"
    keep, deleting = [], False
    for ln in lines:
        if ln.startswith("@@"):
            deleting = bool(re.match(r"@@ -1(,\d+)? \+0,0 @@", ln))
            keep.append(ln + ("  (whole file deleted)" if deleting else ""))
        elif deleting and ln.startswith("-") and not ln.startswith("---"):
            continue
        elif not ln.startswith(" ") and not ln.startswith("diff "):
            keep.append(ln)
    return "\n".join(keep) + "\n"


src, dest = Path(sys.argv[1]), Path(sys.argv[2])
cases = sys.argv[3:] or sorted(p.name for p in src.iterdir() if p.is_dir())
for case in cases:
    s = src / case
    if not (s / "records.jsonl").is_file():
        print(f"{case}: no records, skipped")
        continue
    d = dest / case
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    # Strip local absolute paths (error messages point at local logs).
    recs = re.sub(r"/Users/[^\"]*/work/", "work/", (s / "records.jsonl").read_text())
    (d / "records.jsonl").write_text(recs)
    for name in ("repair.diff", "solve-repair.diff"):
        if (s / name).is_file():
            (d / name).write_text(changes_only((s / name).read_text()))
    n = 0
    for diff in sorted(s.glob("*/mutant.diff")):
        # The `secret` mutant writes a random, key-shaped string at apply time;
        # redact it so nothing key-shaped is committed.
        text = re.sub(r"sk-proj-[0-9a-f]{20,}", "sk-proj-<48 random hex chars, generated at apply time>", diff.read_text())
        (d / f"{diff.parent.name}.diff").write_text(changes_only(text))
        n += 1
    print(f"{case}: records + {n} mutant diffs")
