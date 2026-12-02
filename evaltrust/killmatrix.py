"""Analyse mutation-testing records into a kill matrix (pre-registered in HYPOTHESES.md, part A).

Input: records.jsonl files written by evaltrust.mutate (one per case).
Output: per-case gold stability, per-mutant kill status, per-check sensitivity
with Wilson CIs, collateral failures, and surviving mutants.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from .stats import wilson


def load_records(root: Path) -> dict[str, dict[str, dict]]:
    """case -> variant -> record (last record for a variant wins)."""
    out: dict[str, dict[str, dict]] = defaultdict(dict)
    for path in sorted(Path(root).glob("*/records.jsonl")):
        for line in path.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                out[rec["case"]][rec["variant"]] = rec
    return out


def analyse(records: dict[str, dict[str, dict]]) -> dict:
    cases_out = []
    mutants_out = []
    sens: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # check -> [killed, expected]
    for case, variants in sorted(records.items(), key=lambda kv: _case_key(kv[0])):
        if "_case_error" in variants and not any(k.startswith("gold-") for k in variants):
            cases_out.append({"case": case, "gold_runs": 0, "error": variants["_case_error"].get("error", "")})
            continue
        golds = [v for k, v in sorted(variants.items()) if k.startswith("gold-")]
        gold_checks = [g.get("checks") or {} for g in golds]
        all_ids = sorted({cid for g in gold_checks for cid in g})
        unstable = sorted(
            cid for cid in all_ids if len({g.get(cid) for g in gold_checks}) > 1
        )
        failing_on_gold = sorted(
            cid for cid in all_ids if any(g.get(cid) == "fail" for g in gold_checks)
        )
        usable = sorted(
            cid for cid in all_ids if all(g.get(cid) == "pass" for g in gold_checks)
        )
        cases_out.append(
            {
                "case": case,
                "gold_runs": len(golds),
                "gold_repaired": any(g.get("gold_repaired") for g in golds),
                "gold_rewards": [g.get("reward") for g in golds],
                "checks_failing_on_gold": failing_on_gold,
                "checks_unstable_across_gold": unstable,
                "usable_checks": usable,
            }
        )
        for vid, rec in sorted(variants.items()):
            if vid.startswith("gold-") or vid.startswith("_"):
                continue
            row = {
                "case": case,
                "mutant": vid,
                "behaviour": rec.get("behaviour", ""),
                "expect_fail": rec.get("expect_fail", []),
                "applicable": rec.get("applicable", True),
            }
            if not row["applicable"]:
                row["not_applicable_reason"] = rec.get("not_applicable_reason", "")
                mutants_out.append(row)
                continue
            checks = rec.get("checks") or {}
            failed_usable = sorted(cid for cid in usable if checks.get(cid) == "fail")
            expected_usable = [cid for cid in row["expect_fail"] if cid in usable]
            row.update(
                {
                    "reward": rec.get("reward"),
                    "gold_reward_mean": _mean([g.get("reward") for g in golds]),
                    "killed": bool(failed_usable),
                    "killed_by": failed_usable,
                    "expected_and_failed": sorted(set(expected_usable) & set(failed_usable)),
                    "expected_but_passed": sorted(set(expected_usable) - set(failed_usable)),
                    "expected_not_usable": sorted(set(row["expect_fail"]) - set(usable)),
                    "collateral": sorted(set(failed_usable) - set(row["expect_fail"])),
                    "verifier_completed": bool(checks),
                    # Scoreable: at least one check we expected (before running) to
                    # catch this mutant passes on every gold control. Decided from
                    # expectations only, so a lucky collateral failure cannot add
                    # a mutant to the denominator.
                    "scoreable": bool(expected_usable),
                }
            )
            for cid in expected_usable:
                sens[cid][1] += 1
                if cid in failed_usable:
                    sens[cid][0] += 1
            mutants_out.append(row)
    applicable = [
        m for m in mutants_out if m["applicable"] and m.get("verifier_completed") and m.get("scoreable")
    ]
    unscoreable = [
        f"{m['case']}/{m['mutant']}"
        for m in mutants_out
        if m["applicable"] and m.get("verifier_completed") and not m.get("scoreable")
    ]
    killed = [m for m in applicable if m["killed"]]
    kill_ci = wilson(len(killed), len(applicable))
    sens_rows = []
    for cid, (k, n) in sorted(sens.items()):
        ci = wilson(k, n)
        sens_rows.append({"check": cid, "killed": k, "expected": n, "sensitivity": ci.estimate, "ci_low": ci.low, "ci_high": ci.high})
    return {
        "cases": cases_out,
        "mutants": mutants_out,
        "summary": {
            "mutants_total": len(mutants_out),
            "not_applicable": sum(1 for m in mutants_out if not m["applicable"]),
            "unscoreable": unscoreable,
            "applicable_completed": len(applicable),
            "killed": len(killed),
            "kill_rate": kill_ci.as_dict(),
            "survivors": [f"{m['case']}/{m['mutant']}" for m in applicable if not m["killed"]],
            "fully_as_expected": sum(1 for m in applicable if m["killed"] and not m["expected_but_passed"]),
        },
        "check_sensitivity": sens_rows,
    }


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def _case_key(cid: str) -> int:
    digits = "".join(ch for ch in cid if ch.isdigit())
    return int(digits) if digits else 0


def gold_markdown(result: dict) -> str:
    lines = ["| case | gold repaired | gold reward (3 runs) | checks failing on gold | unstable across gold runs |", "|---|---|---|---|---|"]
    for c in result["cases"]:
        if c.get("error"):
            lines.append(f"| {c['case']} | - | - | gold did not build: {c['error'][:80]} | - |")
            continue
        rewards = ", ".join("-" if r is None else f"{r:.3f}" for r in c["gold_rewards"])
        lines.append(
            f"| {c['case']} | {'yes' if c.get('gold_repaired') else 'no'} | {rewards} | "
            f"{', '.join(c['checks_failing_on_gold']) or 'none'} | {', '.join(c['checks_unstable_across_gold']) or 'none'} |"
        )
    return "\n".join(lines) + "\n"


def matrix_markdown(result: dict) -> str:
    lines = ["| case | mutant | behaviour broken | expected to fail | failed (usable checks) | killed |", "|---|---|---|---|---|---|"]
    for m in result["mutants"]:
        if not m["applicable"]:
            lines.append(f"| {m['case']} | {m['mutant']} | {m['behaviour']} | {', '.join(m['expect_fail'])} | not applicable | - |")
            continue
        if m.get("verifier_completed") and not m.get("scoreable"):
            lines.append(
                f"| {m['case']} | {m['mutant']} | {m['behaviour']} | {', '.join(m['expect_fail'])} | "
                f"unscoreable: expected checks fail on gold too | - |"
            )
            continue
        if not m.get("verifier_completed"):
            lines.append(f"| {m['case']} | {m['mutant']} | {m['behaviour']} | {', '.join(m['expect_fail'])} | verifier did not finish | - |")
            continue
        lines.append(
            f"| {m['case']} | {m['mutant']} | {m['behaviour']} | {', '.join(m['expect_fail'])} | "
            f"{', '.join(m['killed_by']) or 'none'} | {'yes' if m['killed'] else '**no**'} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("records_root", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--markdown", type=Path)
    args = p.parse_args(argv)
    res = analyse(load_records(args.records_root))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2) + "\n")
    if args.markdown:
        args.markdown.write_text("## Gold controls\n\n" + gold_markdown(res) + "\n## Mutants\n\n" + matrix_markdown(res))
    s = res["summary"]
    k = s["kill_rate"]
    print(f"killed {s['killed']}/{s['applicable_completed']} = {k['estimate']:.2f} [{k['low']:.2f}, {k['high']:.2f}]; survivors: {s['survivors']}")


if __name__ == "__main__":
    main()
