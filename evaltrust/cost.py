"""Price a Harbor trial from token usage (Claude Code session logs + judge calls).

Claude Code prints its own `total_cost_usd`; we recompute from the per-request
usage in the session JSONL with list prices so the spend log does not depend on
a client's price table being current. The spend log books the larger of the
two numbers.

Prices are USD per million tokens (Anthropic list prices as of 2026-12-02).
Claude Haiku 5.5 has two rate cards chosen per request by prompt length
(<= 100K prompt tokens vs. more). Cache reads are 0.1x the input rate, 5-minute
cache writes 1.25x, 1-hour cache writes 2x.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

# model prefix -> (input, output) per MTok; tiered models list two cards.
PRICES: dict[str, list[tuple[int | None, float, float]]] = {
    # (max_prompt_tokens or None, input, output)
    "claude-haiku-5-5": [(100_000, 0.10, 0.50), (None, 0.50, 2.50)],
    "claude-haiku-4-5": [(None, 1.00, 5.00)],
    "claude-sonnet-5-5": [(None, 2.00, 10.00)],
    "claude-sonnet-5": [(None, 2.00, 10.00)],
    "claude-sonnet-4-6": [(None, 3.00, 15.00)],
    "claude-opus-5-5": [(None, 4.00, 20.00)],
}
UNKNOWN_MODEL_PRICE = (5.00, 25.00)  # conservative: books unknown models high


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write_5m: int = 0
    cache_write_1h: int = 0

    @property
    def prompt(self) -> int:
        return self.input + self.cache_read + self.cache_write_5m + self.cache_write_1h


@dataclass
class CostReport:
    usd: float = 0.0
    requests: int = 0
    by_model: dict[str, float] = field(default_factory=dict)
    tokens: dict[str, int] = field(default_factory=lambda: {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0})
    unknown_models: set[str] = field(default_factory=set)

    def add(self, model: str, u: Usage) -> None:
        usd, known = price_request(model, u)
        if not known:
            self.unknown_models.add(model)
        self.usd += usd
        self.requests += 1
        self.by_model[model] = self.by_model.get(model, 0.0) + usd
        self.tokens["input"] += u.input
        self.tokens["output"] += u.output
        self.tokens["cache_read"] += u.cache_read
        self.tokens["cache_write"] += u.cache_write_5m + u.cache_write_1h

    def as_dict(self) -> dict:
        return {
            "usd": round(self.usd, 6),
            "requests": self.requests,
            "by_model": {k: round(v, 6) for k, v in sorted(self.by_model.items())},
            "tokens": dict(self.tokens),
            "unknown_models": sorted(self.unknown_models),
        }


def _card(model: str, prompt_tokens: int) -> tuple[float, float, bool]:
    key = None
    for prefix in sorted(PRICES, key=len, reverse=True):
        if model == prefix or model.startswith(prefix + "-") or model.endswith("/" + prefix):
            key = prefix
            break
    if key is None:
        return (*UNKNOWN_MODEL_PRICE, False)
    for limit, inp, out in PRICES[key]:
        if limit is None or prompt_tokens <= limit:
            return inp, out, True
    raise AssertionError("unreachable")


def price_request(model: str, u: Usage) -> tuple[float, bool]:
    inp, out, known = _card(model, u.prompt)
    usd = (
        u.input * inp
        + u.cache_read * inp * 0.1
        + u.cache_write_5m * inp * 1.25
        + u.cache_write_1h * inp * 2.0
        + u.output * out
    ) / 1_000_000
    return usd, known


def usage_from_api(usage: dict) -> Usage:
    cc = usage.get("cache_creation") or {}
    w1h = int(cc.get("ephemeral_1h_input_tokens") or 0)
    w5m_total = int(usage.get("cache_creation_input_tokens") or 0)
    w5m = int(cc.get("ephemeral_5m_input_tokens") or max(0, w5m_total - w1h))
    return Usage(
        input=int(usage.get("input_tokens") or 0),
        output=int(usage.get("output_tokens") or 0),
        cache_read=int(usage.get("cache_read_input_tokens") or 0),
        cache_write_5m=w5m,
        cache_write_1h=w1h,
    )


def claude_code_session_cost(agent_dir: Path) -> CostReport:
    """Sum usage over every assistant message in the Claude Code session JSONLs.

    Claude Code writes one line per content block, repeating the same
    message id and usage; we count each message id once (last line wins,
    because output_tokens grows while streaming).
    """
    report = CostReport()
    by_id: dict[str, tuple[str, dict]] = {}
    anon = 0
    for path in sorted(Path(agent_dir).rglob("*.jsonl")):
        for line in path.read_text(errors="replace").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            msg = event.get("message") if isinstance(event, dict) else None
            if not isinstance(msg, dict) or msg.get("role") != "assistant":
                continue
            usage = msg.get("usage")
            if not isinstance(usage, dict):
                continue
            mid = msg.get("id")
            if not mid:
                anon += 1
                mid = f"anon-{anon}"
            by_id[str(mid)] = (str(msg.get("model") or ""), usage)
    for model, usage in by_id.values():
        if model == "<synthetic>":
            continue
        report.add(model, usage_from_api(usage))
    return report


def claude_code_reported_cost(agent_dir: Path) -> float | None:
    """`total_cost_usd` from Claude Code's stream-json result line, if present."""
    path = Path(agent_dir) / "claude-code.txt"
    if not path.is_file():
        return None
    total = None
    for line in path.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "result" and event.get("total_cost_usd") is not None:
            total = float(event["total_cost_usd"])
    return total


def judge_cost(verifier_dir: Path) -> CostReport:
    """Price the judge calls recorded by patch 0002 in judge-output-*.json."""
    report = CostReport()
    for path in sorted(Path(verifier_dir).glob("judge-output-*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("provider") != "anthropic":
            continue
        u = Usage(input=int(data.get("input_tokens") or 0), output=int(data.get("output_tokens") or 0))
        report.add(str(data.get("model") or ""), u)
    return report


def trial_cost(trial_dir: Path) -> dict:
    trial_dir = Path(trial_dir)
    agent = claude_code_session_cost(trial_dir / "agent")
    reported = claude_code_reported_cost(trial_dir / "agent")
    judge = judge_cost(trial_dir / "verifier")
    booked = max(agent.usd, reported or 0.0) + judge.usd
    return {
        "agent_tokens_usd": round(agent.usd, 6),
        "agent_reported_usd": reported,
        "judge_usd": round(judge.usd, 6),
        "booked_usd": round(booked, 6),
        "agent": agent.as_dict(),
        "judge": judge.as_dict(),
    }
