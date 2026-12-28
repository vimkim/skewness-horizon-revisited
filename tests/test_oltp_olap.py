"""Integration tests for SQLite OLTP + Parquet + DuckDB OLAP pipeline."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from skewness_horizon.config import Paths
from skewness_horizon.ingest import PRICE_SCHEMA, parse_nasdaq_directories
from skewness_horizon.olap import run_full_analysis
from skewness_horizon.oltp import get_catalog_summary, init_db


def test_parse_nasdaq_directories_filters_non_common() -> None:
    nasdaq = "\n".join(
        [
            "Symbol|Security Name|Market Category|Test Issue|"
            "Financial Status|Round Lot Size|ETF|NextShares",
            "AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N",
            "QQQ|Invesco QQQ Trust|Q|N|N|100|Y|N",
            "TEST|Test Issue|Q|Y|N|100|N|N",
            "ABCDW|Example Acquisition Corp Warrant|S|N|N|100|N|N",
            "File Creation Time: 12282026|",
        ]
    )
    other = "\n".join(
        [
            "ACT Symbol|Security Name|Exchange|CQS Symbol|"
            "ETF|Round Lot Size|Test Issue|NASDAQ Symbol",
            "BRK.B|Berkshire Hathaway Inc.|N|BRKb|N|100|N|BRK.B",
            "SPY|SPDR S&P 500 ETF Trust|P|SPY|Y|100|N|SPY",
        ]
    )
    rows = parse_nasdaq_directories(nasdaq, other)
    syms = {r["ticker"] for r in rows}
    assert syms == {"AAPL", "BRK-B"}


def test_end_to_end_oltp_olap_pipeline(tmp_path: Path) -> None:
    paths = Paths.from_root(tmp_path)
    paths.ensure_dirs()
    init_db(paths.oltp_db)

    # Synthetic multi-ticker Parquet prices (2600d x 55 tickers satisfies active_firms>=50)
    rng = np.random.default_rng(99)
    n_days = 2600
    start = date(2015, 1, 2)
    dates = [start + timedelta(days=i) for i in range(n_days)]
    frames = []
    for k in range(55):
        rets = rng.normal(0.0002, 0.015, size=n_days)
        prices = 100.0 * np.exp(np.cumsum(rets))
        frames.append(
            pd.DataFrame(
                {
                    "ticker": f"SYM{k:02d}",
                    "trade_date": dates,
                    "adj_close": prices,
                    "volume": np.full(n_days, 100000, dtype=np.int64),
                }
            )
        )
    df = pd.concat(frames, ignore_index=True)
    table = pa.Table.from_pandas(df, schema=PRICE_SCHEMA, preserve_index=False)
    pq.write_table(table, paths.prices_parquet)

    results = run_full_analysis(paths, bootstrap_iters=20)
    assert results["metadata"]["ticker_count"] == 55
    assert results["metadata"]["dataset_rows"] == 55 * n_days
    assert paths.results_json.is_file()
    assert paths.analytics_duckdb.is_file()

    summary = get_catalog_summary(paths.oltp_db)
    assert summary["latest_experiment"]["ticker_count"] == 55
