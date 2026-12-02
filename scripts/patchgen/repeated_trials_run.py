#!/usr/bin/env python3
"""Regenerate the scripts/run.py half of patch 0003 in an upstream checkout.

Adds --attempts (Harbor n_attempts), --agent-kwarg (per-agent kwargs such as a
Claude Code --max-budget-usd cap), --model (override the catalog model),
--judge (JUDGE_PROVIDER for the grader) and --override-memory-mb. Defaults
leave the generated YAML byte-identical to upstream.
"""
from __future__ import annotations

import sys
from pathlib import Path


def sub(s: str, old: str, new: str, count: int = 1) -> str:
    assert s.count(old) == count, (old, s.count(old))
    return s.replace(old, new)


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    p = root / "scripts" / "run.py"
    s = p.read_text()

    s = sub(
        s,
        "    env_kwargs: dict[str, str],\n    concurrent: int,\n) -> str:\n",
        "    env_kwargs: dict[str, str],\n    concurrent: int,\n"
        "    attempts: int = 1,\n"
        "    agent_kwargs: dict[str, str] | None = None,\n"
        "    judge: str | None = None,\n"
        "    override_memory_mb: int | None = None,\n"
        ") -> str:\n",
    )
    s = sub(s, '        "n_attempts: 1",\n', '        f"n_attempts: {attempts}",\n')
    s = sub(
        s,
        '    lines.append("  delete: true")\n',
        '    lines.append("  delete: true")\n'
        "    if override_memory_mb:\n"
        '        lines.append(f"  override_memory_mb: {override_memory_mb}")\n',
    )
    s = sub(
        s,
        '    lines.append(\'    - "**/*"\')\n    emit_env_block(lines, env_pairs)\n',
        '    lines.append(\'    - "**/*"\')\n'
        "    verifier_pairs = list(env_pairs)\n"
        "    if judge:\n"
        '        verifier_pairs.append(("JUDGE_PROVIDER", judge))\n'
        "    emit_env_block(lines, verifier_pairs)\n",
    )
    s = sub(
        s,
        "            if surface == \"skills\":\n"
        "                lines.append(\"    skills:\")\n",
        "            if agent_kwargs:\n"
        '                lines.append("    kwargs:")\n'
        "                for k, v in agent_kwargs.items():\n"
        '                    lines.append(f"      {k}: {yaml_quote(str(v))}")\n'
        "            if surface == \"skills\":\n"
        "                lines.append(\"    skills:\")\n",
    )
    s = sub(
        s,
        '    p.add_argument("--no-ingest", action="store_true")\n',
        '    p.add_argument("--no-ingest", action="store_true")\n'
        "    p.add_argument(\n"
        '        "--attempts",\n'
        "        type=int,\n"
        "        default=1,\n"
        '        help="Harbor n_attempts: independent trials per (case, agent). Use >=3 to measure noise.",\n'
        "    )\n"
        "    p.add_argument(\n"
        '        "--agent-kwarg",\n'
        '        action="append",\n'
        "        default=[],\n"
        '        metavar="KEY=VALUE",\n'
        '        help="Passed into agents[].kwargs, e.g. max_budget_usd=1.50 for Claude Code. Repeatable.",\n'
        "    )\n"
        "    p.add_argument(\n"
        '        "--model",\n'
        "        default=None,\n"
        '        help="Override the catalog model for every selected agent (e.g. anthropic/claude-haiku-5-5).",\n'
        "    )\n"
        "    p.add_argument(\n"
        '        "--judge",\n'
        '        choices=["openai", "anthropic"],\n'
        "        default=None,\n"
        '        help="Grader judge backend (JUDGE_PROVIDER). Default: task default (openai).",\n'
        "    )\n"
        "    p.add_argument(\n"
        '        "--override-memory-mb",\n'
        "        type=int,\n"
        "        default=None,\n"
        '        help="environment.override_memory_mb, e.g. for a local Docker VM smaller than 8 GB.",\n'
        "    )\n",
    )
    s = sub(
        s,
        "    jobs = surface_jobs(args.surface, args.mcp, args.command)\n",
        "    if args.attempts < 1:\n"
        '        die("--attempts must be >= 1")\n'
        "    agent_kwargs = dict(\n"
        '        item.split("=", 1) for item in args.agent_kwarg if "=" in item\n'
        "    )\n"
        "    if len(agent_kwargs) != len(args.agent_kwarg):\n"
        '        die("--agent-kwarg needs KEY=VALUE")\n'
        "    if args.model and agents is not None:\n"
        '        agents = [{**a, "model": args.model} for a in agents]\n'
        "\n"
        "    jobs = surface_jobs(args.surface, args.mcp, args.command)\n",
    )
    s = sub(
        s,
        "            env_kwargs=kwargs,\n            concurrent=concurrent,\n        )\n",
        "            env_kwargs=kwargs,\n            concurrent=concurrent,\n"
        "            attempts=args.attempts,\n"
        "            agent_kwargs=agent_kwargs or None,\n"
        "            judge=args.judge,\n"
        "            override_memory_mb=args.override_memory_mb,\n"
        "        )\n",
    )
    p.write_text(s)
    print("edited scripts/run.py")


if __name__ == "__main__":
    main()
