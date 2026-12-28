"""Command-line interface for the modernized skewness-horizon OLTP/OLAP pipeline."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from .benchmark import plot_systems_benchmark, run_systems_benchmark
from .config import Paths
from .ingest import discover_us_common_stocks, ingest_prices
from .olap import run_full_analysis
from .oltp import get_catalog_summary, init_db
from .plots import generate_all_plots


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skewness-horizon",
        description="SQLite OLTP + DuckDB/Parquet OLAP skewness-horizon analysis CLI.",
    )
    parser.add_argument("--root", type=Path, default=None, help="Override repository root path.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Initialize the SQLite OLTP catalog schema.")
    sub.add_parser("discover-universe", help="Fetch US common stock tickers from NASDAQ Trader.")

    p_ingest = sub.add_parser(
        "ingest", help="Download daily adjusted prices into Parquet and SQLite."
    )
    p_ingest.add_argument(
        "--limit", type=int, default=2200, help="Max top-ranked US common stocks."
    )
    p_ingest.add_argument("--batch-size", type=int, default=50, help="Tickers per yfinance batch.")
    p_ingest.add_argument(
        "--no-resume", action="store_true", help="Re-fetch already completed tickers."
    )
    p_ingest.add_argument("--pause-sec", type=float, default=0.4, help="Pause between batches.")

    p_analyze = sub.add_parser("analyze", help="Run DuckDB OLAP analysis and export results JSON.")
    p_analyze.add_argument("--bootstrap-iters", type=int, default=400, help="Bootstrap iterations.")

    sub.add_parser("plot", help="Render 2026 verification figures into reports/figures/.")
    sub.add_parser("benchmark", help="Run systems scaling benchmark and render breakdown chart.")
    sub.add_parser("status", help="Show SQLite catalog and Parquet OLAP status.")
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = _build_parser().parse_args(argv)
    paths = Paths.from_root(args.root)

    if args.command == "init-db":
        init_db(paths.oltp_db)
        print(json.dumps({"oltp_db": str(paths.oltp_db), "status": "initialized"}))
        return 0

    if args.command == "discover-universe":
        count = discover_us_common_stocks(paths)
        print(json.dumps({"discovered_common_stocks": count, "oltp_db": str(paths.oltp_db)}))
        return 0

    if args.command == "ingest":
        summary = ingest_prices(
            paths,
            limit=args.limit,
            batch_size=args.batch_size,
            resume=not args.no_resume,
            pause_sec=args.pause_sec,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "analyze":
        results = run_full_analysis(paths, bootstrap_iters=args.bootstrap_iters)
        print(json.dumps(results["metadata"], indent=2))
        return 0

    if args.command == "plot":
        files = generate_all_plots(paths)
        print(json.dumps({"figures": [str(p) for p in files]}, indent=2))
        return 0

    if args.command == "benchmark":
        report = run_systems_benchmark(paths)
        fig_path = plot_systems_benchmark(paths)
        print(
            json.dumps(
                {"benchmark_json": str(paths.benchmark_json), "figure": str(fig_path), **report},
                indent=2,
            )
        )
        return 0

    if args.command == "status":
        out = {
            "oltp": get_catalog_summary(paths.oltp_db),
            "prices_parquet_exists": paths.prices_parquet.is_file(),
            "prices_parquet_mb": (
                round(paths.prices_parquet.stat().st_size / (1024 * 1024), 2)
                if paths.prices_parquet.is_file()
                else 0.0
            ),
            "results_json_exists": paths.results_json.is_file(),
        }
        print(json.dumps(out, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
