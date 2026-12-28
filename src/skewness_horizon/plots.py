"""Generate publication-quality 2026 verification figures from OLAP results."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from .config import Paths  # noqa: E402
from .stats import non_overlapping_doubling_series  # noqa: E402

# Light editorial palette aligned with assets/readme/hero-light.svg
INK_STRONG = "#0f172a"
INK_BODY = "#334155"
INK_MUTED = "#64748b"
TEAL = "#0f766e"
AMBER = "#b45309"
CRIMSON = "#b91c1c"
SLATE = "#475569"
HAIRLINE = "#e2e8f0"


def _apply_editorial_style(ax: plt.Axes) -> None:
    ax.set_facecolor("#ffffff")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#cbd5e1")
    ax.spines["bottom"].set_color("#cbd5e1")
    ax.tick_params(colors=INK_BODY, labelsize=10)
    ax.grid(axis="y", color=HAIRLINE, linestyle="-", linewidth=0.8, alpha=0.9)


def _plot_fig1_spaghetti(paths: Paths, results: dict[str, Any], out_path: Path) -> None:
    con = duckdb.connect(str(paths.analytics_duckdb), read_only=True)
    try:
        tbl = con.sql(
            "SELECT ticker, log_ret FROM daily_returns ORDER BY ticker, trade_date"
        ).to_arrow_table()
    finally:
        con.close()

    tickers_col = tbl["ticker"].to_pylist()
    ret_col = tbl["log_ret"].to_numpy(zero_copy_only=False)

    curves: list[tuple[np.ndarray, np.ndarray]] = []
    i = 0
    n = len(tickers_col)
    while i < n:
        t = tickers_col[i]
        j = i + 1
        while j < n and tickers_col[j] == t:
            j += 1
        series = non_overlapping_doubling_series(ret_col[i:j], min_n=10, max_k=9, unbiased=False)
        if len(series) >= 2:
            xs = np.array([np.log2(pt[0]) for pt in series], dtype=np.float64)
            ys = np.array([pt[1] for pt in series], dtype=np.float64)
            curves.append((xs, ys))
        i = j

    fig, ax = plt.subplots(figsize=(9.5, 5.4), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    _apply_editorial_style(ax)

    # Plot up to 900 representative curves for clarity without over-plotting memory bloat
    step = max(1, len(curves) // 900)
    for xs, ys in curves[::step]:
        ax.plot(xs, ys, color="#64748b", alpha=0.14, linewidth=0.7)

    # Overlay cross-sectional median |skew| envelope from results
    curve_summary = results["replication_2017"]["code_limit_256d"]["curve"]
    hx = np.array([np.log2(r["horizon_days"]) for r in curve_summary])
    h_med_abs = np.array([r["median_abs_skew"] for r in curve_summary])
    ax.plot(
        hx,
        h_med_abs,
        color=TEAL,
        linewidth=2.4,
        marker="o",
        markersize=5,
        label="Cross-sectional median |skewness|",
    )
    ax.plot(hx, -h_med_abs, color=TEAL, linewidth=2.4, linestyle="--", alpha=0.85)
    ax.axhline(0.0, color=INK_STRONG, linewidth=0.9, alpha=0.6)

    ax.set_xticks(list(range(9)))
    ax.set_xticklabels([f"{k}\n({2**k}d)" for k in range(9)])
    ax.set_xlabel(
        "Investment horizon in log2 trading days (2017 code bug shifted this to 2..10)",
        fontsize=10.5,
        color=INK_BODY,
    )
    ax.set_ylabel("Skewness of US stock log returns", fontsize=10.5, color=INK_BODY)
    ax.set_title(
        f"2026 Replication Spaghetti Plot ({len(curves):,} US Firms, 1-256 Trading Days)",
        fontsize=12.5,
        fontweight="bold",
        color=INK_STRONG,
        pad=12,
    )
    ax.legend(loc="upper right", frameon=True, facecolor="#f8fafc", edgecolor=HAIRLINE)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def _plot_fig2_sampling_trap(results: dict[str, Any], out_path: Path) -> None:
    keys = ["is1", "is2", "is3", "is4"]
    labels = ["1d vs end\n(is1)", "1-2d vs end\n(is2)", "1-3d vs end\n(is3)", "1-4d vs end\n(is4)"]

    p2017 = [
        results["replication_2017"]["actual_2017_paper"]["step2_restricted_pct"][k] for k in keys
    ]
    p2026 = [results["replication_2017"]["code_limit_256d"]["proportions"][k]["pct"] for k in keys]
    mc_norm = [
        results["monte_carlo_trap"]["worlds"]["iid_normal"]["limit_256d"][k]["pct"] for k in keys
    ]
    mc_skew = [
        results["monte_carlo_trap"]["worlds"]["iid_skew_moderate"]["limit_256d"][k]["pct"]
        for k in keys
    ]

    x = np.arange(len(keys))
    width = 0.19

    fig, ax = plt.subplots(figsize=(9.5, 5.2), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    _apply_editorial_style(ax)

    bars1 = ax.bar(x - 1.5 * width, p2017, width, label="2017 Paper (3,194 firms)", color=SLATE)
    bars2 = ax.bar(x - 0.5 * width, p2026, width, label="2026 Replication (US stocks)", color=TEAL)
    bars3 = ax.bar(
        x + 0.5 * width, mc_norm, width, label="Pure i.i.d. Normal (Monte Carlo)", color=AMBER
    )
    bars4 = ax.bar(
        x + 1.5 * width, mc_skew, width, label="Pure i.i.d. Skewed (gamma1 ~ -0.78)", color=CRIMSON
    )

    ax.axhline(
        50.0, color=INK_STRONG, linestyle="--", linewidth=1.2, label="50% coin-flip threshold"
    )

    for bars in (bars1, bars2, bars3, bars4):
        for bar in bars:
            h = bar.get_height()
            ax.annotate(
                f"{h:.1f}",
                xy=(bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=7.5,
                color=INK_BODY,
            )

    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 118)
    ax.set_ylabel("Firms with |short skew| >= |long skew| (%)", fontsize=10.5, color=INK_BODY)
    ax.set_title(
        "The Sampling-Noise Trap: Even True i.i.d. Returns Fail the 2017 >50% Test",
        fontsize=12.5,
        fontweight="bold",
        color=INK_STRONG,
        pad=12,
    )
    ax.legend(
        loc="upper right",
        ncol=2,
        frameon=True,
        facecolor="#f8fafc",
        edgecolor=HAIRLINE,
        fontsize=8.8,
    )
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def _plot_fig3_log_vs_simple(results: dict[str, Any], out_path: Path) -> None:
    cohort = results["corrected_balanced_cohort"]
    log_ov = cohort["log_overlapping"]["horizons"]
    log_no = cohort["log_non_overlapping"]["horizons"]
    sim_ov = cohort["simple_overlapping"]["horizons"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 5.0), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    _apply_editorial_style(ax1)
    _apply_editorial_style(ax2)

    # Left panel: |Skewness| decay vs Eriksson 1/sqrt(n) curve
    h_ov = np.array([r["horizon_days"] for r in log_ov], dtype=np.float64)
    med_ov = np.array([r["median_abs_skew"] for r in log_ov], dtype=np.float64)
    ci_lo = np.array([r["median_abs_skew_ci95"][0] for r in log_ov], dtype=np.float64)
    ci_hi = np.array([r["median_abs_skew_ci95"][1] for r in log_ov], dtype=np.float64)

    h_no = np.array([r["horizon_days"] for r in log_no], dtype=np.float64)
    med_no = np.array([r["median_abs_skew"] for r in log_no], dtype=np.float64)

    theory = med_ov[0] / np.sqrt(h_ov)

    ax1.plot(h_ov, med_ov, color=TEAL, linewidth=2.4, marker="o", label="Log returns (overlapping)")
    ax1.fill_between(h_ov, ci_lo, ci_hi, color=TEAL, alpha=0.15)
    ax1.plot(
        h_no,
        med_no,
        color=AMBER,
        linewidth=2.0,
        linestyle="-.",
        marker="s",
        markersize=4.5,
        label="Log returns (non-overlapping)",
    )
    ax1.plot(
        h_ov,
        theory,
        color=INK_STRONG,
        linewidth=1.6,
        linestyle="--",
        label="Eriksson i.i.d. 1/sqrt(n) anchor",
    )

    ax1.set_xscale("log", base=2)
    ax1.set_xticks([1, 2, 4, 8, 16, 32, 64, 128, 256, 512])
    ax1.set_xticklabels(["1", "2", "4", "8", "16", "32", "64", "128", "256", "512"])
    ax1.set_ylim(0, 0.74)
    ax1.set_xlabel("Investment horizon (trading days, log2 scale)", fontsize=10, color=INK_BODY)
    ax1.set_ylabel("Cross-sectional median |unbiased skewness|", fontsize=10, color=INK_BODY)
    slope = cohort["log_overlapping"]["log2_decay_slope_1_to_256d"]
    ax1.set_title(
        f"|Skewness| Decay vs 1/sqrt(n) (obs slope={slope}, i.i.d.=-0.50)",
        fontsize=11,
        fontweight="bold",
        color=INK_STRONG,
    )
    ax1.legend(
        loc="upper right", frameon=True, facecolor="#f8fafc", edgecolor=HAIRLINE, fontsize=8.5
    )

    # Right panel: Signed skewness Log vs Simple returns
    hs = np.array([r["horizon_days"] for r in sim_ov], dtype=np.float64)
    med_sim_signed = np.array([r["median_signed_skew"] for r in sim_ov], dtype=np.float64)
    mean_sim_signed = np.array([r["mean_signed_skew"] for r in sim_ov], dtype=np.float64)
    med_log_signed = np.array([r["median_signed_skew"] for r in log_ov], dtype=np.float64)

    ax2.plot(
        hs,
        med_sim_signed,
        color=CRIMSON,
        linewidth=2.4,
        marker="o",
        label="Simple returns (median signed)",
    )
    ax2.plot(
        hs,
        mean_sim_signed,
        color=CRIMSON,
        linewidth=1.6,
        linestyle=":",
        label="Simple returns (mean signed)",
    )
    ax2.plot(
        h_ov,
        med_log_signed,
        color=TEAL,
        linewidth=2.4,
        marker="s",
        markersize=4.5,
        label="Log returns (median signed)",
    )
    ax2.axhline(0.0, color=INK_STRONG, linewidth=0.9, linestyle="--", alpha=0.6)

    ax2.set_xscale("log", base=2)
    ax2.set_xticks([1, 2, 4, 8, 16, 32, 64, 128, 256, 512])
    ax2.set_xticklabels(["1", "2", "4", "8", "16", "32", "64", "128", "256", "512"])
    ax2.set_ylim(-0.65, 2.1)
    ax2.set_xlabel("Investment horizon (trading days, log2 scale)", fontsize=10, color=INK_BODY)
    ax2.set_ylabel("Cross-sectional signed skewness", fontsize=10, color=INK_BODY)
    n_cohort = cohort["log_overlapping"]["n_cohort_firms"]
    ax2.set_title(
        f"Log vs Simple Compounded Skewness ({n_cohort:,} Balanced Firms)",
        fontsize=11,
        fontweight="bold",
        color=INK_STRONG,
    )
    ax2.legend(
        loc="upper left", frameon=True, facecolor="#f8fafc", edgecolor=HAIRLINE, fontsize=8.5
    )

    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def _plot_fig4_regimes(results: dict[str, Any], out_path: Path) -> None:
    calm = results["volatility_regimes"]["calm"]["horizons"]
    turb = results["volatility_regimes"]["turbulent"]["horizons"]

    hc = np.array([r["horizon_days"] for r in calm], dtype=np.float64)
    mc = np.array([r["median_abs_skew"] for r in calm], dtype=np.float64)
    ht = np.array([r["horizon_days"] for r in turb], dtype=np.float64)
    mt = np.array([r["median_abs_skew"] for r in turb], dtype=np.float64)

    fig, ax = plt.subplots(figsize=(9.2, 4.9), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    _apply_editorial_style(ax)

    calm_slope = results["volatility_regimes"]["calm"]["log2_decay_slope_1_to_256d"]
    turb_slope = results["volatility_regimes"]["turbulent"]["log2_decay_slope_1_to_256d"]
    ax.plot(
        hc,
        mc,
        color=TEAL,
        linewidth=2.4,
        marker="o",
        label=f"Calm regime (slope={calm_slope})",
    )
    ax.plot(
        ht,
        mt,
        color=CRIMSON,
        linewidth=2.4,
        marker="s",
        label=f"Turbulent regime (slope={turb_slope})",
    )
    ax.plot(
        hc,
        mc[0] / np.sqrt(hc),
        color=INK_STRONG,
        linewidth=1.4,
        linestyle="--",
        label="1/sqrt(n) reference from calm 1d",
    )

    ax.set_xscale("log", base=2)
    ax.set_xticks([1, 2, 4, 8, 16, 32, 64, 128])
    ax.set_xticklabels(["1", "2", "4", "8", "16", "32", "64", "128"])
    ax.set_ylim(0, 0.72)
    ax.set_xlabel("Investment horizon in trading days (log2 scale)", fontsize=10.5, color=INK_BODY)
    ax.set_ylabel("Median |unbiased skewness| (non-overlapping)", fontsize=10.5, color=INK_BODY)
    ax.set_title(
        "2017 Paper Section 5 Test: Calm vs Turbulent Market Volatility Regimes",
        fontsize=12.2,
        fontweight="bold",
        color=INK_STRONG,
        pad=12,
    )
    ax.legend(loc="upper right", frameon=True, facecolor="#f8fafc", edgecolor=HAIRLINE)
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def generate_all_plots(paths: Paths) -> list[Path]:
    """Read reports/results_2026.json and write all 4 PNG figures."""
    if not paths.results_json.is_file():
        raise FileNotFoundError(f"{paths.results_json} not found. Run `just analyze` first.")
    results = json.loads(paths.results_json.read_text(encoding="utf-8"))
    paths.ensure_dirs()

    out_files = [
        paths.figures_dir / "fig1_replication_2026_spaghetti.png",
        paths.figures_dir / "fig2_sampling_noise_trap.png",
        paths.figures_dir / "fig3_log_vs_simple_decay.png",
        paths.figures_dir / "fig4_volatility_regimes.png",
    ]
    _plot_fig1_spaghetti(paths, results, out_files[0])
    _plot_fig2_sampling_trap(results, out_files[1])
    _plot_fig3_log_vs_simple(results, out_files[2])
    _plot_fig4_regimes(results, out_files[3])
    return out_files
