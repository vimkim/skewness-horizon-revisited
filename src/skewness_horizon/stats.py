"""Statistical core for horizon-scaling skewness tests and Monte Carlo trap verification."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import stats


def compute_skewness(values: np.ndarray, *, unbiased: bool) -> float:
    """Compute sample skewness using MATLAB default biased (flag=1) or unbiased G1."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    n = arr.size
    min_len = 3 if unbiased else 2
    if n < min_len or np.all(arr == arr[0]):
        return float("nan")
    diff = arr - float(arr.mean())
    m2 = float(np.dot(diff, diff)) / n
    if not np.isfinite(m2) or m2 <= 0.0:
        return float("nan")
    m3 = float(np.dot(diff * diff, diff)) / n
    g1 = m3 / (m2**1.5)
    if unbiased:
        g1 *= float(np.sqrt(n * (n - 1)) / (n - 2))
    return float(g1) if np.isfinite(g1) else float("nan")


def non_overlapping_doubling_series(
    log_ret: np.ndarray,
    *,
    min_n: int = 10,
    max_k: int = 9,
    unbiased: bool = False,
) -> list[tuple[int, float, int]]:
    """Replicate main.m's iterative 2x non-overlapping log-return aggregation.

    Note: 2017 main.m set IHlimit=10 and NaN(1, IHlimit-1), so max_k=9 covers
    horizons 1, 2, 4, ..., 256 trading days. Passing max_k=11 covers up to 1024.
    """
    arr = np.asarray(log_ret, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    series: list[tuple[int, float, int]] = []
    horizon = 1
    k = 0
    while arr.size >= min_n and k < max_k:
        sk = compute_skewness(arr, unbiased=unbiased)
        if not np.isfinite(sk):
            break
        series.append((horizon, sk, int(arr.size)))
        even_len = arr.size - (arr.size % 2)
        if even_len < 2:
            break
        arr = arr[0:even_len:2] + arr[1:even_len:2]
        horizon *= 2
        k += 1
    return series


def compute_2017_proportions(firm_series: list[list[tuple[int, float, int]]]) -> dict[str, Any]:
    """Compute the 2017 paper's is1..is4 naive proportion metrics with binomial 95% CIs."""
    rules = {
        "is1": (2, 1),
        "is2": (4, 2),
        "is3": (6, 3),
        "is4": (8, 4),
    }
    out: dict[str, Any] = {}
    for key, (min_len, k_slice) in rules.items():
        hits = 0
        denom = 0
        for s in firm_series:
            if len(s) < min_len:
                continue
            vals = np.array([abs(pt[1]) for pt in s], dtype=np.float64)
            short_mean = float(np.mean(vals[:k_slice]))
            long_mean = float(np.mean(vals[-k_slice:]))
            denom += 1
            if short_mean >= long_mean:
                hits += 1
        pct = (100.0 * hits / denom) if denom > 0 else float("nan")
        if denom > 0:
            ci = stats.binomtest(hits, denom, p=0.5).proportion_ci(confidence_level=0.95)
            ci_low = float(100.0 * ci.low)
            ci_high = float(100.0 * ci.high)
        else:
            ci_low = float("nan")
            ci_high = float("nan")
        out[key] = {
            "hits": hits,
            "denom": denom,
            "pct": round(pct, 4) if np.isfinite(pct) else None,
            "ci95_pct": [round(ci_low, 4), round(ci_high, 4)] if denom > 0 else None,
        }
    return out


def summarize_doubling_curve(
    firm_series: list[list[tuple[int, float, int]]],
    max_horizons: int = 11,
) -> list[dict[str, Any]]:
    """Summarize cross-sectional skewness distribution by horizon across firms."""
    by_h: dict[int, list[float]] = {}
    counts_by_h: dict[int, list[int]] = {}
    for series in firm_series:
        for h, sk, n_obs in series[:max_horizons]:
            by_h.setdefault(h, []).append(sk)
            counts_by_h.setdefault(h, []).append(n_obs)

    rows: list[dict[str, Any]] = []
    for h in sorted(by_h):
        vals = np.array(by_h[h], dtype=np.float64)
        abs_vals = np.abs(vals)
        n_obs_arr = np.array(counts_by_h[h], dtype=np.float64)
        rows.append(
            {
                "horizon_days": int(h),
                "n_firms": int(vals.size),
                "median_sample_size": int(np.median(n_obs_arr)),
                "median_abs_skew": round(float(np.median(abs_vals)), 6),
                "mean_abs_skew": round(float(np.mean(abs_vals)), 6),
                "median_signed_skew": round(float(np.median(vals)), 6),
                "mean_signed_skew": round(float(np.mean(vals)), 6),
            }
        )
    return rows


def monte_carlo_2017_trap(
    sample_lengths: list[int],
    *,
    n_firms: int = 2000,
    min_n: int = 10,
    rng_seed: int = 2026,
) -> dict[str, Any]:
    """Prove via Monte Carlo that pure i.i.d. processes fail the 2017 proportion test.

    Using the empirical firm observation length distribution, simulates three
    strictly i.i.d. worlds (normal, moderately negatively skewed, heavily skewed)
    and evaluates the exact 2017 is1..is4 test on 256-day (code) and 1024-day limits.
    """
    rng = np.random.default_rng(rng_seed)
    lengths_pool = np.array([max(2, int(x)) for x in sample_lengths], dtype=np.int64)
    sampled_lengths = rng.choice(lengths_pool, size=n_firms, replace=True)

    def _gen_normal(n: int) -> np.ndarray:
        return rng.normal(0.0, 0.02, size=n)

    def _gen_neg_skew(sigma: float, n: int) -> np.ndarray:
        raw = -np.exp(rng.normal(0.0, sigma, size=n))
        raw -= float(np.mean(raw))
        raw *= 0.02 / float(np.std(raw))
        return raw

    worlds = {
        "iid_normal": ("Pure i.i.d. Normal (gamma1 = 0)", _gen_normal),
        "iid_skew_moderate": (
            "Pure i.i.d. Moderately Skewed (gamma1 ~ -0.78)",
            lambda n: _gen_neg_skew(0.25, n),
        ),
        "iid_skew_heavy": (
            "Pure i.i.d. Heavily Skewed (gamma1 ~ -2.0)",
            lambda n: _gen_neg_skew(0.55, n),
        ),
    }

    report: dict[str, Any] = {"n_firms": n_firms, "rng_seed": rng_seed, "worlds": {}}
    for key, (label, generator) in worlds.items():
        series_256: list[list[tuple[int, float, int]]] = []
        series_1024: list[list[tuple[int, float, int]]] = []
        for length in sampled_lengths:
            arr = generator(int(length))
            s11 = non_overlapping_doubling_series(arr, min_n=min_n, max_k=11, unbiased=False)
            series_1024.append(s11)
            series_256.append(s11[:9])
        report["worlds"][key] = {
            "label": label,
            "limit_256d": compute_2017_proportions(series_256),
            "limit_1024d": compute_2017_proportions(series_1024),
            "curve_256d": summarize_doubling_curve(series_256, max_horizons=9),
        }
    return report


def _horizon_returns(
    log_ret: np.ndarray,
    horizon: int,
    *,
    overlap: bool,
    return_kind: str,
) -> np.ndarray:
    if log_ret.size < horizon:
        return np.empty(0, dtype=np.float64)
    if overlap:
        cs = np.empty(log_ret.size + 1, dtype=np.float64)
        cs[0] = 0.0
        np.cumsum(log_ret, out=cs[1:])
        agg = cs[horizon:] - cs[:-horizon]
    else:
        n_blocks = log_ret.size // horizon
        if n_blocks == 0:
            return np.empty(0, dtype=np.float64)
        agg = log_ret[: n_blocks * horizon].reshape(n_blocks, horizon).sum(axis=1)
    if return_kind == "simple":
        # Clip extreme log sums only against float64 overflow (>709), not real equity moves.
        return np.expm1(np.clip(agg, -50.0, 50.0))
    return agg


def corrected_horizon_analysis(
    firm_log_returns: list[np.ndarray],
    *,
    horizons: tuple[int, ...] = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512),
    min_firm_days: int = 2520,
    min_blocks: int = 10,
    overlap: bool = True,
    return_kind: str = "log",
    bootstrap_iters: int = 500,
    rng_seed: int = 2026,
) -> dict[str, Any]:
    """Evaluate skewness horizon decay on a balanced cohort with SE and bootstrap CIs."""
    balanced = [
        r[np.isfinite(r)] for r in firm_log_returns if np.isfinite(r).sum() >= min_firm_days
    ]
    if not balanced:
        return {"n_cohort_firms": 0, "horizons": []}

    rng = np.random.default_rng(rng_seed)
    horizon_rows: list[dict[str, Any]] = []
    abs_matrix_for_slope: dict[int, np.ndarray] = {}

    for h in horizons:
        skews: list[float] = []
        eff_blocks: list[int] = []
        for r in balanced:
            n_non_overlap = r.size // h
            if n_non_overlap < min_blocks:
                continue
            h_ret = _horizon_returns(r, h, overlap=overlap, return_kind=return_kind)
            sk = compute_skewness(h_ret, unbiased=True)
            if np.isfinite(sk):
                skews.append(sk)
                eff_blocks.append(n_non_overlap)

        if not skews:
            continue

        arr = np.array(skews, dtype=np.float64)
        abs_arr = np.abs(arr)
        m_arr = np.array(eff_blocks, dtype=np.float64)
        se_iid = np.sqrt(6.0 / m_arr)
        z_abs = abs_arr / se_iid
        excess_var = float(np.mean(arr**2) - np.mean(se_iid**2))

        if abs_arr.size >= 10:
            boot_idx = rng.integers(0, abs_arr.size, size=(bootstrap_iters, abs_arr.size))
            boot_medians = np.median(abs_arr[boot_idx], axis=1)
            med_ci = [
                round(float(np.percentile(boot_medians, 2.5)), 6),
                round(float(np.percentile(boot_medians, 97.5)), 6),
            ]
            boot_signed = np.median(arr[boot_idx], axis=1)
            signed_ci = [
                round(float(np.percentile(boot_signed, 2.5)), 6),
                round(float(np.percentile(boot_signed, 97.5)), 6),
            ]
        else:
            med_ci = None
            signed_ci = None

        abs_matrix_for_slope[h] = abs_arr
        horizon_rows.append(
            {
                "horizon_days": int(h),
                "n_firms": int(arr.size),
                "median_eff_blocks": int(np.median(m_arr)),
                "median_abs_skew": round(float(np.median(abs_arr)), 6),
                "median_abs_skew_ci95": med_ci,
                "iqr_abs_skew": [
                    round(float(np.percentile(abs_arr, 25)), 6),
                    round(float(np.percentile(abs_arr, 75)), 6),
                ],
                "trimmed_mean_abs_skew": round(float(stats.trim_mean(abs_arr, 0.05)), 6),
                "median_signed_skew": round(float(np.median(arr)), 6),
                "median_signed_skew_ci95": signed_ci,
                "mean_signed_skew": round(float(np.mean(arr)), 6),
                "pct_negative_skew": round(float(100.0 * np.mean(arr < 0.0)), 4),
                "median_abs_z_iid": round(float(np.median(z_abs)), 4),
                "excess_skew_var": round(excess_var, 6),
                "theoretical_1_over_sqrt_n_ratio": round(1.0 / np.sqrt(h), 6),
            }
        )

    fit_rows = [
        row for row in horizon_rows if row["horizon_days"] <= 256 and row["median_abs_skew"] > 0
    ]
    slope = None
    intercept = None
    r_squared = None
    if len(fit_rows) >= 3:
        x = np.log2([r["horizon_days"] for r in fit_rows])
        y = np.log2([r["median_abs_skew"] for r in fit_rows])
        reg = stats.linregress(x, y)
        slope = round(float(reg.slope), 4)
        intercept = round(float(reg.intercept), 4)
        r_squared = round(float(reg.rvalue**2), 4)

    return {
        "n_cohort_firms": len(balanced),
        "min_firm_days": min_firm_days,
        "min_blocks": min_blocks,
        "overlap": overlap,
        "return_kind": return_kind,
        "log2_decay_slope_1_to_256d": slope,
        "theoretical_iid_slope": -0.5,
        "log2_decay_intercept": intercept,
        "log2_decay_r2": r_squared,
        "horizons": horizon_rows,
    }


def winsorize_series(
    arr: np.ndarray, lower_pct: float = 0.5, upper_pct: float = 99.5
) -> np.ndarray:
    """Clip extreme daily return tails to test outlier sensitivity."""
    clean = arr[np.isfinite(arr)]
    if clean.size < 20:
        return clean
    lo, hi = np.percentile(clean, [lower_pct, upper_pct])
    return np.clip(clean, lo, hi)
