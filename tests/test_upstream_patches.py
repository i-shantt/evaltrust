"""Offline checks of the patches against a patched upstream checkout.

Set UPSTREAM_DIR to a checkout prepared by scripts/setup_upstream.sh. CI does
this (it clones the public repo; no API keys are used). Skipped otherwise.
Nothing here calls a model: the Anthropic SDK is replaced by a stub.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
import types
from pathlib import Path

import pytest

UPSTREAM = os.environ.get("UPSTREAM_DIR")
pytestmark = pytest.mark.skipif(not UPSTREAM, reason="UPSTREAM_DIR not set")
REPO = Path(__file__).resolve().parents[1]


def _fresh_import(path: Path, name: str, extra_paths: list[Path]):
    for mod in ("lib", "lib.transcript", "lib.workspace", "checks", "test_workflow", "schema", name):
        sys.modules.pop(mod, None)
    sys.path[:0] = [str(p) for p in extra_paths]
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        del sys.path[: len(extra_paths)]


@pytest.fixture()
def upstream() -> Path:
    return Path(UPSTREAM)


# ------------------------------------------------------------------ run.py --

def test_run_py_defaults_unchanged_and_flags_emitted(upstream):
    run = _fresh_import(upstream / "scripts" / "run.py", "et_run", [])
    catalog = run.load_catalog()
    cases = run.resolve_cases(catalog, ["g1"])
    agents = run.apply_mode(run.resolve_agents(catalog, ["claude-code"]), "low")
    default = run.emit_job(
        catalog=catalog, cases=cases, agents=agents, oracle=False, surface="mcp",
        mode="low", env_type="docker", env_kwargs={}, concurrent=1,
    )
    assert "n_attempts: 1\n" in default
    assert "kwargs:" not in default and "JUDGE_PROVIDER" not in default
    assert "override_memory_mb" not in default
    flagged = run.emit_job(
        catalog=catalog, cases=cases, agents=agents, oracle=False, surface="skills",
        mode="low", env_type="docker", env_kwargs={}, concurrent=1, attempts=5,
        agent_kwargs={"max_budget_usd": "0.60"}, judge="anthropic", override_memory_mb=6144,
    )
    assert "n_attempts: 5" in flagged
    assert "max_budget_usd" in flagged
    assert 'JUDGE_PROVIDER: "anthropic"' in flagged
    assert "override_memory_mb: 6144" in flagged


# ------------------------------------------------------------- judge stub --

class _Block:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _Usage:
    input_tokens = 1234
    output_tokens = 56


class _Resp:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [_Block(text)]
        self.stop_reason = stop_reason
        self.usage = _Usage()


def _stub_anthropic(responses, calls):
    mod = types.ModuleType("anthropic")

    class APIStatusError(Exception):
        def __init__(self, status_code=500):
            self.status_code = status_code

    class APITimeoutError(Exception):
        pass

    class APIConnectionError(Exception):
        pass

    class _Messages:
        def create(self, **kwargs):
            calls.append(kwargs)
            r = responses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

    class Anthropic:
        def __init__(self, **kwargs):
            self.messages = _Messages()

    mod.Anthropic = Anthropic
    mod.APIStatusError = APIStatusError
    mod.APITimeoutError = APITimeoutError
    mod.APIConnectionError = APIConnectionError
    return mod


@pytest.fixture()
def judge(upstream, monkeypatch):
    pytest.importorskip("pydantic")
    tests_dir = upstream / "tasks" / "pb-1" / "tests"
    module = _fresh_import(tests_dir / "judge" / "run.py", "et_judge_run", [tests_dir, tests_dir / "judge"])
    monkeypatch.setenv("JUDGE_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setattr(module.time, "sleep", lambda s: None)
    return module


def test_anthropic_backend_parses_verdict(judge, monkeypatch):
    calls = []
    ok = json.dumps({"verdict": "fail", "evidence_ids": ["evt-3"], "reason": "build failed"})
    monkeypatch.setitem(sys.modules, "anthropic", _stub_anthropic([_Resp(ok)], calls))
    v = judge._call_judge("sys", "user")
    assert v.verdict == "fail" and v.evidence_ids == ["evt-3"]
    req = calls[0]
    assert req["model"] == "claude-haiku-5-5"
    assert req["output_config"]["format"]["type"] == "json_schema"
    assert req["output_config"]["effort"] == "low"
    meta = judge._last_call_meta()
    assert meta["provider"] == "anthropic" and meta["input_tokens"] == 1234


def test_anthropic_backend_infra_errors(judge, monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", _stub_anthropic([_Resp("{}", "max_tokens")], []))
    with pytest.raises(judge.JudgeInfraError):
        judge._call_judge("s", "u")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_anthropic([_Resp("", "refusal")], []))
    with pytest.raises(judge.JudgeInfraError):
        judge._call_judge("s", "u")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_anthropic([_Resp('{"verdict": "maybe"}')], []))
    with pytest.raises(judge.JudgeInfraError):
        judge._call_judge("s", "u")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(judge.JudgeInfraError, match="ANTHROPIC_API_KEY missing"):
        judge._call_judge("s", "u")


def test_anthropic_backend_retries_once_on_5xx(judge, monkeypatch):
    calls = []
    responses = []
    stub = _stub_anthropic(responses, calls)
    ok = json.dumps({"verdict": "pass", "evidence_ids": [], "reason": "ok"})
    responses += [stub.APIStatusError(503), _Resp(ok)]
    monkeypatch.setitem(sys.modules, "anthropic", stub)
    assert judge._call_judge("s", "u").verdict == "pass"
    assert len(calls) == 2


def test_default_provider_is_still_openai(judge, monkeypatch):
    monkeypatch.delenv("JUDGE_PROVIDER")
    assert judge.judge_provider() == "openai"


def test_run_judges_end_to_end_with_stub(judge, monkeypatch, tmp_path, upstream):
    ok = json.dumps({"verdict": "pass", "evidence_ids": ["evt-1"], "reason": "fine"})
    monkeypatch.setitem(sys.modules, "anthropic", _stub_anthropic([_Resp(ok) for _ in range(4)], []))
    fixture = upstream / "tasks" / "pb-1" / "tests" / "fixtures" / "phase-b-trajectory.json"
    gates = tmp_path / "gates.json"
    judge.run_judges(fixture, upstream / "tasks" / "pb-1" / "instruction.md", tmp_path, gates)
    data = json.loads(gates.read_text())
    assert set(data) <= set(judge.CHECK_IDS)
    assert all(row["status"] in {"passed", "skipped"} for row in data.values())
    outs = list(tmp_path.glob("judge-output-*.json"))
    assert outs
    judged = [json.loads(p.read_text()) for p in outs if json.loads(p.read_text()).get("verdict") == "pass"]
    assert all(j["provider"] == "anthropic" for j in judged)


def test_all_tasks_share_the_patched_judge(upstream):
    texts = {p.read_text() for p in (upstream / "tasks").glob("*/tests/judge/run.py")}
    assert len(texts) == 1 and "_call_anthropic" in texts.pop()
    for toml in (upstream / "tasks").glob("*/task.toml"):
        t = toml.read_text()
        assert 'JUDGE_PROVIDER = "${JUDGE_PROVIDER:-openai}"' in t
        assert 'OPENAI_API_KEY = "${OPENAI_API_KEY:-}"' in t


# ---------------------------------------------------------------- ingest --

def _fake_trial(job: Path, name: str, model: str, reward: float, checks: dict[str, bool]):
    t = job / name
    (t / "verifier").mkdir(parents=True)
    (t / "agent").mkdir()
    (t / "result.json").write_text(json.dumps({
        "task_id": {"path": "tasks/pb-1"},
        "config": {"agent": {"name": "claude-code", "model_name": model},
                   "environment": {"env": {"PB1_SURFACE": "skills", "PB1_MODE": "low"}}},
        "verifier_result": {"rewards": {"reward": reward}},
        "finished_at": f"2026-12-02T00:00:0{name[-1]}Z",
        "agent_result": {"cost_usd": 0.03},
    }))
    (t / "verifier" / "checks.json").write_text(json.dumps(
        {"checks": [{"name": k, "passed": v} for k, v in checks.items()]}))
    (t / "verifier" / "reward.txt").write_text(f"{reward:.4f}\n")


def test_ingest_keeps_all_trials_and_cis(upstream, tmp_path):
    ingest = _fresh_import(upstream / "scripts" / "ingest.py", "et_ingest", [])
    job = tmp_path / "jobs" / "2026-12-02__00-00-00"
    for i, r in enumerate([0.5, 0.7, 0.6], start=1):
        _fake_trial(job, f"pb-1__t{i}", "anthropic/claude-haiku-5-5", r, {"AR-01": True, "BR-06": i != 2})
    report = ingest.build_report(
        catalog=ingest.load_catalog(upstream / "catalog.yaml"), tasks_dir=upstream / "tasks",
        jobs_dirs=[tmp_path / "jobs"], existing=None, include_jobs=None,
    )
    assert len(report["trials"]) == 3
    assert report["runs"] == []  # off-catalog model never replaces a catalog cell
    (cell,) = report["cells"]
    assert cell["n"] == 3 and abs(cell["mean"] - 0.6) < 1e-9
    lo, hi = cell["ci95"]
    assert lo < 0.6 < hi
    assert cell["checkPass"]["BR-06"] == {"passed": 2, "n": 3}
    # merging the report into itself must not duplicate trials
    again = ingest.build_report(
        catalog=ingest.load_catalog(upstream / "catalog.yaml"), tasks_dir=upstream / "tasks",
        jobs_dirs=[tmp_path / "jobs"], existing=report, include_jobs=None,
    )
    assert len(again["trials"]) == 3


def test_regress_script_is_gate_module(upstream):
    assert (upstream / "scripts" / "regress.py").read_text() == (REPO / "evaltrust" / "gate.py").read_text()


# ------------------------------------------------------------ scoring fix --

def test_conditional_na_skips_are_not_scored_as_failures(upstream, tmp_path):
    tests_dir = upstream / "tasks" / "pb-1" / "tests"
    report = _fresh_import(tests_dir / "report.py", "et_report", [tests_dir])
    checks = [
        {"name": "CQ-G-01", "passed": True},
        {"name": "CQ-P-06", "passed": False, "status": "skipped", "notes": "no AssistantCloud in source"},
        {"name": "CQ-G-04", "passed": False, "status": "skipped", "notes": "Cloud-only provider; no @ai-sdk/* required"},
        {"name": "WF-S-02", "passed": False, "status": "skipped", "notes": "skipped because WF-S-01 failed"},
    ]
    reward = tmp_path / "reward.txt"
    report.write_results(tmp_path / "checks.json", reward, checks)
    # CQ-G-01 passes (1), the cascade skip still counts as a failure (1): 1/2.
    assert reward.read_text().strip() == "0.5000"


def test_pb1_cq_g_03_accepts_either_ai_sdk_package(upstream, tmp_path):
    tests_dir = upstream / "tasks" / "pb-1" / "tests"
    code = _fresh_import(tests_dir / "test_code.py", "et_code", [tests_dir])
    for pkg in ("@assistant-ui/ai-sdk", "@assistant-ui/react-ai-sdk"):
        (tmp_path / "package.json").write_text(json.dumps({"dependencies": {pkg: "latest", "ai": "^7"}}))
        code.test_cq_g_03_ai_sdk_packages(tmp_path)
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"ai": "^7"}}))
    with pytest.raises(AssertionError):
        code.test_cq_g_03_ai_sdk_packages(tmp_path)


def test_g5_verifier_starts_next_before_eve_sidecar(upstream):
    import subprocess

    sh = upstream / "tasks" / "g5-eve" / "tests" / "test.sh"
    subprocess.run(["bash", "-n", str(sh)], check=True)
    text = sh.read_text()
    main = text[text.index("# `next start` with withEve() starts the built eve server"):]
    assert main.index("npx --yes next start") < main.index("start_eve_sidecar")
    assert "eve_health_via_next 30" in main


def test_pb1_br06_waits_for_run_outcome_not_stop_button(upstream):
    text = (upstream / "tasks" / "pb-1" / "tests" / "test_browser.py").read_text()
    br06 = text[text.index("def test_br_06"):]
    code = "\n".join(line for line in br06.split("page.reload()")[0].splitlines() if not line.strip().startswith("#"))
    assert 'name="Stop generating"' not in code
    assert ".aui-message-error-message" in br06 and "page.reload()" in br06


def test_next_route_announcer_not_counted_as_alert(upstream):
    for case in ("g3-editable-page", "g5-eve", "g6-mastra"):
        text = (upstream / "tasks" / case / "tests" / "test_browser.py").read_text()
        assert 'get_by_role("alert")' not in text, case
        assert "NON_ANNOUNCER_ALERT = '[role=\"alert\"]:not(#__next-route-announcer__)'" in text, case
        assert "page.locator(NON_ANNOUNCER_ALERT)" in text, case
    # g8 is a Vite app: no route announcer, left as upstream wrote it.
    assert 'get_by_role("alert")' in (upstream / "tasks" / "g8-vite" / "tests" / "test_browser.py").read_text()


def test_composer_locator_accepts_composer_primitive_labels(upstream):
    import re

    names_ok = ["Message input", "Send a message...", "Send a message…", "Type a message…",
                "Write a message...", "Ask anything...", "Message the assistant…"]
    names_bad = ["First name", "Email", "Search", "Add a task"]
    for case in ("pb-1", "pb-2", "g3-editable-page", "g4-mcp-apps", "g5-eve", "g6-mastra",
                 "g7-langgraph", "g8-vite", "g10-chatgpt-shell", "g11-claude-shell"):
        text = (upstream / "tasks" / case / "tests" / "test_browser.py").read_text()
        ns: dict = {}
        consts = "\n".join(l for l in text.splitlines() if l.startswith(("COMPOSER_NAME =", "SEND_NAME =")))
        exec("import re\n" + consts, ns)
        assert all(ns["COMPOSER_NAME"].search(n) for n in names_ok), case
        assert not any(ns["COMPOSER_NAME"].search(n) for n in names_bad), case
        assert ns["SEND_NAME"].search("Send") and ns["SEND_NAME"].search("Send message"), case
        assert not ns["SEND_NAME"].search("Stop generating") and not ns["SEND_NAME"].search("Resend code"), case
        assert 'page.get_by_role("textbox", name=COMPOSER_NAME)' in text, case
        assert 'page.get_by_role("button", name=SEND_NAME)' in text, case
        assert re.search(r'name="Message input"', text), case  # the default labels still match first
