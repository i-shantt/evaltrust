"""Run paid Claude Code trials through the patched upstream runner, with a hard cap.

One Harbor job per (case, surface), `--attempts R` trials each, run one at a
time. Before each job the runner checks that the worst case for that job
(R x the per-trial Claude Code budget, plus a judge allowance) still fits under
the run cap; after each job it prices every trial from token usage
(evaltrust.cost) and appends to a JSONL ledger. It stops on the first job that
would not fit.

The API key is read from an env file into the child process environment only.
It is never printed or written anywhere by this module.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .cost import trial_cost

JUDGE_ALLOWANCE_PER_TRIAL = 0.05  # 4 judge calls on <= 70K-token transcripts


def load_key(env_file: Path, name: str = "ANTHROPIC_API_KEY") -> str:
    for line in Path(env_file).read_text().splitlines():
        line = line.strip()
        if line.startswith(f"{name}="):
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            if value:
                return value
    raise SystemExit(f"{name} not found in {env_file}")


def ledger_total(ledger: Path) -> float:
    if not ledger.is_file():
        return 0.0
    total = 0.0
    for line in ledger.read_text().splitlines():
        if line.strip():
            total += float(json.loads(line).get("booked_usd") or 0.0)
    return total


def newest_job(jobs_dir: Path, before: set[str]) -> Path | None:
    new = [p for p in jobs_dir.iterdir() if p.is_dir() and p.name not in before]
    return sorted(new)[-1] if new else None


def run(args: argparse.Namespace) -> int:
    upstream = Path(args.upstream).resolve()
    jobs_dir = upstream / "jobs"
    ledger = Path(args.ledger)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["ANTHROPIC_API_KEY"] = load_key(Path(args.env_file))
    env.pop("OPENAI_API_KEY", None)
    if args.harbor_bin:
        env["PATH"] = f"{Path(args.harbor_bin).resolve()}:{env.get('PATH', '')}"
    if (upstream / ".env").exists():
        raise SystemExit(
            f"{upstream / '.env'} exists; remove it so Harbor reads keys from this process only"
        )

    spent = ledger_total(ledger) if args.resume else 0.0
    if not args.resume and ledger.exists() and ledger.read_text().strip():
        raise SystemExit(f"{ledger} is not empty; pass --resume to continue it")
    worst_job = args.attempts * (args.trial_cap + JUDGE_ALLOWANCE_PER_TRIAL)
    plan = [(c, s) for c in args.cases.split(",") for s in args.surfaces.split(",")]
    done = set()
    if args.resume and ledger.is_file():
        for line in ledger.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                done.add((row["case"], row["surface"]))
    for case, surface in plan:
        if (case, surface) in done:
            continue
        if spent + worst_job > args.run_cap:
            print(
                f"STOP: spent ${spent:.4f}; next job worst case ${worst_job:.2f} would pass cap ${args.run_cap:.2f}",
                flush=True,
            )
            return 3
        before = {p.name for p in jobs_dir.iterdir()} if jobs_dir.is_dir() else set()
        cmd = [
            sys.executable,
            str(upstream / "scripts" / "run.py"),
            "custom",
            "--cases", case,
            "--agents", "claude-code",
            "--surface", surface,
            "--mode", "low",
            "--model", args.model,
            "--attempts", str(args.attempts),
            "--agent-kwarg", f"max_budget_usd={args.trial_cap:.2f}",
            "--judge", "anthropic",
            "--env", "docker",
            "--override-memory-mb", str(args.memory_mb),
            "--concurrent", "1",
            "--no-ingest",
        ]
        print(f"[{time.strftime('%H:%M:%S')}] job {case}/{surface} x{args.attempts} (spent so far ${spent:.4f})", flush=True)
        log_path = ledger.parent / f"harbor-{case}-{surface}.log"
        with log_path.open("w") as log:
            proc = subprocess.run(cmd, cwd=upstream, env=env, stdout=log, stderr=subprocess.STDOUT)
        job = newest_job(jobs_dir, before)
        if job is None:
            print(f"ERROR: no job directory produced (exit {proc.returncode}); see {log_path}", flush=True)
            return 4
        trials = sorted(p for p in job.iterdir() if p.is_dir())
        job_cost = 0.0
        rows = []
        for trial in trials:
            cost = trial_cost(trial)
            reward_file = trial / "verifier" / "reward.txt"
            reward = float(reward_file.read_text()) if reward_file.is_file() else None
            row = {
                "case": case,
                "surface": surface,
                "model": args.model,
                "job": job.name,
                "trial": trial.name,
                "reward": reward,
                **cost,
            }
            rows.append(row)
            job_cost += cost["booked_usd"]
        with ledger.open("a") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")
        spent += job_cost
        rewards = [r["reward"] for r in rows]
        print(
            f"[{time.strftime('%H:%M:%S')}] done {case}/{surface}: {len(rows)} trials, rewards {rewards}, job ${job_cost:.4f}, total ${spent:.4f}",
            flush=True,
        )
    print(f"ALL DONE total ${spent:.4f}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", required=True, help="patched upstream checkout")
    p.add_argument("--env-file", required=True)
    p.add_argument("--harbor-bin", help="directory containing the harbor executable")
    p.add_argument("--cases", required=True)
    p.add_argument("--surfaces", default="none,mcp,skills")
    p.add_argument("--attempts", type=int, required=True)
    p.add_argument("--model", default="anthropic/claude-haiku-5-5")
    p.add_argument("--trial-cap", type=float, required=True, help="Claude Code --max-budget-usd per trial")
    p.add_argument("--run-cap", type=float, required=True, help="hard cap for this whole run (USD)")
    p.add_argument("--memory-mb", type=int, default=6144)
    p.add_argument("--ledger", required=True)
    p.add_argument("--resume", action="store_true")
    raise SystemExit(run(p.parse_args(argv)))


if __name__ == "__main__":
    main()
