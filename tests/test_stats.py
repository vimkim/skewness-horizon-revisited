"""Unit tests for skewness horizon calculations and the Monte Carlo sampling-noise proof."""

from __future__ import annotations

import numpy as np
from scipy import stats

from skewness_horizon.stats import (
    compute_2017_proportions,
    compute_skewness,
    corrected_horizon_analysis,
    monte_carlo_2017_trap,
    non_overlapping_doubling_series,
)


def test_doubling_series_matches_matlab_logic() -> None:
    rng = np.random.default_rng(7)
    arr = rng.normal(0.0, 0.02, size=50)
    series = non_overlapping_doubling_series(arr, min_n=10, max_k=9, unbiased=False)
    # 50 -> 25 -> 12 (<10 stops at next step): horizons 1, 2, 4
    assert [h for h, _, _ in series] == [1, 2, 4]
    assert [n for _, _, n in series] == [50, 25, 12]
    assert np.isclose(series[0][1], float(stats.skew(arr, bias=True)))
    # 1 doubling -> 25 two-day returns; 2 doublings (drop 25th) -> 12 four-day returns
    arr2 = arr[0::2] + arr[1::2]
    assert np.isclose(series[1][1], float(stats.skew(arr2, bias=True)))
    arr4 = arr2[:24:2] + arr2[1:24:2]
    assert np.isclose(series[2][1], float(stats.skew(arr4, bias=True)))


def test_max_k_9_caps_at_256_days_matching_main_m() -> None:
    rng = np.random.default_rng(11)
    arr = rng.normal(0.0, 0.02, size=15000)
    series_code = non_overlapping_doubling_series(arr, min_n=10, max_k=9, unbiased=False)
    series_paper = non_overlapping_doubling_series(arr, min_n=10, max_k=11, unbiased=False)
    assert series_code[-1][0] == 256
    assert series_paper[-1][0] == 1024


def test_compute_skewness_guards_constant_and_short() -> None:
    assert np.isnan(compute_skewness(np.array([0.01]), unbiased=False))
    assert np.isnan(compute_skewness(np.array([0.01, 0.01, 0.01]), unbiased=True))


def test_monte_carlo_proves_2017_sampling_noise_trap() -> None:
    # Realistic heterogeneous firm history lengths (2 years to 40 years)
    rng = np.random.default_rng(42)
    lengths = rng.integers(500, 10000, size=600).tolist()
    report = monte_carlo_2017_trap(lengths, n_firms=600, rng_seed=2026)

    normal_is1 = report["worlds"]["iid_normal"]["limit_256d"]["is1"]["pct"]
    normal_is4 = report["worlds"]["iid_normal"]["limit_256d"]["is4"]["pct"]
    assert normal_is1 < 50.0
    assert normal_is4 < 50.0


def test_balanced_iid_skewed_cohort_recovers_eriksson_slope() -> None:
    rng = np.random.default_rng(123)
    firms = []
    for _ in range(120):
        # Strongly negatively skewed i.i.d. draws so signal dominates noise up to 64d
        raw = -np.exp(rng.normal(0.0, 0.45, size=5000))
        raw -= raw.mean()
        firms.append(raw * (0.02 / raw.std()))

    res = corrected_horizon_analysis(
        firms,
        horizons=(1, 2, 4, 8, 16, 32, 64),
        min_firm_days=2520,
        min_blocks=10,
        overlap=True,
        return_kind="log",
        bootstrap_iters=50,
    )
    slope = res["log2_decay_slope_1_to_256d"]
    assert slope is not None
    assert -0.65 < slope < -0.35


def test_compute_2017_proportions_counts() -> None:
    # Firm A: shrinking |skew|, Firm B: growing |skew|, Firm C: too short
    firms = [
        [(1, -2.0, 100), (2, -1.0, 50)],
        [(1, 0.5, 100), (2, 1.5, 50)],
        [(1, 0.3, 100)],
    ]
    props = compute_2017_proportions(firms)
    assert props["is1"]["hits"] == 1
    assert props["is1"]["denom"] == 2
    assert props["is1"]["pct"] == 50.0
