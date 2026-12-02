import random

from evaltrust import gate


def _trials(cell_values):
    return [{"cell": c, "reward": v} for c, vs in cell_values.items() for v in vs]


def test_no_fire_on_identical_runs():
    vals = {f"c{i}": [0.5, 0.6, 0.55] for i in range(5)}
    res = gate.gate(_trials(vals), _trials(vals), per_check=False)
    assert res["mean_diff"] == 0
    assert not res["fires"]


def test_fires_on_large_consistent_drop():
    base = {f"c{i}": [0.80, 0.82, 0.78, 0.81, 0.79] for i in range(6)}
    cand = {f"c{i}": [0.50, 0.52, 0.48, 0.51, 0.49] for i in range(6)}
    res = gate.gate(_trials(base), _trials(cand), per_check=False)
    assert res["fires"]
    assert res["mean_diff"] < -0.25
    assert all(r.get("flag") for r in res["per_cell"])


def test_per_cell_flag_fires_at_two_trials_per_side():
    # The documented minimum: df >= 4 for the pooled SD, i.e. 2 vs 2 in 2 cells.
    # One cell drops by 0.3 with every trial below every baseline trial.
    base = {"c0": [0.60, 0.66], "c1": [0.60, 0.66]}
    cand = {"c0": [0.30, 0.36], "c1": [0.61, 0.65]}
    res = gate.gate(_trials(base), _trials(cand), per_check=False)
    assert res["per_cell_df"] == 4
    assert {r["cell"]: r.get("flag") for r in res["per_cell"]} == {"c0": True, "c1": False}
    # the same with 9 cells
    base = {f"c{i}": [0.60, 0.66] for i in range(9)}
    cand = {f"c{i}": [0.61, 0.65] for i in range(9)}
    cand["c0"] = [0.30, 0.36]
    res = gate.gate(_trials(base), _trials(cand), per_check=False)
    assert [r["cell"] for r in res["per_cell"] if r.get("flag")] == ["c0"]


def test_per_cell_flags_unavailable_without_replicates():
    base = {f"c{i}": [0.8] for i in range(9)}
    cand = {f"c{i}": [0.2] for i in range(9)}
    res = gate.gate(_trials(base), _trials(cand), per_check=False)
    assert res["fires"]  # the gate itself works at n = 1
    assert res["per_cell_df"] == 0
    assert not any("p" in r for r in res["per_cell"])


def test_per_cell_permutation_floor_is_why_the_t_test_is_used():
    # 3 vs 3 with perfect separation: the exact permutation p is 1/20 = alpha, so a
    # permutation-based per-cell flag (p_holm < alpha) could never fire at this n.
    _, p, _ = gate.stratified_permutation({"c": [0.8, 0.81, 0.82]}, {"c": [0.2, 0.21, 0.22]})
    assert abs(p - 1 / 20) < 1e-12
    base = {f"c{i}": [0.80, 0.82, 0.78] for i in range(9)}
    cand = {f"c{i}": [0.80, 0.82, 0.78] for i in range(9)}
    cand["c0"] = [0.50, 0.52, 0.48]
    res = gate.gate(_trials(base), _trials(cand), per_check=False)
    assert [r["cell"] for r in res["per_cell"] if r.get("flag")] == ["c0"]


def test_per_check_flag_fires_at_one_trial_per_cell():
    # n = 1 per side over 9 cells: one check breaks everywhere (min p = 1/512).
    # Plain Holm over 30 checks would give 30/512 = 0.059 and never flag; checks
    # that cannot reach significance are left out of the family (Tarone).
    base, cand = [], []
    for i in range(9):
        checks = {f"X-{j:02d}": True for j in range(29)}
        base.append({"cell": f"c{i}", "reward": 0.8, "checks": {**checks, "BR-01": True}})
        cand.append({"cell": f"c{i}", "reward": 0.7, "checks": {**checks, "BR-01": False}})
    cand[0]["checks"]["X-03"] = False  # noise in one cell: min p 1/2, not testable
    res = gate.gate(base, cand, draws=2000)
    rows = {r["check"]: r for r in res["per_check"]}
    assert rows["BR-01"]["flag"] and abs(rows["BR-01"]["p"] - 1 / 512) < 1e-12
    assert not rows["X-03"]["testable"] and not rows["X-03"]["flag"]


def test_per_check_needs_five_broken_cells_at_n1():
    def run(k):
        base = [{"cell": f"c{i}", "reward": 0.8, "checks": {"BR-01": True}} for i in range(9)]
        cand = [{"cell": f"c{i}", "reward": 0.8, "checks": {"BR-01": i >= k}} for i in range(9)]
        return gate.gate(base, cand, draws=2000)["per_check"][0]["flag"]
    assert not run(4)  # min p 1/16 > 0.05
    assert run(5)      # 1/32 < 0.05


def test_requires_practical_size():
    base = {f"c{i}": [0.800, 0.801, 0.799, 0.800] for i in range(8)}
    cand = {f"c{i}": [0.790, 0.791, 0.789, 0.790] for i in range(8)}
    res = gate.gate(_trials(base), _trials(cand), per_check=False)
    assert res["p_one_sided"] < 0.05
    assert not res["fires"]  # -0.01 is below the 0.03 practical threshold


def test_single_run_per_cell_uses_exact_permutation():
    base = {f"c{i}": [0.9] for i in range(4)}
    cand = {f"c{i}": [0.3] for i in range(4)}
    d, p, cells = gate.stratified_permutation(
        {k: v for k, v in base.items()}, {k: v for k, v in cand.items()}
    )
    assert len(cells) == 4
    # Only the all-swapped-the-other-way assignment is as extreme: p = 1/16
    assert abs(p - 1 / 16) < 1e-12


def test_aa_false_alarm_rate_is_controlled():
    rng = random.Random(0)
    fires = 0
    sims = 200
    for s in range(sims):
        base = {f"c{i}": [rng.gauss(0.6, 0.15) for _ in range(3)] for i in range(9)}
        cand = {f"c{i}": [rng.gauss(0.6, 0.15) for _ in range(3)] for i in range(9)}
        fires += gate.gate(_trials(base), _trials(cand), draws=1000, seed=s, per_check=False)["fires"]
    assert fires / sims <= 0.08


def test_per_check_flags_a_check_that_starts_failing():
    base, cand = [], []
    for i in range(6):
        for _ in range(3):
            base.append({"cell": f"c{i}", "reward": 0.8, "checks": {"BR-01": True, "CQ-G-01": True}})
            cand.append({"cell": f"c{i}", "reward": 0.6, "checks": {"BR-01": False, "CQ-G-01": True}})
    res = gate.gate(base, cand, draws=2000)
    flagged = {r["check"] for r in res["per_check"] if r["flag"]}
    assert flagged == {"BR-01"}


def test_load_trials_from_latest_json(tmp_path):
    p = tmp_path / "latest.json"
    p.write_text(
        '{"trials": [{"caseId": "g1", "harness": "claude-code", "model": "m", "surface": "none", "mode": "low", "reward": 0.5}]}'
    )
    ts = gate.load_trials(p)
    assert ts[0]["cell"] == "g1/claude-code/m/none/low"


def test_cli_exit_code(tmp_path):
    import json

    b = tmp_path / "b.json"
    c = tmp_path / "c.json"
    b.write_text(json.dumps(_trials({f"c{i}": [0.9, 0.9, 0.9] for i in range(5)})))
    c.write_text(json.dumps(_trials({f"c{i}": [0.2, 0.2, 0.2] for i in range(5)})))
    assert gate.main(["--baseline", str(b), "--candidate", str(c), "--draws", "2000"]) == 2
    assert gate.main(["--baseline", str(b), "--candidate", str(b), "--draws", "2000"]) == 0
