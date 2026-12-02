from evaltrust.killmatrix import analyse, matrix_markdown


def _gold(v, checks):
    return {"case": "g1", "variant": v, "applicable": True, "checks": checks, "reward": 1.0}


def test_usable_checks_kill_and_unscoreable():
    gold = {"AR-04": "pass", "BR-05": "pass", "BR-06": "fail", "CQ-P-05": "pass"}
    recs = {
        "g1": {
            "gold-1": _gold("gold-1", gold),
            "gold-2": _gold("gold-2", {**gold, "CQ-P-05": "fail"}),  # unstable -> unusable
            "gold-3": _gold("gold-3", gold),
            "killed": {"case": "g1", "variant": "killed", "applicable": True, "expect_fail": ["BR-05"],
                       "checks": {**gold, "BR-05": "fail", "AR-04": "fail"}, "reward": 0.5},
            "survivor": {"case": "g1", "variant": "survivor", "applicable": True, "expect_fail": ["AR-04"],
                         "checks": dict(gold), "reward": 1.0},
            "unscoreable": {"case": "g1", "variant": "unscoreable", "applicable": True, "expect_fail": ["BR-06"],
                            "checks": {**gold, "AR-04": "fail"}, "reward": 0.5},
            "na": {"case": "g1", "variant": "na", "applicable": False, "expect_fail": ["AR-04"]},
        },
        "g11": {"_case_error": {"case": "g11", "variant": "_case_error", "error": "solve.sh failed"}},
    }
    res = analyse(recs)
    case = res["cases"][0]
    assert case["usable_checks"] == ["AR-04", "BR-05"]
    assert case["checks_unstable_across_gold"] == ["CQ-P-05"]
    assert res["cases"][1]["error"] == "solve.sh failed"
    s = res["summary"]
    assert s["applicable_completed"] == 2 and s["killed"] == 1
    assert s["survivors"] == ["g1/survivor"]
    assert s["unscoreable"] == ["g1/unscoreable"]
    assert s["not_applicable"] == 1
    killed = next(m for m in res["mutants"] if m["mutant"] == "killed")
    assert killed["collateral"] == ["AR-04"] and killed["expected_and_failed"] == ["BR-05"]
    sens = {r["check"]: (r["killed"], r["expected"]) for r in res["check_sensitivity"]}
    assert sens == {"BR-05": (1, 1), "AR-04": (0, 1)}
    md = matrix_markdown(res)
    assert "unscoreable" in md and "**no**" in md and "not applicable" in md
