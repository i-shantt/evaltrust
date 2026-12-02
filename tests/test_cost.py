import json

from evaltrust import cost


def test_haiku_tiers():
    small = cost.Usage(input=1_000_000)
    usd, known = cost.price_request("claude-haiku-5-5", small)
    assert known
    # prompt > 100K -> high card for the whole request
    assert abs(usd - 0.50) < 1e-9
    usd, _ = cost.price_request("claude-haiku-5-5", cost.Usage(input=50_000, output=1_000_000))
    assert abs(usd - (0.005 + 0.50)) < 1e-9


def test_cache_multipliers():
    u = cost.Usage(cache_read=10_000, cache_write_5m=10_000, cache_write_1h=10_000, input=10_000)
    usd, _ = cost.price_request("claude-haiku-5-5", u)
    expected = (10_000 * 0.10 * (1 + 0.1 + 1.25 + 2.0)) / 1e6
    assert abs(usd - expected) < 1e-12


def test_unknown_model_booked_high():
    usd, known = cost.price_request("some-new-model", cost.Usage(input=1_000_000))
    assert not known and usd == 5.0


def test_session_dedupes_message_ids(tmp_path):
    d = tmp_path / "agent" / "sessions" / "projects" / "x"
    d.mkdir(parents=True)
    msg = {"role": "assistant", "id": "m1", "model": "claude-haiku-5-5",
           "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}
    final = dict(msg, usage=dict(msg["usage"], output_tokens=100))
    lines = [json.dumps({"message": msg}), json.dumps({"message": final}),
             json.dumps({"message": {"role": "user", "content": "x"}})]
    (d / "s.jsonl").write_text("\n".join(lines))
    rep = cost.claude_code_session_cost(tmp_path / "agent")
    assert rep.requests == 1
    assert rep.tokens["output"] == 100


def test_judge_cost_reads_patch_fields(tmp_path):
    v = tmp_path / "verifier"
    v.mkdir()
    (v / "judge-output-WF-T-01.json").write_text(json.dumps(
        {"provider": "anthropic", "model": "claude-haiku-5-5", "input_tokens": 40_000, "output_tokens": 200}))
    (v / "judge-output-WF-E-01.json").write_text(json.dumps({"verdict": "skipped"}))
    rep = cost.judge_cost(v)
    assert rep.requests == 1
    assert abs(rep.usd - (40_000 * 0.10 + 200 * 0.50) / 1e6) < 1e-12
