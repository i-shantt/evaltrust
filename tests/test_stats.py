import math

from evaltrust import stats


def test_wilson_known_value():
    ci = stats.wilson(8, 10)
    assert abs(ci.estimate - 0.8) < 1e-12
    # Reference: Wilson 95% for 8/10 is [0.490, 0.943]
    assert abs(ci.low - 0.4902) < 1e-3
    assert abs(ci.high - 0.9433) < 1e-3


def test_wilson_edges():
    assert stats.wilson(0, 5).low == 0.0
    assert stats.wilson(5, 5).high == 1.0
    assert math.isnan(stats.wilson(0, 0).estimate)


def test_t_quantile_matches_table():
    assert abs(stats.t_quantile(0.975, 4) - 2.776) < 1e-3
    assert abs(stats.t_quantile(0.975, 1) - 12.706) < 1e-2
    assert abs(stats.t_quantile(0.975, 30) - 2.042) < 1e-3


def test_t_mean_ci():
    ci = stats.t_mean_ci([1.0, 2.0, 3.0])
    assert abs(ci.estimate - 2.0) < 1e-12
    half = 4.303 * 1.0 / math.sqrt(3)
    assert abs(ci.high - (2 + half)) < 1e-2


def test_sign_test():
    assert abs(stats.sign_test_p(10, 0) - 2 / 1024) < 1e-12
    assert stats.sign_test_p(5, 5) == 1.0
    assert stats.sign_test_p(0, 0) == 1.0


def test_kappa():
    perfect = [("pass", "pass"), ("fail", "fail")] * 5
    assert stats.cohen_kappa(perfect) == 1.0
    chance = [("pass", "pass"), ("pass", "fail"), ("fail", "pass"), ("fail", "fail")]
    assert abs(stats.cohen_kappa(chance)) < 1e-12


def test_bootstrap_deterministic_and_covers_mean():
    xs = [0.1, 0.5, 0.9, 0.4, 0.6]
    a = stats.bootstrap(xs, stats.mean, reps=2000, seed=3)
    b = stats.bootstrap(xs, stats.mean, reps=2000, seed=3)
    assert a == b
    assert a.low < 0.5 < a.high


def test_mde_scales_with_sqrt_n():
    m1 = stats.mde_two_sample(0.1, 1)
    m4 = stats.mde_two_sample(0.1, 4)
    assert abs(m1 / m4 - 2.0) < 1e-9
    # (1.96 + 0.8416) * 0.1 * sqrt(2)
    assert abs(m1 - 0.3962) < 1e-3


def test_pooled_within_sd_ignores_singletons():
    assert abs(stats.pooled_within_sd([[1.0, 3.0], [5.0]]) - math.sqrt(2)) < 1e-12


def test_holm():
    adj = stats.holm([0.01, 0.04, 0.03])
    assert adj == [0.03, 0.06, 0.06]
