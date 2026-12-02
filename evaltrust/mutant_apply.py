#!/usr/bin/env python3
"""Apply one mutant's edits to an app directory. Stdlib only.

This file is copied into the task container and run there with the system
python3, so it must not import anything outside the standard library.

Usage: mutant_apply.py MUTANT.json APP_ROOT
Exit 0 on success, 3 if any anchor is missing (mutant not applicable).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


class NotApplicable(Exception):
    pass


def _target(root: Path, rel: str) -> Path:
    path = (root / rel).resolve()
    if root.resolve() not in path.parents and path != root.resolve():
        raise NotApplicable(f"path escapes app root: {rel}")
    return path


def _glob_one(root: Path, pattern: str) -> Path:
    hits = sorted(p for p in root.glob(pattern) if "node_modules" not in p.parts)
    if not hits:
        raise NotApplicable(f"no file matches {pattern}")
    return hits[0]


def _resolve(root: Path, rel: str) -> Path:
    """A literal path if it exists (Next.js route folders contain brackets),
    otherwise a glob when the path has glob characters."""
    literal = _target(root, rel)
    if literal.exists() or not any(c in rel for c in "*?["):
        return literal
    return _glob_one(root, rel)


def apply_edit(root: Path, edit: dict) -> str:
    op = edit.get("op", "replace")
    if op in {"replace", "regex", "append"}:
        path = _resolve(root, edit["file"])
        if not path.is_file():
            raise NotApplicable(f"missing file {edit['file']}")
        text = path.read_text()
        if op == "replace":
            find = edit["find"]
            n = text.count(find)
            if n == 0:
                raise NotApplicable(f"anchor not found in {path.relative_to(root)}: {find[:60]!r}")
            new = text.replace(find, edit.get("with", ""), -1 if edit.get("all", True) else 1)
        elif op == "regex":
            new, n = re.subn(edit["pattern"], edit.get("with", ""), text, flags=re.MULTILINE | re.DOTALL)
            if n == 0:
                raise NotApplicable(f"pattern not found in {path.relative_to(root)}: {edit['pattern'][:60]!r}")
        else:
            new = text + edit["text"]
        path.write_text(new)
        return f"{op} {path.relative_to(root)}"
    if op == "write":
        path = _target(root, edit["file"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(edit["text"])
        return f"write {edit['file']}"
    if op == "delete":
        path = _resolve(root, edit["file"])
        if not path.exists():
            raise NotApplicable(f"missing file {edit['file']}")
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        return f"delete {edit['file']}"
    if op == "json_del":
        path = _target(root, edit["file"])
        data = json.loads(path.read_text())
        node = data
        keys = edit["path"]
        for key in keys[:-1]:
            if key not in node:
                raise NotApplicable(f"json path missing: {keys}")
            node = node[key]
        if keys[-1] not in node:
            raise NotApplicable(f"json path missing: {keys}")
        del node[keys[-1]]
        path.write_text(json.dumps(data, indent=2) + "\n")
        return f"json_del {edit['file']} {'.'.join(keys)}"
    if op == "shell":
        proc = subprocess.run(["bash", "-lc", edit["cmd"]], cwd=root, capture_output=True, text=True)
        if proc.returncode != 0:
            raise NotApplicable(f"shell failed ({proc.returncode}): {proc.stderr[-300:]}")
        return f"shell {edit['cmd'][:60]}"
    raise NotApplicable(f"unknown op {op}")


def apply_mutant(spec: dict, root: Path) -> list[str]:
    root = Path(root).resolve()
    done = [apply_edit(root, edit) for edit in spec.get("edit", [])]
    if spec.get("reinstall"):
        shutil.rmtree(root / "node_modules", ignore_errors=True)
        done.append("rm -rf node_modules (verifier reinstalls)")
    return done


def main() -> None:
    spec = json.loads(Path(sys.argv[1]).read_text())
    root = Path(sys.argv[2])
    try:
        for line in apply_mutant(spec, root):
            print(line)
    except NotApplicable as exc:
        print(f"NOT_APPLICABLE: {exc}", file=sys.stderr)
        raise SystemExit(3)


if __name__ == "__main__":
    main()
