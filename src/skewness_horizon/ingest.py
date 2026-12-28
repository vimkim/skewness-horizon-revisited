"""US equity universe discovery (NASDAQ Trader) and batched OHLCV ingestion (yfinance)."""

from __future__ import annotations

import logging
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yfinance as yf

from .config import Paths
from .oltp import (
    finish_ingest_run,
    init_db,
    record_batch_results,
    select_target_tickers,
    start_ingest_run,
    upsert_tickers,
    utc_now_iso,
)

LOGGER = logging.getLogger(__name__)

NASDAQ_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"

_NON_COMMON_NAME_RE = re.compile(
    r"\b("
    r"warrant|warrants|rights|right|unit|units|preferred|depositary|"
    r"notes|debenture|debentures|subordinated|acquisition|"
    r"trust|etn|fund|contingent value|cvr"
    r")\b",
    re.IGNORECASE,
)

# Priority tiers give NYSE and NASDAQ Global Select primary issues first when sub-sampling.
_EXCHANGE_TIER = {
    ("N", "N"): 1,  # NYSE
    ("Q", "Q"): 2,  # NASDAQ Global Select
    ("Q", "G"): 3,  # NASDAQ Global
    ("A", "A"): 4,  # NYSE American
    ("Q", "S"): 5,  # NASDAQ Capital
    ("P", "P"): 6,  # NYSE Arca
    ("Z", "Z"): 7,  # Cboe BZX
}

PRICE_SCHEMA = pa.schema(
    [
        ("ticker", pa.string()),
        ("trade_date", pa.date32()),
        ("adj_close", pa.float64()),
        ("volume", pa.int64()),
    ]
)


def _fetch_text(url: str, timeout: float = 20.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "skewness-horizon/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _normalize_yf_symbol(raw: str) -> str:
    return raw.strip().replace(".", "-")


def _is_likely_common_stock(symbol: str, security_name: str, is_etf: str, is_test: str) -> bool:
    if is_etf != "N" or is_test != "N":
        return False
    if not symbol or any(ch in symbol for ch in ("$", "^", "~", "/")):
        return False
    if len(symbol) > 5:
        return False
    if len(symbol) == 5 and symbol[-1] in {"W", "R", "U", "P", "Q", "Z"}:
        return False
    if _NON_COMMON_NAME_RE.search(security_name):
        return False
    return True


def parse_nasdaq_directories(nasdaq_text: str, other_text: str) -> list[dict[str, Any]]:
    """Parse NASDAQ Trader pipe-delimited files into normalized US common stock records."""
    discovered_at = utc_now_iso()
    candidates: dict[str, dict[str, Any]] = {}

    for line in nasdaq_text.splitlines()[1:]:
        if line.startswith("File Creation Time:"):
            continue
        parts = line.split("|")
        if len(parts) < 8:
            continue
        raw_sym, name, market_cat, test_issue, _fin_status, _lot, etf, _next = parts[:8]
        if not _is_likely_common_stock(raw_sym, name, etf, test_issue):
            continue
        sym = _normalize_yf_symbol(raw_sym)
        tier = _EXCHANGE_TIER.get(("Q", market_cat), 8)
        candidates[sym] = {
            "ticker": sym,
            "name": name.strip(),
            "exchange": "NASDAQ",
            "market_category": market_cat.strip() or "Q",
            "is_etf": 0,
            "is_common_stock": 1,
            "priority_rank": tier,
            "discovered_at": discovered_at,
        }

    for line in other_text.splitlines()[1:]:
        if line.startswith("File Creation Time:"):
            continue
        parts = line.split("|")
        if len(parts) < 8:
            continue
        act_sym, name, exchange, _cqs, etf, _lot, test_issue, nasdaq_sym = parts[:8]
        raw_sym = nasdaq_sym.strip() or act_sym.strip()
        if not _is_likely_common_stock(raw_sym, name, etf, test_issue):
            continue
        sym = _normalize_yf_symbol(raw_sym)
        ex = exchange.strip() or "OTHER"
        tier = _EXCHANGE_TIER.get((ex, ex), 9)
        if sym not in candidates:
            candidates[sym] = {
                "ticker": sym,
                "name": name.strip(),
                "exchange": ex,
                "market_category": ex,
                "is_etf": 0,
                "is_common_stock": 1,
                "priority_rank": tier,
                "discovered_at": discovered_at,
            }

    ordered = sorted(candidates.values(), key=lambda r: (r["priority_rank"], r["ticker"]))
    for idx, row in enumerate(ordered, start=1):
        row["priority_rank"] = idx
    return ordered


def discover_us_common_stocks(paths: Paths) -> int:
    """Download NASDAQ Trader symbol directories and populate the SQLite tickers table."""
    init_db(paths.oltp_db)
    nasdaq_text = _fetch_text(NASDAQ_LISTED_URL)
    other_text = _fetch_text(OTHER_LISTED_URL)
    records = parse_nasdaq_directories(nasdaq_text, other_text)
    return upsert_tickers(paths.oltp_db, records)


def _extract_ticker_frame(raw_df: pd.DataFrame, ticker: str, single_ticker: bool) -> pd.DataFrame:
    """Normalize yfinance output (MultiIndex or single-level) to (trade_date, adj_close, volume)."""
    if raw_df is None or raw_df.empty:
        return pd.DataFrame()

    if isinstance(raw_df.columns, pd.MultiIndex):
        level0 = set(raw_df.columns.get_level_values(0))
        level1 = set(raw_df.columns.get_level_values(1))
        if ticker in level0:
            sub = raw_df[ticker].copy()
        elif ticker in level1:
            sub = raw_df.xs(ticker, axis=1, level=1).copy()
        elif single_ticker and len(level0) == 1:
            sub = raw_df.xs(next(iter(level0)), axis=1, level=0).copy()
        else:
            return pd.DataFrame()
    else:
        if not single_ticker:
            return pd.DataFrame()
        sub = raw_df.copy()

    price_col = (
        "Close" if "Close" in sub.columns else ("Adj Close" if "Adj Close" in sub.columns else None)
    )
    if price_col is None:
        return pd.DataFrame()

    out = pd.DataFrame(
        {
            "trade_date": pd.to_datetime(sub.index, errors="coerce").tz_localize(None).date,
            "adj_close": pd.to_numeric(sub[price_col], errors="coerce").astype("float64"),
            "volume": pd.to_numeric(sub.get("Volume", 0), errors="coerce")
            .fillna(0)
            .astype("int64"),
        }
    )
    out = out[out["trade_date"].notna() & np.isfinite(out["adj_close"]) & (out["adj_close"] > 0)]
    out = out.drop_duplicates(subset=["trade_date"]).sort_values("trade_date")
    if out.empty:
        return out
    out.insert(0, "ticker", ticker)
    return out


def _download_batch_with_retry(batch: list[str], retries: int = 3) -> pd.DataFrame:
    delay = 2.0
    for attempt in range(1, retries + 1):
        try:
            df = yf.download(
                tickers=batch if len(batch) > 1 else batch[0],
                period="max",
                auto_adjust=True,
                group_by="ticker",
                threads=True,
                progress=False,
                timeout=30,
            )
            if df is not None:
                return df
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Batch download attempt %d failed: %s", attempt, exc)
        if attempt < retries:
            time.sleep(delay)
            delay *= 2.0
    return pd.DataFrame()


def compact_batches_to_parquet(batches_dir: Path, output_parquet: Path) -> tuple[int, int]:
    """Merge all batch Parquet shards into one sorted ZSTD Parquet file via DuckDB."""
    batch_files = sorted(batches_dir.glob("batch_*.parquet"))
    if not batch_files:
        raise FileNotFoundError(f"No batch Parquet shards found in {batches_dir}")
    output_parquet.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_parquet.with_suffix(".parquet.tmp")
    glob_expr = str(batches_dir / "batch_*.parquet")
    con = duckdb.connect(":memory:")
    try:
        con.execute(
            f"""
            COPY (
                SELECT DISTINCT ticker, trade_date, adj_close, volume
                FROM read_parquet('{glob_expr}')
                ORDER BY ticker, trade_date
            ) TO '{tmp_out}' (FORMAT PARQUET, COMPRESSION ZSTD);
            """
        )
        row_count, ticker_count = con.execute(
            f"SELECT COUNT(*), COUNT(DISTINCT ticker) FROM read_parquet('{tmp_out}')"
        ).fetchone()
    finally:
        con.close()
    tmp_out.replace(output_parquet)
    return int(row_count), int(ticker_count)


def ingest_prices(
    paths: Paths,
    *,
    limit: int = 2200,
    batch_size: int = 50,
    resume: bool = True,
    pause_sec: float = 0.4,
) -> dict[str, Any]:
    """Discover US common stocks, download daily adjusted prices, and compact to Parquet."""
    paths.ensure_dirs()
    init_db(paths.oltp_db)
    discovered = discover_us_common_stocks(paths)
    targets = select_target_tickers(paths.oltp_db, limit=limit, resume=resume)

    run_id = start_ingest_run(
        paths.oltp_db,
        target_limit=limit,
        notes=f"discovered={discovered}, pending={len(targets)}",
    )

    existing_shards = sorted(paths.batches_dir.glob("batch_*.parquet"))
    next_shard_idx = len(existing_shards)
    total_ok = 0
    total_fail = 0

    try:
        for start in range(0, len(targets), batch_size):
            batch = targets[start : start + batch_size]
            raw_df = _download_batch_with_retry(batch)
            frames: list[pd.DataFrame] = []
            batch_status: list[dict[str, Any]] = []

            for ticker in batch:
                sub = _extract_ticker_frame(raw_df, ticker, single_ticker=(len(batch) == 1))
                if sub.empty:
                    batch_status.append(
                        {"ticker": ticker, "status": "empty", "rows_fetched": 0, "error": "no rows"}
                    )
                else:
                    frames.append(sub)
                    batch_status.append(
                        {
                            "ticker": ticker,
                            "status": "ok",
                            "rows_fetched": len(sub),
                            "first_trade_date": sub["trade_date"].iloc[0].isoformat(),
                            "last_trade_date": sub["trade_date"].iloc[-1].isoformat(),
                        }
                    )

            if frames:
                combined = pd.concat(frames, ignore_index=True)
                table = pa.Table.from_pandas(combined, schema=PRICE_SCHEMA, preserve_index=False)
                shard_path = paths.batches_dir / f"batch_{next_shard_idx:04d}.parquet"
                pq.write_table(table, shard_path, compression="zstd")
                next_shard_idx += 1

            ok, fail = record_batch_results(paths.oltp_db, run_id, batch_status)
            total_ok += ok
            total_fail += fail
            if pause_sec > 0 and start + batch_size < len(targets):
                time.sleep(pause_sec)

        rows, tickers = compact_batches_to_parquet(paths.batches_dir, paths.prices_parquet)
        finish_ingest_run(
            paths.oltp_db, run_id, notes=f"ok={total_ok}, fail={total_fail}, rows={rows}"
        )
    except Exception as exc:
        finish_ingest_run(paths.oltp_db, run_id, notes=f"failed: {exc}")
        raise

    return {
        "run_id": run_id,
        "discovered_common_stocks": discovered,
        "attempted_tickers": len(targets),
        "succeeded_tickers": total_ok,
        "failed_tickers": total_fail,
        "parquet_rows": rows,
        "parquet_tickers": tickers,
    }
