"""Re-run the verifier on the workspaces agents left behind, under two verifier versions ($0).

Harbor copies each trial's /workspace into `artifacts/workspace`. For every
trial this starts a fresh container from the task image, copies that workspace
in, and runs `tests/test.sh` once per verifier "arm" (for example the verifier
the run used, and the same verifier with later patches), collecting
`/logs/verifier` each time. The agent trajectory is not copied and no API key
is passed into the container, so the workflow and judge steps cannot call any
model: only the source, app-run and browser checks (CQ/AR/BR) are compared.

Usage:
  python -m evaltrust.reverify --jobs work/upstream/jobs \
      --arm published=work/upstream --arm patched=work/up-patched \
      --out work/reverify [--parallel 2] [--memory 3g] [--only TRIAL,...]
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .gate import _trial_from_dir
from .mutate import ensure_image, sh

PRODUCT = ("CQ-", "AR-", "BR-")


def find_trials(jobs: Path) -> list[Path]:
    return sorted(
        p.parent for p in jobs.rglob("result.json")
        if (p.parent / "verifier").is_dir() and (p.parent / "artifacts" / "workspace").is_dir()
    )


def read_checks(vdir: Path) -> dict[str, str] | None:
    path = vdir / "checks.json"
    if not path.is_file():
        return None
    return {
        c["name"]: ("skipped" if c.get("status") == "skipped" else ("pass" if c.get("passed") else "fail"))
        for c in json.loads(path.read_text())["checks"]
    }


def product_reward(checks: dict[str, str] | None) -> float | None:
    """Upstream weighting (AR/BR x2) over CQ/AR/BR checks that were scored."""
    if not checks:
        return None
    rows = [(cid, v == "pass") for cid, v in checks.items() if cid.startswith(PRODUCT) and v != "skipped"]
    if not rows:
        return None
    w = [(2 if cid.startswith(("AR-", "BR-")) else 1, ok) for cid, ok in rows]
    return sum(x for x, ok in w if ok) / sum(x for x, _ in w)


def reverify_trial(trial: Path, arms: list[tuple[str, Path]], out: Path, image: str, memory: str) -> dict:
    meta = _trial_from_dir(trial)
    folder = meta["case"]
    tid = f"{trial.parent.name}/{trial.name}"
    tout = out / trial.parent.name / trial.name
    record = {"trial": tid, "case": folder, "surface": meta["surface"], "arms": {}}
    original = read_checks(trial / "verifier")
    record["original"] = {"checks": original, "product_reward": product_reward(original), "reward": meta["reward"]}
    done = tout / "record.json"
    if done.is_file():
        return json.loads(done.read_text())
    if tout.exists():
        shutil.rmtree(tout)
    tout.mkdir(parents=True)
    name = f"et-rv-{trial.name}"[:60]
    sh(["docker", "rm", "-f", name], check=False)
    sh([
        "docker", "run", "-d", "--name", name, "--memory", memory, "--cpus", "2",
        "-e", "OPENAI_API_KEY=", "-e", "ANTHROPIC_API_KEY=", image,
    ])
    try:
        sh(["docker", "exec", name, "bash", "-lc", "mkdir -p /workspace"])
        sh(["docker", "cp", f"{trial / 'artifacts' / 'workspace'}/.", f"{name}:/workspace"])
        for arm, upstream in arms:
            sh(["docker", "exec", name, "bash", "-lc", "rm -rf /tests /logs/verifier && mkdir -p /logs/verifier"])
            sh(["docker", "cp", str(upstream / "tasks" / folder / "tests"), f"{name}:/tests"])
            t0 = time.time()
            proc = sh(["docker", "exec", name, "bash", "/tests/test.sh"], check=False, timeout=2400)
            adir = tout / arm
            adir.mkdir()
            (adir / "test-stdout.txt").write_text(proc.stdout[-100_000:] + "\n--- stderr ---\n" + proc.stderr[-20_000:])
            sh(["docker", "cp", f"{name}:/logs/verifier", str(adir / "verifier")], check=False)
            checks = read_checks(adir / "verifier")
            record["arms"][arm] = {
                "checks": checks,
                "product_reward": product_reward(checks),
                "verifier_sec": round(time.time() - t0, 1),
                "verifier_exit": proc.returncode,
            }
        done.write_text(json.dumps(record, indent=2))
        return record
    finally:
        sh(["docker", "rm", "-f", name], check=False)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--jobs", type=Path, required=True)
    p.add_argument("--arm", action="append", required=True, help="NAME=UPSTREAM_DIR (run in the order given)")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--parallel", type=int, default=1)
    p.add_argument("--memory", default="3g")
    p.add_argument("--image-tag", default="evaltrust-task")
    p.add_argument("--only", default="", help="comma-separated trial dir names")
    args = p.parse_args(argv)
    arms = [(a.split("=", 1)[0], Path(a.split("=", 1)[1]).resolve()) for a in args.arm]
    trials = find_trials(args.jobs)
    if args.only:
        keep = set(args.only.split(","))
        trials = [t for t in trials if t.name in keep]
    first = _trial_from_dir(trials[0])["case"]
    image = ensure_image(arms[0][1], first, args.image_tag)
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"[{time.strftime('%H:%M:%S')}] {len(trials)} trials x {len(arms)} arms, image {image}", flush=True)

    def one(trial: Path) -> dict | None:
        try:
            rec = reverify_trial(trial, arms, args.out, image, args.memory)
        except Exception as exc:  # keep going; the failure is recorded
            rec = {"trial": f"{trial.parent.name}/{trial.name}", "error": str(exc)[:500]}
        line = rec.get("error") or " ".join(
            f"{a}={(r['product_reward'] if r['product_reward'] is not None else float('nan')):.3f}" for a, r in rec["arms"].items()
        )
        orig = (rec.get("original") or {}).get("product_reward")
        print(f"[{time.strftime('%H:%M:%S')}] {rec['trial']}: original={orig if orig is None else round(orig, 3)} {line}", flush=True)
        return rec

    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        records = list(pool.map(one, trials))
    (args.out / "records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records if r))


if __name__ == "__main__":
    main()
