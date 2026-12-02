#!/usr/bin/env python3
"""Re-derive every committed result from the committed raw data and compare.

Runs offline (no API keys, no Docker). CI runs it on every push.

  results/killmatrix*.json  <- results/mutation*/<case>/records.jsonl
  results/noise.json        <- results/noise/trials.json
  results/judge.json        <- results/judge/{labels,verdicts-*,items-*,rules,replay}.jsonl
  results/reverify.json     <- results/reverify/records.jsonl
  results/rescore_0005.json, results/noise/cli_guard.json, results/reverify/br_evidence.json:
                               summaries re-derived from their committed per-trial rows
                               (the rows themselves need the uncommitted trial files)
  results/grid_reanalysis.json <- upstream report/latest.json (needs --upstream)

A result whose inputs are not committed is reported as skipped, not passed.
Exit 1 if any recomputed number differs from the committed one.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import sys
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from evaltrust import gate, grid, judge_eval, killmatrix, noise  # noqa: E402

RES = REPO / "results"


def same(a, b, path="$") -> list[str]:
    """Structural comparison with a float tolerance; returns mismatch paths."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{path}.{k}: present on one side only")
            else:
                out += same(a[k], b[k], f"{path}.{k}")
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += same(x, y, f"{path}[{i}]")
        return out
    if isinstance(a, float) or isinstance(b, float):
        try:
            fa, fb = float(a), float(b)
        except (TypeError, ValueError):
            return [f"{path}: {a!r} != {b!r}"]
        if math.isnan(fa) and math.isnan(fb):
            return []
        return [] if math.isclose(fa, fb, rel_tol=1e-9, abs_tol=1e-12) else [f"{path}: {a!r} != {b!r}"]
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


def roundtrip(obj):
    return json.loads(json.dumps(obj))


def check(name: str, committed: Path, compute) -> str:
    if not committed.is_file():
        return f"SKIP {name}: {committed.relative_to(REPO)} not committed"
    try:
        fresh = compute()
    except FileNotFoundError as exc:
        return f"SKIP {name}: input missing ({exc})"
    if fresh is None:
        return f"SKIP {name}: inputs not available"
    diffs = same(json.loads(committed.read_text()), roundtrip(fresh))
    if diffs:
        return f"FAIL {name}: {len(diffs)} differences, first: " + "; ".join(diffs[:5])
    return f"ok   {name}"


def killmatrix_result(name: str = "mutation"):
    root = RES / name
    if not root.is_dir():
        return None
    return killmatrix.analyse(killmatrix.load_records(root))


def noise_result():
    path = RES / "noise" / "trials.json"
    if not path.is_file():
        return None
    return noise.analyse(gate.load_trials(str(path)))


def judge_result():
    d = RES / "judge"
    if not (d / "labels.jsonl").is_file():
        return None
    out = d / ".recomputed.json"
    args = [
        "score",
        "--labels", str(d / "labels.jsonl"),
        "--verdicts", *map(str, sorted(d.glob("verdicts-*.jsonl"))),
        "--items", *map(str, sorted(d.glob("items-*.jsonl"))),
        "--out", str(out),
    ]
    if (d / "rules.jsonl").is_file():
        args += ["--rules", str(d / "rules.jsonl")]
    if (d / "replay.jsonl").is_file():
        args += ["--replay", str(d / "replay.jsonl")]
    with redirect_stdout(io.StringIO()):
        judge_eval.main(args)
    try:
        return json.loads(out.read_text())
    finally:
        out.unlink()


def reverify_result():
    rec = RES / "reverify" / "records.jsonl"
    if not rec.is_file():
        return None
    out = RES / ".reverify.json"
    sys.path.insert(0, str(REPO / "scripts"))
    import reverify_summary  # noqa: E402

    with redirect_stdout(io.StringIO()):
        reverify_summary.main([str(rec), "--out", str(out)])
    try:
        return json.loads(out.read_text())
    finally:
        out.unlink()


def _scripts():
    if str(REPO / "scripts") not in sys.path:
        sys.path.insert(0, str(REPO / "scripts"))


def rescore_result():
    path = RES / "rescore_0005.json"
    if not path.is_file():
        return None
    _scripts()
    import rescore_patched  # noqa: E402

    return rescore_patched.summarise(json.loads(path.read_text())["trials"])


def evidence_result(rel: str, fn: str):
    path = RES / rel
    if not path.is_file():
        return None
    _scripts()
    import collect_evidence  # noqa: E402

    rows = json.loads(path.read_text())["trials"]
    return {"trials": rows, "summary": getattr(collect_evidence, fn)(rows)}


def grid_result(upstream: Path | None):
    if upstream is None:
        return None
    latest = upstream / "report" / "latest.json"
    out = REPO / "results" / ".grid.json"
    with redirect_stdout(io.StringIO()):
        grid.main([str(latest), "--out", str(out)])
    try:
        return json.loads(out.read_text())
    finally:
        out.unlink()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, help="patched upstream checkout (for the grid re-analysis)")
    args = p.parse_args()
    lines = [
        check("kill matrix", RES / "killmatrix.json", killmatrix_result),
        check("kill matrix with 0008", RES / "killmatrix-with-0008.json", lambda: killmatrix_result("mutation-with-0008")),
        check("kill matrix with 0009", RES / "killmatrix-with-0009.json", lambda: killmatrix_result("mutation-with-0009")),
        check("kill matrix, unrepaired pass", RES / "killmatrix-published.json", lambda: killmatrix_result("mutation-published")),
        check("noise", RES / "noise.json", noise_result),
        check("judge", RES / "judge.json", judge_result),
        check("re-verification (exploratory)", RES / "reverify.json", reverify_result),
        check("0005 rescoring (exploratory)", RES / "rescore_0005.json", rescore_result),
        check("CLI gate evidence", RES / "noise" / "cli_guard.json", lambda: evidence_result("noise/cli_guard.json", "cli_summary")),
        check("browser-check evidence", RES / "reverify" / "br_evidence.json", lambda: evidence_result("reverify/br_evidence.json", "br_summary")),
        check("grid re-analysis", RES / "grid_reanalysis.json", lambda: grid_result(args.upstream)),
    ]
    print("\n".join(lines))
    sys.exit(1 if any(line.startswith("FAIL") for line in lines) else 0)


if __name__ == "__main__":
    main()
