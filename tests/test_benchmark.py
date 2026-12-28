"""Unit test for systems-scaling benchmark module on synthetic Parquet data."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from skewness_horizon.benchmark import plot_systems_benchmark, run_systems_benchmark
from skewness_horizon.config import Paths
from skewness_horizon.ingest import PRICE_SCHEMA


def test_systems_benchmark_and_plot(tmp_path: Path) -> None:
    paths = Paths.from_root(tmp_path)
    paths.ensure_dirs()

    rng = np.random.default_rng(7)
    n_days = 400
    start = date(2020, 1, 2)
    dates = [start + timedelta(days=i) for i in range(n_days)]
    frames = []
    for k in range(15):
        rets = rng.normal(0.0002, 0.015, size=n_days)
        frames.append(
            pd.DataFrame(
                {
                    "ticker": f"TST{k:02d}",
                    "trade_date": dates,
                    "adj_close": 100.0 * np.exp(np.cumsum(rets)),
                    "volume": np.full(n_days, 50000, dtype=np.int64),
                }
            )
        )
    table = pa.Table.from_pandas(
        pd.concat(frames, ignore_index=True), schema=PRICE_SCHEMA, preserve_index=False
    )
    pq.write_table(table, paths.prices_parquet)

    report = run_systems_benchmark(paths, threads_grid=(1, 2), repeats=1)
    assert paths.benchmark_json.is_file()
    assert report["dataset"]["rows"] == 15 * n_days
    assert len(report["duckdb_thread_scaling"]) == 2
    assert not (paths.data_dir / "olap" / "_bench_tmp.csv").exists()

    fig_path = plot_systems_benchmark(paths)
    assert fig_path.is_file()
