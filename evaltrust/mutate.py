"""Mutation testing for coding-agent-evals verifiers (no model calls, $0).

For one case: build the gold app once in the task image (the task's own
solution/solve.sh), snapshot the container, then for the unmutated gold
(several controls) and for every mutant start a fresh container from the
snapshot, apply the mutant's edits, run the task's own tests/test.sh, and
collect /logs/verifier. Nothing in the upstream task directory is modified.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
APPLY_SCRIPT = HERE / "mutant_apply.py"
SOURCE_EXCLUDES = ["node_modules", ".next", "dist", ".git", ".expo", ".mastra", ".turbo"]


def sh(cmd: list[str], *, check: bool = True, timeout: int | None = None, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=check, timeout=timeout, capture_output=capture, text=True)


def case_folder(upstream: Path, case_id: str) -> str:
    catalog = json.loads((upstream / "catalog.yaml").read_text())
    for case in catalog["cases"]:
        if case["id"] == case_id:
            return case["folder"]
    raise SystemExit(f"unknown case {case_id}")


def ensure_image(upstream: Path, folder: str, tag: str) -> str:
    env_dir = upstream / "tasks" / folder / "environment"
    digest = hashlib.sha256()
    for path in sorted(env_dir.iterdir()):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    image = f"{tag}:{digest.hexdigest()[:12]}"
    if sh(["docker", "image", "inspect", image], check=False).returncode != 0:
        print(f"building {image} from {env_dir}", flush=True)
        sh(["docker", "build", "-t", image, str(env_dir)], capture=False)
    return image


def load_mutants(mutants_dir: Path, case_id: str) -> list[dict]:
    out = []
    for path in sorted((mutants_dir / case_id).glob("*.toml")):
        spec = tomllib.loads(path.read_text())
        spec.setdefault("id", path.stem)
        spec["_path"] = str(path)
        out.append(spec)
    return out


def apply_repair(name: str, upstream: Path, folder: str, repair: dict, out_dir: Path) -> None:
    """Apply a disclosed gold repair (same edit format as mutants) inside the
    gold-build container, after solve.sh and before the snapshot. Saves the diff."""
    sh(["docker", "cp", str(upstream / "tasks" / folder / "tests"), f"{name}:/tests"])
    root = sh(["docker", "exec", name, "python3", "/tests/lib/workspace.py", "--print-root"]).stdout.strip()
    spec_path = out_dir / "repair.json"
    spec_path.write_text(json.dumps({k: v for k, v in repair.items() if not k.startswith("_")}, indent=2))
    sh(["docker", "cp", str(spec_path), f"{name}:/tmp/repair.json"])
    sh(["docker", "cp", str(APPLY_SCRIPT), f"{name}:/tmp/mutant_apply.py"])
    excludes = " ".join(f"--exclude={e}" for e in SOURCE_EXCLUDES)
    sh(["docker", "exec", name, "bash", "-lc", f"mkdir -p /tmp/gold-orig && cd {root} && tar {excludes} -cf - . | tar -C /tmp/gold-orig -xf -"])
    proc = sh(["docker", "exec", name, "python3", "/tmp/mutant_apply.py", "/tmp/repair.json", root], check=False)
    (out_dir / "repair.log").write_text(proc.stdout + proc.stderr)
    if proc.returncode != 0:
        raise RuntimeError(f"gold repair did not apply: {proc.stderr.strip()}")
    diff_excludes = " ".join(f"-x {e}" for e in SOURCE_EXCLUDES)
    diff = sh(["docker", "exec", name, "bash", "-lc", f"cd / && diff -ruN {diff_excludes} /tmp/gold-orig {root} || true"]).stdout
    (out_dir / "repair.diff").write_text(diff)
    sh(["docker", "exec", name, "bash", "-lc", "rm -rf /tmp/gold-orig /tests /tmp/repair.json /tmp/mutant_apply.py"])
    print(f"  gold repair applied ({len(diff.splitlines())} diff lines)", flush=True)


def build_gold(
    image: str, upstream: Path, folder: str, case_id: str, out_dir: Path, memory: str,
    attempts: int = 3, repair: dict | None = None,
) -> str:
    """Run the case's solve.sh in a fresh container and snapshot it.

    The scaffolder downloads templates from GitHub, which sometimes times out
    (rate limiting); retry in a fresh container with a backoff.
    """
    name = f"et-{case_id}-gold-build"
    for attempt in range(1, attempts + 1):
        sh(["docker", "rm", "-f", name], check=False)
        sh(["docker", "run", "-d", "--name", name, "--memory", memory, "--cpus", "4", image])
        try:
            sh(["docker", "cp", str(upstream / "tasks" / folder / "solution"), f"{name}:/solution"])
            if repair and repair.get("solve_edit"):
                # Disclosed edits to the case's solve script itself (e.g. a cosmetic
                # step that aborts the whole oracle under `set -e`).
                spec_path = out_dir / "solve-repair.json"
                spec_path.write_text(json.dumps({"edit": repair["solve_edit"]}, indent=2))
                sh(["docker", "cp", str(spec_path), f"{name}:/tmp/solve-repair.json"])
                sh(["docker", "cp", str(APPLY_SCRIPT), f"{name}:/tmp/mutant_apply.py"])
                sh(["docker", "exec", name, "bash", "-lc", "cp -r /solution /tmp/solution-orig"])
                sh(["docker", "exec", name, "python3", "/tmp/mutant_apply.py", "/tmp/solve-repair.json", "/solution"])
                d = sh(["docker", "exec", name, "bash", "-lc", "cd / && diff -ruN /tmp/solution-orig /solution || true"]).stdout
                (out_dir / "solve-repair.diff").write_text(d)
            t0 = time.time()
            proc = sh(["docker", "exec", name, "bash", "-lc", "bash /solution/solve.sh"], check=False, timeout=3600)
            (out_dir / "solve.log").write_text(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
            if proc.returncode == 0:
                print(f"  gold built in {time.time() - t0:.0f}s (attempt {attempt})", flush=True)
                if repair is not None and repair.get("edit"):
                    apply_repair(name, upstream, folder, repair, out_dir)
                snap = f"evaltrust-snap:{case_id}"
                sh(["docker", "commit", name, snap])
                return snap
            transient = re.search(r"timed out|rate limit|ETIMEDOUT|ECONNRESET|EAI_AGAIN|503|502", proc.stdout + proc.stderr, re.I)
            if not transient or attempt == attempts:
                raise RuntimeError(f"solve.sh failed for {case_id} (exit {proc.returncode}); see {out_dir / 'solve.log'}")
            print(f"  solve.sh transient failure (attempt {attempt}); retrying", flush=True)
        finally:
            sh(["docker", "rm", "-f", name], check=False)
        time.sleep(90 * attempt)
    raise RuntimeError("unreachable")


def dump_source(snap: str, case_id: str, dest: Path) -> None:
    """Copy the gold app's source (no node_modules/build output) to the host."""
    name = f"et-{case_id}-dump"
    sh(["docker", "rm", "-f", name], check=False)
    sh(["docker", "run", "-d", "--name", name, snap])
    try:
        excludes = " ".join(f"--exclude={e}" for e in SOURCE_EXCLUDES)
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True)
        tar = subprocess.run(
            ["docker", "exec", name, "bash", "-lc", f"cd /workspace && tar {excludes} -cf - ."],
            check=True, capture_output=True,
        )
        subprocess.run(["tar", "-C", str(dest), "-xf", "-"], input=tar.stdout, check=True)
    finally:
        sh(["docker", "rm", "-f", name], check=False)


def run_variant(
    snap: str,
    upstream: Path,
    folder: str,
    case_id: str,
    variant: str,
    spec: dict | None,
    out_dir: Path,
    memory: str,
) -> dict:
    name = f"et-{case_id}-{variant}"[:60]
    vdir = out_dir / variant
    if vdir.exists():
        shutil.rmtree(vdir)
    vdir.mkdir(parents=True)
    sh(["docker", "rm", "-f", name], check=False)
    sh(["docker", "run", "-d", "--name", name, "--memory", memory, "--cpus", "2", snap])
    record: dict = {"case": case_id, "variant": variant, "applicable": True}
    try:
        sh(["docker", "cp", str(upstream / "tasks" / folder / "tests"), f"{name}:/tests"])
        root = sh(["docker", "exec", name, "python3", "/tests/lib/workspace.py", "--print-root"]).stdout.strip()
        record["app_root"] = root
        if spec is not None:
            payload = {k: v for k, v in spec.items() if not k.startswith("_")}
            (vdir / "mutant.json").write_text(json.dumps(payload, indent=2))
            sh(["docker", "cp", str(vdir / "mutant.json"), f"{name}:/tmp/mutant.json"])
            sh(["docker", "cp", str(APPLY_SCRIPT), f"{name}:/tmp/mutant_apply.py"])
            excludes = " ".join(f"--exclude={e}" for e in SOURCE_EXCLUDES)
            sh(["docker", "exec", name, "bash", "-lc", f"mkdir -p /tmp/orig && cd {root} && tar {excludes} -cf - . | tar -C /tmp/orig -xf -"])
            proc = sh(["docker", "exec", name, "python3", "/tmp/mutant_apply.py", "/tmp/mutant.json", root], check=False)
            (vdir / "apply.log").write_text(proc.stdout + proc.stderr)
            if proc.returncode == 3:
                record["applicable"] = False
                record["not_applicable_reason"] = proc.stderr.strip()
                return record
            if proc.returncode != 0:
                raise RuntimeError(f"apply failed: {proc.stderr}")
            diff_excludes = " ".join(f"-x {e}" for e in SOURCE_EXCLUDES)
            diff = sh(
                ["docker", "exec", name, "bash", "-lc", f"cd / && diff -ruN {diff_excludes} /tmp/orig {root} | sed -e 's#/tmp/orig#a#' -e 's#{root}#b#'"],
                check=False,
            ).stdout
            (vdir / "mutant.diff").write_text(diff)
        t0 = time.time()
        proc = sh(["docker", "exec", name, "bash", "/tests/test.sh"], check=False, timeout=2400)
        record["verifier_sec"] = round(time.time() - t0, 1)
        record["verifier_exit"] = proc.returncode
        (vdir / "test-stdout.txt").write_text(proc.stdout[-200_000:] + "\n--- stderr ---\n" + proc.stderr[-50_000:])
        sh(["docker", "cp", f"{name}:/logs/verifier", str(vdir / "verifier")], check=False)
        checks_path = vdir / "verifier" / "checks.json"
        reward_path = vdir / "verifier" / "reward.txt"
        if checks_path.is_file():
            checks = json.loads(checks_path.read_text())["checks"]
            record["checks"] = {
                c["name"]: ("skipped" if c.get("status") == "skipped" else ("pass" if c.get("passed") else "fail"))
                for c in checks
            }
        record["reward"] = float(reward_path.read_text()) if reward_path.is_file() else None
        return record
    finally:
        sh(["docker", "rm", "-f", name], check=False)


def run_case(args: argparse.Namespace, case_id: str) -> list[dict]:
    upstream = Path(args.upstream).resolve()
    folder = case_folder(upstream, case_id)
    out_dir = Path(args.out).resolve() / case_id
    out_dir.mkdir(parents=True, exist_ok=True)
    image = ensure_image(upstream, folder, args.image_tag)
    mutants = load_mutants(Path(args.mutants), case_id)
    only = set(args.only.split(",")) if args.only else None
    print(f"[{time.strftime('%H:%M:%S')}] {case_id}: {len(mutants)} mutants, {args.controls} gold controls", flush=True)
    snap = f"evaltrust-snap:{case_id}"
    repair = None
    if not (args.reuse_snapshot and sh(["docker", "image", "inspect", snap], check=False).returncode == 0):
        repair = None
        if args.repairs:
            rp = Path(args.repairs) / f"{case_id}.toml"
            if rp.is_file():
                repair = tomllib.loads(rp.read_text())
        snap = build_gold(image, upstream, folder, case_id, out_dir, args.memory, repair=repair)
    if args.dump:
        dump_source(snap, case_id, Path(args.dump).resolve() / case_id)
    records = []
    try:
        variants: list[tuple[str, dict | None]] = [(f"gold-{i + 1 + args.control_offset}", None) for i in range(args.controls)]
        variants += [(m["id"], m) for m in mutants]
        for variant, spec in variants:
            if only and variant not in only:
                continue
            rec = run_variant(snap, upstream, folder, case_id, variant, spec, out_dir, args.memory)
            rec["gold_repaired"] = repair is not None
            if spec is not None:
                rec["expect_fail"] = list(spec.get("expect_fail", []))
                rec["behaviour"] = spec.get("behaviour", "")
            records.append(rec)
            status = "N/A" if not rec["applicable"] else f"reward {rec.get('reward')}"
            fails = [k for k, v in (rec.get("checks") or {}).items() if v == "fail"]
            print(f"  {variant}: {status} fails={fails}", flush=True)
            with (out_dir / "records.jsonl").open("a") as fh:
                fh.write(json.dumps(rec) + "\n")
            if args.abort_on_broken_gold and spec is None and any(
                (rec.get("checks") or {}).get(g) == "fail" for g in ("AR-01", "AR-02", "AR-03")
            ):
                print(f"  gold app does not build/start ({variant}); skipping the rest of {case_id}", flush=True)
                break
    finally:
        if not args.keep_snapshot:
            sh(["docker", "rmi", "-f", snap], check=False)
    return records


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", required=True)
    p.add_argument("--mutants", required=True, help="mutants/ directory (one subdir per case id)")
    p.add_argument("--out", required=True)
    p.add_argument("--cases", required=True)
    p.add_argument("--controls", type=int, default=3)
    p.add_argument("--control-offset", type=int, default=0, help="number the controls from offset+1 (for a second pass)")
    p.add_argument("--only", help="comma-separated variant ids to run (default all)")
    p.add_argument("--memory", default="3g")
    p.add_argument("--image-tag", default="evaltrust-task")
    p.add_argument("--keep-snapshot", action="store_true")
    p.add_argument("--reuse-snapshot", action="store_true")
    p.add_argument("--abort-on-broken-gold", action="store_true", help="stop a case if a gold control fails AR-01..03")
    p.add_argument("--repairs", help="repairs/ directory: <case>.toml applied to the gold app before snapshotting")
    p.add_argument("--dump", help="copy each gold app's source to DIR/<case> (for writing mutants)")
    args = p.parse_args(argv)
    for case_id in args.cases.split(","):
        try:
            run_case(args, case_id)
        except Exception as exc:  # noqa: BLE001 - keep going across cases
            print(f"  ERROR {case_id}: {exc}", flush=True)
            out_dir = Path(args.out).resolve() / case_id
            out_dir.mkdir(parents=True, exist_ok=True)
            with (out_dir / "records.jsonl").open("a") as fh:
                fh.write(json.dumps({"case": case_id, "variant": "_case_error", "error": str(exc)}) + "\n")
    sys.exit(0)


if __name__ == "__main__":
    main()
