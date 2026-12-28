"""DuckDB OLAP return engine, regime splitter, and 2026 experiment orchestrator."""

from __future__ import annotations

import json
import time
from typing import Any

import duckdb
import numpy as np

from .config import Paths
from .oltp import (
    finish_experiment_run,
    init_db,
    start_experiment_run,
)
from .stats import (
    compute_2017_proportions,
    corrected_horizon_analysis,
    monte_carlo_2017_trap,
    non_overlapping_doubling_series,
    summarize_doubling_curve,
    winsorize_series,
)


def build_olap_tables(con: duckdb.DuckDBPyConnection, parquet_path: str) -> dict[str, Any]:
    """Create OLAP returns and market volatility regime tables in DuckDB."""
    t0 = time.perf_counter()
    con.execute(
        f"""
        CREATE OR REPLACE TABLE raw_prices AS
        SELECT ticker, trade_date, adj_close, volume
        FROM read_parquet('{parquet_path}')
        WHERE adj_close > 0 AND isfinite(adj_close);
        """
    )
    dataset_rows, ticker_count, min_date, max_date = con.execute(
        "SELECT COUNT(*), COUNT(DISTINCT ticker), MIN(trade_date), MAX(trade_date) FROM raw_prices"
    ).fetchone()
    t_load = time.perf_counter() - t0

    t1 = time.perf_counter()
    con.execute(
        """
        CREATE OR REPLACE TABLE daily_returns AS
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
            (adj_close / prev_close) - 1.0 AS simple_ret,
            rn - 1 AS ret_idx
        FROM lagged
        WHERE prev_close IS NOT NULL AND prev_close > 0 AND adj_close > 0;
        """
    )

    con.execute(
        """
        CREATE OR REPLACE TABLE market_regimes AS
        WITH market_daily AS (
            SELECT
                trade_date,
                AVG(log_ret) AS mkt_log_ret,
                COUNT(*) AS active_firms
            FROM daily_returns
            GROUP BY trade_date
            HAVING COUNT(*) >= 50
        ),
        rolling_vol AS (
            SELECT
                trade_date,
                mkt_log_ret,
                active_firms,
                STDDEV_SAMP(mkt_log_ret) OVER (
                    ORDER BY trade_date
                    ROWS BETWEEN 20 PRECEDING AND CURRENT ROW
                ) * SQRT(252.0) AS ann_vol_21d
            FROM market_daily
        ),
        ranked AS (
            SELECT
                trade_date,
                mkt_log_ret,
                active_firms,
                ann_vol_21d,
                NTILE(3) OVER (ORDER BY ann_vol_21d) AS vol_tercile
            FROM rolling_vol
            WHERE ann_vol_21d IS NOT NULL
        )
        SELECT
            trade_date,
            mkt_log_ret,
            active_firms,
            ann_vol_21d,
            CASE
                WHEN vol_tercile = 1 THEN 'calm'
                WHEN vol_tercile = 2 THEN 'normal'
                ELSE 'turbulent'
            END AS regime
        FROM ranked;
        """
    )
    t_sql_returns = time.perf_counter() - t1

    # Pure DuckDB SQL benchmark: aggregate non-overlapping horizons up to 256 days.
    t2 = time.perf_counter()
    sql_horizon_summary = []
    for horizon in (1, 2, 4, 8, 16, 32, 64, 128, 256):
        row = con.execute(
            f"""
            WITH blocked AS (
                SELECT
                    ticker,
                    FLOOR((ret_idx - 1) / {horizon}) AS block_id,
                    SUM(log_ret) AS block_ret,
                    COUNT(*) AS block_len
                FROM daily_returns
                GROUP BY ticker, block_id
                HAVING COUNT(*) = {horizon}
            ),
            firm_skews AS (
                SELECT
                    ticker,
                    SKEWNESS(block_ret) AS sk,
                    COUNT(*) AS n_blocks
                FROM blocked
                GROUP BY ticker
                HAVING COUNT(*) >= 10 AND STDDEV_SAMP(block_ret) > 0
            )
            SELECT
                COUNT(*) AS n_firms,
                MEDIAN(ABS(sk)) AS med_abs_skew,
                MEDIAN(sk) AS med_signed_skew
            FROM firm_skews
            WHERE isfinite(sk);
            """
        ).fetchone()
        sql_horizon_summary.append(
            {
                "horizon_days": horizon,
                "n_firms": int(row[0]),
                "median_abs_skew": round(float(row[1]), 6) if row[1] is not None else None,
                "median_signed_skew": round(float(row[2]), 6) if row[2] is not None else None,
            }
        )
    t_sql_horizons = time.perf_counter() - t2

    return {
        "dataset_rows": int(dataset_rows),
        "ticker_count": int(ticker_count),
        "min_trade_date": str(min_date),
        "max_trade_date": str(max_date),
        "olap_load_sec": round(t_load, 4),
        "olap_sql_returns_sec": round(t_sql_returns, 4),
        "olap_sql_horizons_sec": round(t_sql_horizons, 4),
        "sql_non_overlapping_summary": sql_horizon_summary,
    }


def _fetch_grouped_returns(
    con: duckdb.DuckDBPyConnection,
) -> tuple[list[str], list[np.ndarray], dict[str, list[np.ndarray]]]:
    """Fetch per-ticker daily log returns and regime-split arrays sorted by date."""
    arrow_tbl = con.sql(
        """
        SELECT
            d.ticker,
            d.log_ret,
            COALESCE(m.regime, 'unclassified') AS regime
        FROM daily_returns d
        LEFT JOIN market_regimes m USING (trade_date)
        ORDER BY d.ticker, d.trade_date
        """
    ).to_arrow_table()

    tickers_col = arrow_tbl["ticker"].to_pylist()
    ret_col = arrow_tbl["log_ret"].to_numpy(zero_copy_only=False)
    regime_col = arrow_tbl["regime"].to_pylist()

    tickers: list[str] = []
    full_arrays: list[np.ndarray] = []
    calm_arrays: list[np.ndarray] = []
    turb_arrays: list[np.ndarray] = []

    n = len(tickers_col)
    i = 0
    while i < n:
        t = tickers_col[i]
        j = i + 1
        while j < n and tickers_col[j] == t:
            j += 1
        arr = ret_col[i:j].astype(np.float64, copy=False)
        regs = regime_col[i:j]
        tickers.append(t)
        full_arrays.append(arr)
        calm_mask = np.fromiter((r == "calm" for r in regs), dtype=bool, count=j - i)
        turb_mask = np.fromiter((r == "turbulent" for r in regs), dtype=bool, count=j - i)
        if np.any(calm_mask):
            calm_arrays.append(arr[calm_mask])
        if np.any(turb_mask):
            turb_arrays.append(arr[turb_mask])
        i = j

    return tickers, full_arrays, {"calm": calm_arrays, "turbulent": turb_arrays}


def run_full_analysis(paths: Paths, *, bootstrap_iters: int = 400) -> dict[str, Any]:
    """Execute the complete OLAP analysis, log to SQLite OLTP, and export results JSON."""
    if not paths.prices_parquet.is_file():
        raise FileNotFoundError(
            f"Parquet file missing at {paths.prices_parquet}. Run `just ingest` first."
        )
    paths.ensure_dirs()
    init_db(paths.oltp_db)

    config = {
        "parquet_path": str(paths.prices_parquet),
        "min_n_2017": 10,
        "balanced_min_days": 2520,
        "bootstrap_iters": bootstrap_iters,
    }
    run_id = start_experiment_run(paths.oltp_db, config)
    t_start = time.perf_counter()

    con = duckdb.connect(str(paths.analytics_duckdb))
    try:
        olap_info = build_olap_tables(con, str(paths.prices_parquet))
        regime_stats = con.execute(
            """
            SELECT
                regime,
                COUNT(*) AS n_days,
                ROUND(MIN(ann_vol_21d) * 100, 2) AS min_vol_pct,
                ROUND(MEDIAN(ann_vol_21d) * 100, 2) AS median_vol_pct,
                ROUND(MAX(ann_vol_21d) * 100, 2) AS max_vol_pct
            FROM market_regimes
            GROUP BY regime
            ORDER BY median_vol_pct
            """
        ).fetchall()

        t_py0 = time.perf_counter()
        tickers, full_arrays, regime_arrays = _fetch_grouped_returns(con)
    finally:
        con.close()

    # Suite 1: Exact 2017 replication (256d code limit & 1024d stated paper limit)
    series_256 = [
        non_overlapping_doubling_series(arr, min_n=10, max_k=9, unbiased=False)
        for arr in full_arrays
    ]
    series_1024 = [
        non_overlapping_doubling_series(arr, min_n=10, max_k=11, unbiased=False)
        for arr in full_arrays
    ]
    rep_256 = {
        "firms_total": len(tickers),
        "firms_with_at_least_1_horizon": sum(1 for s in series_256 if len(s) >= 1),
        "proportions": compute_2017_proportions(series_256),
        "curve": summarize_doubling_curve(series_256, max_horizons=9),
    }
    rep_1024 = {
        "firms_total": len(tickers),
        "firms_with_at_least_1_horizon": sum(1 for s in series_1024 if len(s) >= 1),
        "proportions": compute_2017_proportions(series_1024),
        "curve": summarize_doubling_curve(series_1024, max_horizons=11),
    }

    # Suite 2: Monte Carlo proof of the 2017 sampling-noise trap
    sample_lengths = [int(arr.size) for arr in full_arrays]
    mc_trap = monte_carlo_2017_trap(sample_lengths, n_firms=min(2000, len(sample_lengths)))

    # Suite 3: Corrected balanced-cohort analysis (overlapping & non-overlapping, log & simple)
    log_overlap = corrected_horizon_analysis(
        full_arrays,
        overlap=True,
        return_kind="log",
        bootstrap_iters=bootstrap_iters,
    )
    log_non_overlap = corrected_horizon_analysis(
        full_arrays,
        overlap=False,
        return_kind="log",
        bootstrap_iters=bootstrap_iters,
    )
    simple_overlap = corrected_horizon_analysis(
        full_arrays,
        overlap=True,
        return_kind="simple",
        bootstrap_iters=bootstrap_iters,
    )
    simple_non_overlap = corrected_horizon_analysis(
        full_arrays,
        overlap=False,
        return_kind="simple",
        bootstrap_iters=bootstrap_iters,
    )

    winsorized_arrays = [winsorize_series(arr) for arr in full_arrays]
    log_winsorized = corrected_horizon_analysis(
        winsorized_arrays,
        overlap=True,
        return_kind="log",
        bootstrap_iters=bootstrap_iters,
    )

    # Suite 4: Volatility regimes (2017 Paper Section 5)
    calm_analysis = corrected_horizon_analysis(
        regime_arrays["calm"],
        horizons=(1, 2, 4, 8, 16, 32, 64, 128),
        min_firm_days=800,
        min_blocks=10,
        overlap=False,
        return_kind="log",
        bootstrap_iters=bootstrap_iters,
    )
    turbulent_analysis = corrected_horizon_analysis(
        regime_arrays["turbulent"],
        horizons=(1, 2, 4, 8, 16, 32, 64, 128),
        min_firm_days=800,
        min_blocks=10,
        overlap=False,
        return_kind="log",
        bootstrap_iters=bootstrap_iters,
    )

    t_analysis_sec = time.perf_counter() - t_py0
    total_sec = time.perf_counter() - t_start

    results = {
        "metadata": {
            "run_id": run_id,
            "dataset_rows": olap_info["dataset_rows"],
            "ticker_count": olap_info["ticker_count"],
            "min_trade_date": olap_info["min_trade_date"],
            "max_trade_date": olap_info["max_trade_date"],
            "timings_sec": {
                "olap_load_sec": olap_info["olap_load_sec"],
                "olap_sql_returns_sec": olap_info["olap_sql_returns_sec"],
                "olap_sql_horizons_sec": olap_info["olap_sql_horizons_sec"],
                "python_stats_sec": round(t_analysis_sec, 4),
                "total_sec": round(total_sec, 4),
                "baseline_2017_matlab_sec": 140.5 * 60.0,
                "speedup_vs_2017_x": round((140.5 * 60.0) / max(total_sec, 0.01), 1),
            },
        },
        "duckdb_sql_non_overlapping": olap_info["sql_non_overlapping_summary"],
        "replication_2017": {
            "actual_2017_paper": {
                "firms_total": 3194,
                "rows_total": 15153834,
                "step1_full_pct": {"is1": 51.02, "is2": 46.66, "is3": 44.89, "is4": 43.26},
                "step2_restricted_pct": {"is1": 48.89, "is2": 44.68, "is3": 43.54, "is4": 41.95},
            },
            "code_limit_256d": rep_256,
            "paper_limit_1024d": rep_1024,
        },
        "monte_carlo_trap": mc_trap,
        "corrected_balanced_cohort": {
            "log_overlapping": log_overlap,
            "log_non_overlapping": log_non_overlap,
            "simple_overlapping": simple_overlap,
            "simple_non_overlapping": simple_non_overlap,
            "log_overlapping_winsorized_05_995": log_winsorized,
        },
        "volatility_regimes": {
            "regime_thresholds": [
                {
                    "regime": r[0],
                    "n_days": int(r[1]),
                    "min_ann_vol_pct": float(r[2]),
                    "median_ann_vol_pct": float(r[3]),
                    "max_ann_vol_pct": float(r[4]),
                }
                for r in regime_stats
            ],
            "calm": calm_analysis,
            "turbulent": turbulent_analysis,
        },
    }

    # Log key metrics to SQLite OLTP
    metric_rows: list[dict[str, Any]] = []
    for k, v in rep_256["proportions"].items():
        metric_rows.append(
            {
                "suite": "replication_2017_256d",
                "metric_name": f"{k}_pct",
                "horizon_days": 256,
                "value": v["pct"],
                "n_firms": v["denom"],
                "detail": v,
            }
        )
    for k, v in rep_1024["proportions"].items():
        metric_rows.append(
            {
                "suite": "replication_2017_1024d",
                "metric_name": f"{k}_pct",
                "horizon_days": 1024,
                "value": v["pct"],
                "n_firms": v["denom"],
                "detail": v,
            }
        )
    for suite_name, block in (
        ("log_overlapping", log_overlap),
        ("simple_overlapping", simple_overlap),
        ("calm_regime", calm_analysis),
        ("turbulent_regime", turbulent_analysis),
    ):
        metric_rows.append(
            {
                "suite": suite_name,
                "metric_name": "log2_decay_slope",
                "horizon_days": None,
                "value": block.get("log2_decay_slope_1_to_256d"),
                "n_firms": block.get("n_cohort_firms"),
                "detail": None,
            }
        )
        for row in block.get("horizons", []):
            metric_rows.append(
                {
                    "suite": suite_name,
                    "metric_name": "median_abs_skew",
                    "horizon_days": row["horizon_days"],
                    "value": row["median_abs_skew"],
                    "n_firms": row["n_firms"],
                    "detail": row,
                }
            )

    finish_experiment_run(
        paths.oltp_db,
        run_id,
        dataset_rows=olap_info["dataset_rows"],
        ticker_count=olap_info["ticker_count"],
        olap_load_sec=olap_info["olap_load_sec"],
        olap_analysis_sec=olap_info["olap_sql_returns_sec"] + t_analysis_sec,
        total_sec=total_sec,
        metrics=metric_rows,
    )

    paths.results_json.parent.mkdir(parents=True, exist_ok=True)
    paths.results_json.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return results
