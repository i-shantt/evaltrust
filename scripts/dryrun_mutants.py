#!/usr/bin/env python3
"""Check every mutant's anchors against dumped gold apps (no Docker, no verifier).

Usage: scripts/dryrun_mutants.py MUTANTS_DIR DUMP_DIR [case ...]
DUMP_DIR/<case>/gold-app is a copy of the gold app from `evaltrust.mutate --dump`.
"""
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaltrust.mutant_apply import NotApplicable, apply_mutant  # noqa: E402

mutants, dump = Path(sys.argv[1]), Path(sys.argv[2])
cases = sys.argv[3:] or sorted(p.name for p in dump.iterdir())
bad = 0
for case in cases:
    app = dump / case / "gold-app"
    if not app.is_dir():
        print(f"{case}: no dump")
        continue
    for spec_path in sorted((mutants / case).glob("*.toml")):
        spec = tomllib.loads(spec_path.read_text())
        with tempfile.TemporaryDirectory(dir=dump.parent) as tmp:
            dst = Path(tmp) / "app"
            shutil.copytree(app, dst, ignore=shutil.ignore_patterns("node_modules", ".next"))
            try:
                apply_mutant(spec, dst)
                print(f"{case}/{spec_path.stem}: ok")
            except NotApplicable as exc:
                bad += 1
                print(f"{case}/{spec_path.stem}: NOT APPLICABLE: {exc}")
sys.exit(1 if bad else 0)
