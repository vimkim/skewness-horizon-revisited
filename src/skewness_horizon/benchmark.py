"""Reproducible systems-engineering benchmark dissecting 2017 vs 2026 speedups."""

from __future__ import annotations

import json
import math
import statistics
import time
from pathlib import Path
from typing import Any

import duckdb
import matplotlib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from .config import Paths  # noqa: E402

INK_STRONG = "#0f172a"
INK_BODY = "#334155"
INK_MUTED = "#64748b"
TEAL = "#0f766e"
AMBER = "#b45309"
CRIMSON = "#b91c1c"
SLATE = "#475569"
HAIRLINE = "#e2e8f0"

MATLAB_2017_BASELINE_SEC = 140.5 * 60.0


def _run_duckdb_olap_once(con: duckdb.DuckDBPyConnection, parquet_path: str) -> dict[str, float]:
    t0 = time.perf_counter()
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE raw_prices AS
        SELECT ticker, trade_date, adj_close
        FROM read_parquet('{parquet_path}')
        WHERE adj_close > 0 AND isfinite(adj_close);
        """
    )
    t_load = time.perf_counter() - t0

    t1 = time.perf_counter()
    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE daily_returns AS
        WITH lagged AS (
            SELECT
                ticker,
                trade_date,
                adj_close,
                LAG(adj_close) OVER (PARTITION BY ticker ORDER BY trade_date) AS prev_close,
                ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY trade_date) AS rn
            FROM raw_prices
        )
        SELECT
            ticker,
            trade_date,
            LN(adj_close / prev_close) AS log_ret,
            rn - 1 AS ret_idx
        FROM lagged
        WHERE prev_close IS NOT NULL AND prev_close > 0 AND adj_close > 0;
        """
    )
    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE market_regimes AS
        WITH market_daily AS (
            SELECT trade_date, AVG(log_ret) AS mkt_log_ret
            FROM daily_returns
            GROUP BY trade_date
            HAVING COUNT(*) >= 10
        ),
        rolling_vol AS (
            SELECT
                trade_date,
                STDDEV_SAMP(mkt_log_ret) OVER (
                    ORDER BY trade_date ROWS BETWEEN 20 PRECEDING AND CURRENT ROW
                ) * SQRT(252.0) AS ann_vol_21d
            FROM market_daily
        )
        SELECT
            trade_date,
            NTILE(3) OVER (ORDER BY ann_vol_21d) AS vol_tercile
        FROM rolling_vol
        WHERE ann_vol_21d IS NOT NULL;
        """
    )
    t_ret = time.perf_counter() - t1

    t2 = time.perf_counter()
    for horizon in (1, 2, 4, 8, 16, 32, 64, 128, 256):
        con.execute(
            f"""
            WITH blocked AS (
                SELECT
                    ticker,
                    FLOOR((ret_idx - 1) / {horizon}) AS block_id,
                    SUM(log_ret) AS block_ret
                FROM daily_returns
                GROUP BY ticker, block_id
                HAVING COUNT(*) = {horizon}
            ),
            firm_skews AS (
                SELECT ticker, SKEWNESS(block_ret) AS sk
                FROM blocked
                GROUP BY ticker
                HAVING COUNT(*) >= 10 AND STDDEV_SAMP(block_ret) > 0
            )
            SELECT COUNT(*), MEDIAN(ABS(sk))
            FROM firm_skews
            WHERE isfinite(sk);
            """
        ).fetchone()
    t_hor = time.perf_counter() - t2

    return {
        "load_sec": t_load,
        "returns_regimes_sec": t_ret,
        "horizons_sec": t_hor,
        "total_olap_sec": t_load + t_ret + t_hor,
    }


def _bench_algorithm(parquet_path: Path) -> dict[str, Any]:
    tickers = pq.read_table(parquet_path, columns=["ticker"])["ticker"].to_numpy(
        zero_copy_only=False
    )
    n_rows = int(tickers.size)
    uniq = np.unique(tickers)
    n_firms = int(uniq.size)

    n_probes = min(20, n_firms)
    probe_idx = np.linspace(0, n_firms - 1, n_probes, dtype=int)
    t0 = time.perf_counter()
    match_sum = 0
    for idx in probe_idx:
        match_sum += int(np.count_nonzero(tickers == uniq[idx]))
    probe_elapsed = time.perf_counter() - t0
    per_scan_sec = probe_elapsed / max(n_probes, 1)

    t1 = time.perf_counter()
    codes, _ = pd.factorize(tickers, sort=False)
    factorize_sec = time.perf_counter() - t1

    con = duckdb.connect(":memory:")
    try:
        con.execute("SET threads = 1")
        t2 = time.perf_counter()
        con.execute(
            f"SELECT ticker, COUNT(*) FROM read_parquet('{parquet_path}') GROUP BY ticker"
        ).fetchall()
        duckdb_group_1t_sec = time.perf_counter() - t2
    finally:
        con.close()

    return {
        "rows": n_rows,
        "firms": n_firms,
        "probes_timed": n_probes,
        "probe_total_matches": match_sum,
        "full_scan_per_firm_ms": round(per_scan_sec * 1000.0, 4),
        "projected_onf_all_firms_sec": round(per_scan_sec * n_firms, 3),
        "projected_onf_2017_scale_sec": round(
            per_scan_sec * (15_153_834 / max(n_rows, 1)) * 3194, 3
        ),
        "pandas_factorize_on_sec": round(float(factorize_sec), 4),
        "duckdb_group_by_1t_sec": round(float(duckdb_group_1t_sec), 4),
        "speedup_factorize_vs_onf": round((per_scan_sec * n_firms) / max(factorize_sec, 1e-6), 1),
        "codes_checksum": int(codes[0]) if codes.size else 0,
    }


def _bench_storage(parquet_path: Path, tmp_csv: Path) -> dict[str, Any]:
    parquet_bytes = parquet_path.stat().st_size
    tmp_csv.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    try:
        con.execute(
            f"COPY (SELECT * FROM read_parquet('{parquet_path}')) "
            f"TO '{tmp_csv}' (HEADER, DELIMITER ',');"
        )
        csv_bytes = tmp_csv.stat().st_size

        t0 = time.perf_counter()
        df = pd.read_csv(tmp_csv)
        _ = float(df["adj_close"].mean())
        pandas_csv_sec = time.perf_counter() - t0
        del df

        con.execute("SET threads = 1")
        t1 = time.perf_counter()
        con.execute(f"SELECT COUNT(*), AVG(adj_close) FROM read_csv('{tmp_csv}')").fetchone()
        duck_csv_1t_sec = time.perf_counter() - t1

        t2 = time.perf_counter()
        con.execute(
            f"SELECT COUNT(*), AVG(adj_close) FROM read_parquet('{parquet_path}')"
        ).fetchone()
        duck_pq_1t_sec = time.perf_counter() - t2

        con.execute("RESET threads")
        t3 = time.perf_counter()
        con.execute(f"SELECT COUNT(*), AVG(adj_close) FROM read_csv('{tmp_csv}')").fetchone()
        duck_csv_all_sec = time.perf_counter() - t3

        t4 = time.perf_counter()
        con.execute(
            f"SELECT COUNT(*), AVG(adj_close) FROM read_parquet('{parquet_path}')"
        ).fetchone()
        duck_pq_all_sec = time.perf_counter() - t4
    finally:
        con.close()
        tmp_csv.unlink(missing_ok=True)

    return {
        "parquet_mb": round(parquet_bytes / (1024 * 1024), 2),
        "csv_mb": round(csv_bytes / (1024 * 1024), 2),
        "compression_ratio_x": round(csv_bytes / max(parquet_bytes, 1), 2),
        "pandas_read_csv_sec": round(pandas_csv_sec, 4),
        "duckdb_read_csv_1t_sec": round(duck_csv_1t_sec, 4),
        "duckdb_read_parquet_1t_sec": round(duck_pq_1t_sec, 4),
        "duckdb_read_csv_max_t_sec": round(duck_csv_all_sec, 4),
        "duckdb_read_parquet_max_t_sec": round(duck_pq_all_sec, 4),
    }


def _bench_execution_engine(parquet_path: Path) -> dict[str, Any]:
    prices = pq.read_table(parquet_path, columns=["adj_close"])["adj_close"].to_numpy(
        zero_copy_only=False
    )
    n_total = int(prices.size)
    n_loop = min(1_000_000, n_total)
    p_list = prices[:n_loop].tolist()

    t0 = time.perf_counter()
    acc = 0.0
    for i in range(1, n_loop):
        cur = p_list[i]
        prev = p_list[i - 1]
        if cur > 0.0 and prev > 0.0:
            acc += math.log(cur / prev)
    py_loop_sec = time.perf_counter() - t0
    proj_py_full_sec = py_loop_sec * (n_total / max(n_loop, 1))

    t1 = time.perf_counter()
    rets = np.diff(np.log(prices))
    _ = float(np.nanmean(rets))
    numpy_vec_sec = time.perf_counter() - t1

    con = duckdb.connect(":memory:")
    try:
        con.execute("SET threads = 1")
        t2 = time.perf_counter()
        con.execute(
            f"""
            WITH lagged AS (
                SELECT
                    adj_close,
                    LAG(adj_close) OVER (PARTITION BY ticker ORDER BY trade_date) AS prev_close
                FROM read_parquet('{parquet_path}')
            )
            SELECT COUNT(*), AVG(LN(adj_close / prev_close))
            FROM lagged
            WHERE prev_close > 0 AND adj_close > 0;
            """
        ).fetchone()
        duckdb_lag_1t_sec = time.perf_counter() - t2
    finally:
        con.close()

    return {
        "python_loop_rows_measured": n_loop,
        "python_loop_measured_sec": round(py_loop_sec, 4),
        "python_loop_projected_full_sec": round(proj_py_full_sec, 4),
        "numpy_vectorized_full_sec": round(numpy_vec_sec, 4),
        "duckdb_sql_lag_1t_full_sec": round(duckdb_lag_1t_sec, 4),
        "speedup_numpy_vs_py_loop": round(proj_py_full_sec / max(numpy_vec_sec, 1e-6), 1),
        "checksum": round(acc, 6),
    }


def _bench_thread_scaling(
    parquet_path: Path,
    threads_grid: tuple[int, ...],
    repeats: int,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    baseline_1t: float | None = None

    for threads in threads_grid:
        con = duckdb.connect(":memory:")
        try:
            con.execute(f"SET threads = {int(threads)}")
            _run_duckdb_olap_once(con, str(parquet_path))
            samples = [_run_duckdb_olap_once(con, str(parquet_path)) for _ in range(repeats)]
        finally:
            con.close()

        load_med = statistics.median(s["load_sec"] for s in samples)
        ret_med = statistics.median(s["returns_regimes_sec"] for s in samples)
        hor_med = statistics.median(s["horizons_sec"] for s in samples)
        tot_med = statistics.median(s["total_olap_sec"] for s in samples)
        if baseline_1t is None:
            baseline_1t = tot_med
        speedup_1t = baseline_1t / max(tot_med, 1e-6)
        eff_pct = 100.0 * speedup_1t / max(threads, 1)

        rows.append(
            {
                "threads": int(threads),
                "load_sec": round(load_med, 4),
                "returns_regimes_sec": round(ret_med, 4),
                "horizons_sec": round(hor_med, 4),
                "total_olap_sec": round(tot_med, 4),
                "speedup_vs_1t": round(speedup_1t, 2),
                "parallel_efficiency_pct": round(eff_pct, 1),
                "speedup_vs_2017_matlab_x": round(MATLAB_2017_BASELINE_SEC / max(tot_med, 1e-6), 1),
            }
        )
    return rows


def run_systems_benchmark(
    paths: Paths,
    *,
    threads_grid: tuple[int, ...] = (1, 2, 4, 8, 16, 24),
    repeats: int = 3,
) -> dict[str, Any]:
    """Run all systems-scaling benchmarks (algorithm, storage, engine, threads) and export JSON."""
    if not paths.prices_parquet.is_file():
        raise FileNotFoundError(f"{paths.prices_parquet} not found. Run `just ingest` first.")
    paths.ensure_dirs()
    tmp_csv = paths.data_dir / "olap" / "_bench_tmp.csv"

    algo = _bench_algorithm(paths.prices_parquet)
    storage = _bench_storage(paths.prices_parquet, tmp_csv)
    engine = _bench_execution_engine(paths.prices_parquet)
    scaling = _bench_thread_scaling(paths.prices_parquet, threads_grid, repeats)

    report = {
        "dataset": {
            "rows": algo["rows"],
            "firms": algo["firms"],
            "parquet_mb": storage["parquet_mb"],
            "baseline_2017_matlab_sec": MATLAB_2017_BASELINE_SEC,
        },
        "algorithm_onf_vs_on": algo,
        "storage_csv_vs_parquet": storage,
        "execution_loop_vs_vectorized": engine,
        "duckdb_thread_scaling": scaling,
    }
    paths.benchmark_json.parent.mkdir(parents=True, exist_ok=True)
    paths.benchmark_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def plot_systems_benchmark(paths: Paths) -> Path:
    """Render fig5_systems_scaling_breakdown.png from reports/benchmark_2026.json."""
    if not paths.benchmark_json.is_file():
        raise FileNotFoundError(f"{paths.benchmark_json} not found. Run benchmark first.")
    data = json.loads(paths.benchmark_json.read_text(encoding="utf-8"))
    paths.ensure_dirs()

    scaling = data["duckdb_thread_scaling"]
    algo = data["algorithm_onf_vs_on"]
    t_1t = scaling[0]["total_olap_sec"]
    best_row = min(scaling, key=lambda r: r["total_olap_sec"])
    t_best = best_row["total_olap_sec"]
    best_threads = best_row["threads"]
    t_24 = scaling[-1]["total_olap_sec"]
    max_threads = scaling[-1]["threads"]
    t_onf = algo["projected_onf_all_firms_sec"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.8, 5.0), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    for ax in (ax1, ax2):
        ax.set_facecolor("#ffffff")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color("#cbd5e1")
        ax.spines["bottom"].set_color("#cbd5e1")
        ax.tick_params(colors=INK_BODY, labelsize=9.8)

    labels = [
        f"DuckDB OLAP\n({best_threads} threads, peak)",
        f"DuckDB OLAP\n({max_threads} threads)",
        "DuckDB OLAP\n(1 thread)",
        "O(N*F) ticker scan\n(1T proj, 2017 algo)",
        "2017 MATLAB\n(MacBook Air)",
    ]
    times = [t_best, t_24, t_1t, t_onf, MATLAB_2017_BASELINE_SEC]
    colors = [TEAL, "#0d9488", AMBER, SLATE, CRIMSON]

    y_pos = np.arange(len(labels))
    bars = ax1.barh(y_pos, times, height=0.56, color=colors)
    ax1.set_xscale("log")
    ax1.set_xlim(0.15, 250000.0)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(labels)
    ax1.grid(axis="x", color=HAIRLINE, linewidth=0.8)
    ax1.set_xlabel("Elapsed seconds (log scale)", fontsize=10, color=INK_BODY)
    ax1.set_title(
        "2017 MATLAB vs 2026 OLAP Breakdown", fontsize=11.5, fontweight="bold", color=INK_STRONG
    )

    for bar, sec in zip(bars, times, strict=True):
        speed = MATLAB_2017_BASELINE_SEC / max(sec, 1e-6)
        txt = f"{sec:,.2f}s ({speed:,.0f}x)" if sec < 1000 else f"{sec:,.0f}s (1.0x)"
        ax1.annotate(
            txt,
            xy=(sec, bar.get_y() + bar.get_height() / 2),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            ha="left",
            fontsize=8.6,
            fontweight="bold",
            color=INK_STRONG,
        )

    th = np.array([r["threads"] for r in scaling], dtype=np.int64)
    tot = np.array([r["total_olap_sec"] for r in scaling], dtype=np.float64)
    spd = np.array([r["speedup_vs_1t"] for r in scaling], dtype=np.float64)

    ax2.plot(
        th, tot, color=TEAL, linewidth=2.4, marker="o", markersize=6, label="Full DuckDB OLAP (sec)"
    )
    ax2.fill_between(th, 0, tot, color=TEAL, alpha=0.1)
    ax2.set_xticks(th)
    ax2.set_xlim(0, max(th) + 2.5)
    ax2.set_ylim(0, max(tot) * 1.28)
    ax2.grid(axis="y", color=HAIRLINE, linewidth=0.8)
    ax2.set_xlabel("DuckDB worker threads", fontsize=10, color=INK_BODY)
    ax2.set_ylabel("Median OLAP runtime (seconds)", fontsize=10, color=INK_BODY)
    ax2.set_title(
        "Morsel-Driven Thread Scaling (1 to 24 CPUs)",
        fontsize=11.5,
        fontweight="bold",
        color=INK_STRONG,
    )

    for x_val, y_val, s_val in zip(th, tot, spd, strict=True):
        if x_val in (1, 2, 4):
            offset = (7, 4)
            ha = "left"
        else:
            offset = (0, 8)
            ha = "center"
        ax2.annotate(
            f"{y_val:.2f}s ({s_val:.1f}x)",
            xy=(x_val, y_val),
            xytext=offset,
            textcoords="offset points",
            ha=ha,
            va="bottom",
            fontsize=8.2,
            color=INK_STRONG,
        )

    out_path = paths.figures_dir / "fig5_systems_scaling_breakdown.png"
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path
