"""Small, dependency-free statistics used across evaltrust.

Everything here is pure Python on purpose: the harness this complements runs
its graders inside slim containers, and CI for this repo has no API keys and no
scientific stack. Sample sizes are tens to hundreds, so speed is not an issue.
"""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

Z95 = 1.959963984540054


@dataclass(frozen=True)
class Interval:
    estimate: float
    low: float
    high: float
    n: int

    def fmt(self, digits: int = 3) -> str:
        return f"{self.estimate:.{digits}f} [{self.low:.{digits}f}, {self.high:.{digits}f}] (n={self.n})"

    def as_dict(self) -> dict:
        return {"estimate": self.estimate, "low": self.low, "high": self.high, "n": self.n}


def wilson(successes: int, n: int, z: float = Z95) -> Interval:
    """Wilson score interval for a binomial proportion."""
    if n <= 0:
        return Interval(float("nan"), 0.0, 1.0, 0)
    if not 0 <= successes <= n:
        raise ValueError("successes must be in [0, n]")
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return Interval(p, max(0.0, centre - half), min(1.0, centre + half), n)


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return float("nan")
    k = (len(sorted_vals) - 1) * q
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return sorted_vals[int(k)]
    return sorted_vals[lo] * (hi - k) + sorted_vals[hi] * (k - lo)


def bootstrap(
    data: Sequence,
    stat: Callable[[Sequence], float],
    *,
    reps: int = 10_000,
    seed: int = 0,
    alpha: float = 0.05,
) -> Interval:
    """Percentile bootstrap over the items of ``data``."""
    data = list(data)
    n = len(data)
    if n == 0:
        return Interval(float("nan"), float("nan"), float("nan"), 0)
    rng = random.Random(seed)
    est = stat(data)
    draws = []
    for _ in range(reps):
        sample = [data[rng.randrange(n)] for _ in range(n)]
        draws.append(stat(sample))
    draws.sort()
    return Interval(est, _percentile(draws, alpha / 2), _percentile(draws, 1 - alpha / 2), n)


def mean(xs: Iterable[float]) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def mean_ci(xs: Sequence[float], *, reps: int = 10_000, seed: int = 0) -> Interval:
    """Bootstrap CI for a mean. With n<2 the interval is undefined (nan)."""
    xs = list(xs)
    if len(xs) < 2:
        m = mean(xs)
        return Interval(m, float("nan"), float("nan"), len(xs))
    return bootstrap(xs, mean, reps=reps, seed=seed)


def t_mean_ci(xs: Sequence[float]) -> Interval:
    """Student-t CI for a mean (used next to the bootstrap as a sanity check)."""
    xs = list(xs)
    n = len(xs)
    if n < 2:
        m = mean(xs)
        return Interval(m, float("nan"), float("nan"), n)
    m = mean(xs)
    se = statistics.stdev(xs) / math.sqrt(n)
    t = t_quantile(0.975, n - 1)
    return Interval(m, m - t * se, m + t * se, n)


def t_quantile(p: float, df: int) -> float:
    """Inverse Student-t CDF by bisection on the regularized incomplete beta."""
    if df <= 0:
        raise ValueError("df must be positive")
    lo, hi = -50.0, 50.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def t_cdf(t: float, df: int) -> float:
    x = df / (df + t * t)
    ib = _betainc(df / 2, 0.5, x)
    return 1 - 0.5 * ib if t >= 0 else 0.5 * ib


def _betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a, b) via a continued fraction."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1 - x))
    if x < (a + 1) / (a + b + 2):
        return front * _betacf(a, b, x) / a
    return 1 - front * _betacf(b, a, 1 - x) / b


def _betacf(a: float, b: float, x: float) -> float:
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-12:
            break
    return h


def sign_test_p(wins: int, losses: int) -> float:
    """Two-sided exact sign test p-value (ties dropped)."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / 2**n
    return min(1.0, 2 * tail)


def paired_bootstrap(
    a: Sequence[float], b: Sequence[float], *, reps: int = 10_000, seed: int = 0
) -> Interval:
    """CI for mean(b - a) with pairs resampled together."""
    if len(a) != len(b):
        raise ValueError("paired inputs must have equal length")
    diffs = [y - x for x, y in zip(a, b)]
    return bootstrap(diffs, mean, reps=reps, seed=seed)


def cohen_kappa(pairs: Sequence[tuple[str, str]]) -> float:
    """Cohen's kappa for two raters over categorical labels."""
    n = len(pairs)
    if n == 0:
        return float("nan")
    cats = sorted({x for p in pairs for x in p})
    po = sum(1 for x, y in pairs if x == y) / n
    pe = 0.0
    for c in cats:
        pa = sum(1 for x, _ in pairs if x == c) / n
        pb = sum(1 for _, y in pairs if y == c) / n
        pe += pa * pb
    if pe >= 1:
        return 1.0 if po == 1 else float("nan")
    return (po - pe) / (1 - pe)


def kappa_ci(pairs: Sequence[tuple[str, str]], *, reps: int = 5_000, seed: int = 0) -> Interval:
    def stat(sample: Sequence[tuple[str, str]]) -> float:
        k = cohen_kappa(sample)
        return 1.0 if math.isnan(k) else k

    return bootstrap(list(pairs), stat, reps=reps, seed=seed)


def mde_two_sample(sd: float, n_per_arm: int, *, alpha: float = 0.05, power: float = 0.8) -> float:
    """Smallest true difference in means detectable between two arms of n
    independent trials each, for a two-sided z-test (normal approximation)."""
    if n_per_arm <= 0:
        return float("inf")
    z_a = _norm_ppf(1 - alpha / 2)
    z_b = _norm_ppf(power)
    return (z_a + z_b) * sd * math.sqrt(2 / n_per_arm)


def _norm_ppf(p: float) -> float:
    lo, hi = -10.0, 10.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if 0.5 * (1 + math.erf(mid / math.sqrt(2))) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def pooled_within_sd(groups: Sequence[Sequence[float]]) -> float:
    """Pooled within-group SD (groups with <2 values are ignored)."""
    num = 0.0
    dof = 0
    for g in groups:
        g = list(g)
        if len(g) < 2:
            continue
        m = mean(g)
        num += sum((x - m) ** 2 for x in g)
        dof += len(g) - 1
    if dof == 0:
        return float("nan")
    return math.sqrt(num / dof)


def holm(pvals: Sequence[float]) -> list[float]:
    """Holm-Bonferroni adjusted p-values, same order as input."""
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        val = min(1.0, (m - rank) * pvals[i])
        running = max(running, val)
        adj[i] = running
    return adj
