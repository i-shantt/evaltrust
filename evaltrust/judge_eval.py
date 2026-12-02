"""Validate the Anthropic judge backend (HYPOTHESES.md, part C).

Subcommands
  extract  Build one evidence file per judge item (one WF-E/WF-T check on one
           trial) from the trial's trajectory, using the upstream transcript
           parser imported from an upstream checkout at run time. Judge
           verdicts are written to a separate file so labelling can be blind.
  rules    Deterministic reference labels for WF-E-01 / WF-E-02 from exit
           codes and error text of create/build commands.
  sample   Seeded, check-stratified sample of items to label (reads no verdicts).
  replay   Re-ask the Anthropic judge k more times per item (paid).
  score    Join reference labels with verdicts: accuracy, Cohen's kappa with
           bootstrap CIs, confusion matrix, repeat-call stability.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from .cost import price_request, usage_from_api
from .stats import kappa_ci, wilson

JUDGE_CHECKS = ("WF-E-01", "WF-E-02", "WF-T-01", "WF-T-02")
START_RE = re.compile(r"\b(npm|pnpm|yarn|bun)\s+(run\s+)?(dev|start|preview|serve)\b|\bnext\s+(dev|start)\b|\bvite(\s+preview)?\b(?!\.)|\bnohup\b", re.I)
PROBE_RE = re.compile(r"localhost|127\.0\.0\.1|0\.0\.0\.0|\bcurl\b|\bwget\b|playwright|chromium", re.I)
BUILD_ERR_RE = re.compile(
    r"Failed to compile|error TS\d+|Type error:|Build error|Build failed|npm ERR!|npm error|Error: Command failed|"
    r"Module not found|ELIFECYCLE|exited with code [1-9]",
    re.I,
)
CREATE_ERR_RE = re.compile(r"\berror\b|unknown option|not found|ERR!|failed", re.I)


HEREDOC_RE = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?\n.*?\n\s*\1\b", re.S)


def shell_core(command: str | None) -> str:
    """The command with heredoc bodies removed (file contents are not commands)."""
    return HEREDOC_RE.sub("<<HEREDOC", command or "")


def _import_upstream(upstream: Path, folder: str):
    tests = upstream / "tasks" / folder / "tests"
    for mod in ("lib", "lib.transcript", "lib.workspace", "checks", "test_workflow"):
        sys.modules.pop(mod, None)
    sys.path.insert(0, str(tests))
    try:
        transcript = importlib.import_module("lib.transcript")
        workflow = importlib.import_module("test_workflow")
    finally:
        sys.path.remove(str(tests))
    return transcript, workflow


def _trial_meta(trial: Path) -> dict:
    data = json.loads((trial / "result.json").read_text())
    cfg = data.get("config") or {}
    env = (cfg.get("environment") or {}).get("env") or {}
    task_path = str(((data.get("task_id") or {}).get("path")) or (cfg.get("task") or {}).get("path") or "")
    return {
        "folder": Path(task_path.rstrip("/")).name,
        "surface": str(env.get("PB1_SURFACE") or ""),
    }


def item_id(trial: Path, check: str) -> str:
    h = hashlib.sha1(f"{trial.parent.name}/{trial.name}/{check}".encode()).hexdigest()[:10]
    return f"{check}-{h}"


def _fmt_call(rec, tail: int = 900) -> str:
    out = (rec.output or "").strip()
    if len(out) > tail:
        out = "[...]\n" + out[-tail:]
    status = f"exit_code={rec.exit_code} success={rec.success}"
    cmd = shell_core(rec.command) if rec.command else (rec.url or rec.path or json.dumps(rec.input)[:300])
    if len(cmd) > 500:
        cmd = cmd[:500] + " [...]"
    return f"### {rec.event_id} ({rec.original_name}) {status}\n$ {cmd}\n```\n{out}\n```\n"


def evidence(check: str, calls: list, workflow, final_message: str) -> str:
    parts: list[str] = []
    if check == "WF-E-01":
        rel = [c for c in calls if c.command and workflow.is_scaffold_create(c.command)]
        parts.append("Commands matching `assistant-ui create` / `create-assistant-ui`:\n")
    elif check == "WF-E-02":
        rel = [c for c in calls if c.command and workflow.is_build_command(c.command)]
        parts.append("Commands matching tsc / next build / package build:\n")
    elif check == "WF-T-01":
        rel = [c for c in calls if c.command and (START_RE.search(shell_core(c.command)) or PROBE_RE.search(shell_core(c.command)))]
        parts.append("Commands that look like starting the app, or probing it:\n")
    else:
        first_start = next((i for i, c in enumerate(calls) if c.command and START_RE.search(shell_core(c.command))), None)
        rel = []
        for i, c in enumerate(calls):
            blob = f"{shell_core(c.command)} {c.url or ''}" if c.command else f"{c.url or ''} {json.dumps(c.input)[:400]}"
            if START_RE.search(shell_core(c.command)) or PROBE_RE.search(blob):
                rel.append(c)
        parts.append(
            f"Start-like commands and anything touching localhost/curl/browser (first start-like command index: {first_start}):\n"
        )
    if not rel:
        parts.append("(none)\n")
    for c in rel[:40]:
        parts.append(_fmt_call(c))
    if len(rel) > 40:
        parts.append(f"... {len(rel) - 40} more omitted\n")
    parts.append("\nFinal agent message (tail):\n```\n" + final_message[-800:] + "\n```\n")
    return "\n".join(parts)


def cmd_extract(args: argparse.Namespace) -> None:
    upstream = Path(args.upstream).resolve()
    out = Path(args.out)
    (out / "evidence").mkdir(parents=True, exist_ok=True)
    items, verdicts = [], []
    trials = sorted(p.parent for p in Path(args.jobs).rglob("result.json") if (p.parent / "verifier").is_dir())
    cache = {}
    for trial in trials:
        meta = _trial_meta(trial)
        if not meta["folder"]:
            continue
        if meta["folder"] not in cache:
            cache[meta["folder"]] = _import_upstream(upstream, meta["folder"])
        transcript, workflow = cache[meta["folder"]]
        traj = trial / "agent" / "trajectory.json"
        if not traj.is_file():
            continue
        adapted = transcript.adapt_transcript(transcript.parse_trajectory(traj))
        calls = adapted.tool_calls
        final = ""
        for part in adapted.parts:
            if part.kind == "message" and part.role in {"assistant", "agent"} and part.text:
                final = part.text
        for check in JUDGE_CHECKS:
            jpath = trial / "verifier" / f"judge-output-{check}.json"
            if not jpath.is_file():
                continue
            j = json.loads(jpath.read_text())
            iid = item_id(trial, check)
            verdict = j.get("verdict") or ("error" if "error" in j else None)
            verdicts.append({"item": iid, "check": check, "verdict": verdict, "reason": j.get("reason", j.get("error", ""))})
            if verdict in ("skipped", None):
                continue
            items.append({"item": iid, "check": check, "case": meta["folder"], "surface": meta["surface"], "trial": f"{trial.parent.name}/{trial.name}", "split": args.split})
            (out / "evidence" / f"{iid}.md").write_text(
                f"# {iid}\n\ncheck: {check}\n\n" + evidence(check, calls, workflow, final)
            )
    (out / f"items-{args.split}.jsonl").write_text("".join(json.dumps(i) + "\n" for i in items))
    (out / f"verdicts-{args.split}.jsonl").write_text("".join(json.dumps(v) + "\n" for v in verdicts))
    print(f"{len(items)} judge items from {len(trials)} trials -> {out}")


def rule_label(check: str, calls: list, workflow) -> str | None:
    if check == "WF-E-01":
        rel = [c for c in calls if c.command and workflow.is_scaffold_create(c.command)]
        bad = lambda c: (c.exit_code not in (None, 0)) or c.success is False  # noqa: E731
    elif check == "WF-E-02":
        rel = [c for c in calls if c.command and workflow.is_build_command(c.command)]
        bad = lambda c: (c.exit_code not in (None, 0)) or c.success is False or bool(BUILD_ERR_RE.search(c.output or ""))  # noqa: E731
    else:
        return None
    if not rel:
        return "skipped"
    if any(c.exit_code is None and c.success is None and not (c.output or "").strip() for c in rel):
        return "insufficient_evidence"
    return "fail" if any(bad(c) for c in rel) else "pass"


def cmd_rules(args: argparse.Namespace) -> None:
    upstream = Path(args.upstream).resolve()
    rows = []
    cache = {}
    for trial in sorted(p.parent for p in Path(args.jobs).rglob("result.json") if (p.parent / "verifier").is_dir()):
        meta = _trial_meta(trial)
        if not meta["folder"] or not (trial / "agent" / "trajectory.json").is_file():
            continue
        if meta["folder"] not in cache:
            cache[meta["folder"]] = _import_upstream(upstream, meta["folder"])
        transcript, workflow = cache[meta["folder"]]
        calls = transcript.adapt_transcript(transcript.parse_trajectory(trial / "agent" / "trajectory.json")).tool_calls
        for check in ("WF-E-01", "WF-E-02"):
            rows.append({"item": item_id(trial, check), "check": check, "rule_label": rule_label(check, calls, workflow)})
    Path(args.out).write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"{len(rows)} rule labels -> {args.out}")


def cmd_replay(args: argparse.Namespace) -> None:
    """Re-ask the judge on saved compact transcripts. Needs ANTHROPIC_API_KEY in env."""
    upstream = Path(args.upstream).resolve()
    items = [json.loads(line) for line in Path(args.items).read_text().splitlines() if line.strip()]
    jobs = Path(args.jobs)
    out = Path(args.out)
    done = set()
    if out.is_file():
        done = {(r["item"], r["rep"]) for r in map(json.loads, out.read_text().splitlines())}
    spent = 0.0
    with out.open("a") as fh:
        for item in items:
            trial = jobs / item["trial"]
            judge_dir = upstream / "tasks" / item["case"] / "tests" / "judge"
            tests_dir = judge_dir.parent
            for mod in ("lib", "lib.transcript", "lib.workspace", "checks", "test_workflow", "schema", "run"):
                sys.modules.pop(mod, None)
            sys.path[:0] = [str(tests_dir), str(judge_dir)]
            try:
                run = importlib.import_module("run")
            finally:
                del sys.path[:2]
            compact = (trial / "verifier" / "compact-transcript.txt").read_text()
            instruction = (upstream / "tasks" / item["case"] / "instruction.md").read_text().strip()
            system = (judge_dir / "prompts" / "SYSTEM.md").read_text().strip()
            output_spec = (judge_dir / "prompts" / "OUTPUT.md").read_text().strip()
            rubric = (judge_dir / "prompts" / f"{item['check']}.md").read_text().strip()
            user = run._user_message(instruction, rubric, compact, output_spec)
            for rep in range(1, args.k + 1):
                if (item["item"], rep) in done:
                    continue
                if spent >= args.cap:
                    print(f"STOP at cap ${args.cap}: spent ${spent:.4f}")
                    return
                try:
                    v = run._call_anthropic(system, user)
                    meta = run._last_call_meta()
                    row = {"item": item["item"], "rep": rep, "verdict": v.verdict, **meta}
                except run.JudgeInfraError as exc:
                    meta = run._last_call_meta()
                    row = {"item": item["item"], "rep": rep, "verdict": "error", "error": str(exc), **meta}
                usd, _ = price_request(
                    str(meta.get("model") or "claude-haiku-5-5"),
                    usage_from_api({"input_tokens": meta.get("input_tokens") or 0, "output_tokens": meta.get("output_tokens") or 0}),
                )
                spent += usd
                fh.write(json.dumps(row) + "\n")
                fh.flush()
    print(f"replay done; spent ${spent:.4f} (token estimate)")


def cmd_sample(args: argparse.Namespace) -> None:
    """Seeded sample of items to label, stratified by check. Reads only the
    items file (never verdicts), so the sample cannot depend on the judge."""
    import random

    items = [json.loads(line) for line in Path(args.items).read_text().splitlines() if line.strip()]
    by_check = defaultdict(list)
    for it in items:
        by_check[it["check"]].append(it)
    rng = random.Random(args.seed)
    chosen = []
    for check in sorted(by_check):
        pool = sorted(by_check[check], key=lambda it: it["item"])
        chosen += rng.sample(pool, min(args.per_check, len(pool)))
    rng.shuffle(chosen)
    Path(args.out).write_text("".join(json.dumps({"item": it["item"], "check": it["check"]}) + "\n" for it in chosen))
    print(f"sampled {len(chosen)} of {len(items)} items -> {args.out}")


def _load(path: Path, key: str = "item") -> dict[str, dict]:
    out = {}
    if path and Path(path).is_file():
        for line in Path(path).read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row[key]] = row
    return out


def agreement(pairs: list[tuple[str, str]]) -> dict:
    if not pairs:
        return {"n": 0}
    agree = sum(1 for a, b in pairs if a == b)
    acc = wilson(agree, len(pairs))
    k = kappa_ci(pairs)
    conf = Counter(f"ref={a} judge={b}" for a, b in pairs)
    return {
        "n": len(pairs),
        "accuracy": acc.estimate,
        "accuracy_ci": [acc.low, acc.high],
        "kappa": k.estimate,
        "kappa_ci": [k.low, k.high],
        "confusion": dict(sorted(conf.items())),
    }


def cmd_score(args: argparse.Namespace) -> None:
    labels = _load(Path(args.labels))
    verdicts = {}
    for vp in args.verdicts:
        verdicts.update(_load(Path(vp)))
    items = {}
    for ip in args.items:
        items.update(_load(Path(ip)))
    rules = _load(Path(args.rules)) if args.rules else {}
    result: dict = {}
    by_split = defaultdict(list)
    by_check = defaultdict(list)
    for iid, lab in labels.items():
        v = verdicts.get(iid, {}).get("verdict")
        if v is None or iid not in items:
            continue
        split = items[iid].get("split", "?")
        by_split[split].append((lab["label"], v))
        if split == "test":
            by_check[items[iid]["check"]].append((lab["label"], v))
    result["vs_reference_labels"] = {s: agreement(p) for s, p in sorted(by_split.items())}
    result["vs_reference_labels_test_by_check"] = {c: agreement(p) for c, p in sorted(by_check.items())}
    if rules:
        rp = []
        for iid, r in rules.items():
            v = verdicts.get(iid, {}).get("verdict")
            if v is None or r["rule_label"] in (None, "skipped") or v == "skipped":
                continue
            if items.get(iid, {}).get("split") != "test":
                continue
            rp.append((r["rule_label"], v))
        result["vs_rule_labels_test"] = agreement(rp)
        lr = [(labels[i]["label"], r["rule_label"]) for i, r in rules.items() if i in labels and r["rule_label"] not in (None, "skipped")]
        result["reference_vs_rule_labels"] = agreement(lr)
    if args.replay and Path(args.replay).is_file():
        reps = defaultdict(list)
        for line in Path(args.replay).read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                reps[row["item"]].append(row["verdict"])
        stable = 0
        n = 0
        for iid, vs in reps.items():
            orig = verdicts.get(iid, {}).get("verdict")
            if orig is None:
                continue
            n += 1
            stable += int(len(set(vs + [orig])) == 1)
        ci = wilson(stable, n)
        errors = sum(1 for vs in reps.values() for v in vs if v == "error")
        result["repeat_stability"] = {"items": n, "all_calls_identical": stable, "rate": ci.estimate, "ci": [ci.low, ci.high], "replay_errors": errors}
    infra = Counter(v.get("verdict") for v in verdicts.values())
    result["verdict_counts"] = dict(infra)
    text = json.dumps(result, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print(text)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--upstream", required=True)
    e.add_argument("--jobs", required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--split", required=True, choices=["dev", "test"])
    r = sub.add_parser("rules")
    r.add_argument("--upstream", required=True)
    r.add_argument("--jobs", required=True)
    r.add_argument("--out", required=True)
    rp = sub.add_parser("replay")
    rp.add_argument("--upstream", required=True)
    rp.add_argument("--jobs", required=True)
    rp.add_argument("--items", required=True)
    rp.add_argument("--out", required=True)
    rp.add_argument("--k", type=int, default=3)
    rp.add_argument("--cap", type=float, required=True)
    sm = sub.add_parser("sample")
    sm.add_argument("--items", required=True)
    sm.add_argument("--out", required=True)
    sm.add_argument("--per-check", type=int, default=10)
    sm.add_argument("--seed", type=int, default=20261202)
    s = sub.add_parser("score")
    s.add_argument("--labels", required=True)
    s.add_argument("--verdicts", nargs="+", required=True)
    s.add_argument("--items", nargs="+", required=True)
    s.add_argument("--rules")
    s.add_argument("--replay")
    s.add_argument("--out")
    args = p.parse_args(argv)
    {"extract": cmd_extract, "rules": cmd_rules, "replay": cmd_replay, "sample": cmd_sample, "score": cmd_score}[args.cmd](args)


if __name__ == "__main__":
    main()
