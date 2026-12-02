#!/usr/bin/env python3
"""Regenerate patch 0002 (Anthropic judge backend) inside an upstream checkout.

Run from the root of an assistant-ui/coding-agent-evals checkout. This edits
files in place; `git diff` then gives the patch committed under patches/.
It only inserts our code and changes a few existing lines.
"""
from __future__ import annotations

import sys
from pathlib import Path

ANTHROPIC_BLOCK = '''

# --- Anthropic backend (JUDGE_PROVIDER=anthropic) ---------------------------
# Same prompts, same JudgeVerdict schema, same retry/infra-error contract as
# _call_openai. Only the transport differs.
ANTHROPIC_DEFAULT_MODEL = "claude-haiku-5-5"
ANTHROPIC_MAX_TOKENS = 4096  # adaptive thinking shares this budget
_LAST_CALL_META: dict[str, object] = {}

VERDICT_JSON_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "verdict": {
            "type": "string",
            "enum": ["pass", "fail", "insufficient_evidence"],
        },
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "evidence_ids", "reason"],
    "additionalProperties": False,
}


def judge_provider() -> str:
    raw = os.environ.get("JUDGE_PROVIDER", "").strip().lower()
    return raw or "openai"


def _last_call_meta() -> dict[str, object]:
    return dict(_LAST_CALL_META)


def _call_anthropic(system: str, user: str) -> JudgeVerdict:
    import anthropic

    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise JudgeInfraError("ANTHROPIC_API_KEY missing")
    model = (
        os.environ.get("ANTHROPIC_JUDGE_MODEL", "").strip() or ANTHROPIC_DEFAULT_MODEL
    )
    effort = os.environ.get("ANTHROPIC_JUDGE_EFFORT", "").strip() or "low"
    client = anthropic.Anthropic(
        api_key=api_key, timeout=max(JUDGE_TIMEOUT_SEC, 60), max_retries=0
    )
    last_error: Exception | None = None
    for attempt in range(2):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=ANTHROPIC_MAX_TOKENS,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": effort,
                    "format": {"type": "json_schema", "schema": VERDICT_JSON_SCHEMA},
                },
            )
        except anthropic.APITimeoutError as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(1)
                continue
            break
        except anthropic.APIStatusError as exc:
            last_error = exc
            if exc.status_code in RETRY_STATUSES and attempt == 0:
                time.sleep(2)
                continue
            raise JudgeInfraError(f"Anthropic HTTP {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(2)
                continue
            break
        usage = getattr(response, "usage", None)
        _LAST_CALL_META.clear()
        _LAST_CALL_META.update(
            {
                "provider": "anthropic",
                "model": model,
                "effort": effort,
                "stop_reason": response.stop_reason,
                "input_tokens": getattr(usage, "input_tokens", None),
                "output_tokens": getattr(usage, "output_tokens", None),
            }
        )
        if response.stop_reason == "refusal":
            raise JudgeInfraError("judge refused")
        if response.stop_reason == "max_tokens":
            raise JudgeInfraError("judge hit max_tokens before a verdict")
        text = next(
            (block.text for block in response.content if block.type == "text"), ""
        )
        if not text.strip():
            raise JudgeInfraError("judge returned empty structured output")
        try:
            return JudgeVerdict.model_validate_json(text)
        except Exception as exc:  # noqa: BLE001 - pydantic ValidationError
            raise JudgeInfraError(f"unusable verdict: {exc}") from exc
    raise JudgeInfraError(str(last_error) if last_error else "judge call failed")


def _call_judge(system: str, user: str) -> JudgeVerdict:
    provider = judge_provider()
    if provider == "anthropic":
        return _call_anthropic(system, user)
    if provider == "openai":
        _LAST_CALL_META.clear()
        _LAST_CALL_META.update({"provider": "openai"})
        return _call_openai(system, user)
    raise JudgeInfraError(f"unknown JUDGE_PROVIDER {provider!r}")
'''


def edit_judge(path: Path) -> None:
    s = path.read_text()
    old_doc = '"""Four individual OpenAI judge calls on one compact transcript."""'
    assert old_doc in s, path
    s = s.replace(
        old_doc,
        '"""Four individual judge calls (OpenAI or Anthropic) on one compact transcript."""',
    )
    anchor = "\n\ndef run_judges("
    assert anchor in s and "_call_anthropic" not in s, path
    s = s.replace(anchor, ANTHROPIC_BLOCK + anchor, 1)
    old_call = "verdict = _call_openai(system, user)"
    assert s.count(old_call) == 1, path
    s = s.replace(old_call, "verdict = _call_judge(system, user)")
    old_payload = '        payload["check_id"] = check_id\n'
    assert s.count(old_payload) == 1, path
    s = s.replace(old_payload, old_payload + "        payload.update(_last_call_meta())\n")
    path.write_text(s)


def edit_toml(path: Path) -> None:
    s = path.read_text()
    old = 'OPENAI_API_KEY = "${OPENAI_API_KEY}"\n'
    assert old in s, path
    s = s.replace(
        old,
        'OPENAI_API_KEY = "${OPENAI_API_KEY:-}"\n'
        "# Judge backend: openai (default) or anthropic. See judge/run.py.\n"
        'JUDGE_PROVIDER = "${JUDGE_PROVIDER:-openai}"\n'
        'ANTHROPIC_API_KEY = "${ANTHROPIC_API_KEY:-}"\n'
        'ANTHROPIC_JUDGE_MODEL = "${ANTHROPIC_JUDGE_MODEL:-claude-haiku-5-5}"\n',
    )
    path.write_text(s)


def edit_test_sh(path: Path) -> None:
    s = path.read_text()
    old = "pip3 install --quiet --disable-pip-version-check openai pydantic \\"
    assert s.count(old) == 1, path
    s = s.replace(
        old, "pip3 install --quiet --disable-pip-version-check openai anthropic pydantic \\"
    )
    path.write_text(s)


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    tasks = sorted(p for p in (root / "tasks").iterdir() if (p / "task.toml").is_file())
    for task in tasks:
        edit_judge(task / "tests" / "judge" / "run.py")
        edit_toml(task / "task.toml")
        edit_test_sh(task / "tests" / "test.sh")
    print(f"edited {len(tasks)} tasks")


if __name__ == "__main__":
    main()
