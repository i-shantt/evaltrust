from evaltrust.reverify import product_reward


def test_product_reward_weights_and_skips():
    checks = {"CQ-G-01": "pass", "CQ-P-06": "skipped", "AR-01": "pass", "BR-01": "fail", "WF-D-01": "fail"}
    # CQ 1 (pass) + AR 2 (pass) + BR 2 (fail); WF and skipped excluded
    assert product_reward(checks) == 3 / 5


def test_product_reward_empty():
    assert product_reward(None) is None
    assert product_reward({"WF-D-01": "pass"}) is None
