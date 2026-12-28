"""SQLite OLTP catalog for ticker universe, resumable ingestion runs, and experiment logs."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterable
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tickers (
    ticker TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    exchange TEXT NOT NULL,
    market_category TEXT NOT NULL,
    is_etf INTEGER NOT NULL,
    is_common_stock INTEGER NOT NULL,
    priority_rank INTEGER NOT NULL DEFAULT 999999,
    discovered_at TEXT NOT NULL,
    first_trade_date TEXT,
    last_trade_date TEXT,
    row_count INTEGER NOT NULL DEFAULT 0,
    ingest_status TEXT NOT NULL DEFAULT 'pending'
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    target_limit INTEGER NOT NULL,
    succeeded_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS ingest_attempts (
    attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES ingest_runs(run_id),
    ticker TEXT NOT NULL REFERENCES tickers(ticker),
    status TEXT NOT NULL,
    rows_fetched INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    attempted_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiment_runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    dataset_rows INTEGER,
    ticker_count INTEGER,
    olap_load_sec REAL,
    olap_analysis_sec REAL,
    total_sec REAL,
    config_json TEXT
);

CREATE TABLE IF NOT EXISTS experiment_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES experiment_runs(run_id),
    suite TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    horizon_days INTEGER,
    value REAL,
    n_firms INTEGER,
    detail_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_tickers_status_rank
    ON tickers(ingest_status, priority_rank, ticker);
CREATE INDEX IF NOT EXISTS idx_attempts_run_ticker
    ON ingest_attempts(run_id, ticker);
CREATE INDEX IF NOT EXISTS idx_metrics_run_suite
    ON experiment_metrics(run_id, suite);
"""


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


@contextmanager
def connect(db_path: Path):
    """Open a WAL-mode SQLite connection with foreign keys enabled."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    """Initialize all OLTP tables and indexes idempotently."""
    with connect(db_path) as conn:
        conn.executescript(SCHEMA_SQL)


def upsert_tickers(db_path: Path, rows: Iterable[dict[str, Any]]) -> int:
    """Insert or update discovered US common stock candidates without clobbering ingest state."""
    sql = """
    INSERT INTO tickers (
        ticker, name, exchange, market_category, is_etf, is_common_stock,
        priority_rank, discovered_at
    ) VALUES (
        :ticker, :name, :exchange, :market_category, :is_etf, :is_common_stock,
        :priority_rank, :discovered_at
    )
    ON CONFLICT(ticker) DO UPDATE SET
        name = excluded.name,
        exchange = excluded.exchange,
        market_category = excluded.market_category,
        is_etf = excluded.is_etf,
        is_common_stock = excluded.is_common_stock,
        priority_rank = excluded.priority_rank,
        discovered_at = excluded.discovered_at;
    """
    payload = list(rows)
    with connect(db_path) as conn:
        conn.executemany(sql, payload)
    return len(payload)


def select_target_tickers(db_path: Path, limit: int, resume: bool = True) -> list[str]:
    """Select the top-ranked common stocks up to limit, skipping already ok ones if resuming."""
    with connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT ticker, ingest_status
            FROM tickers
            WHERE is_common_stock = 1
            ORDER BY priority_rank ASC, ticker ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    if not resume:
        return [r["ticker"] for r in rows]
    return [r["ticker"] for r in rows if r["ingest_status"] != "ok"]


def start_ingest_run(db_path: Path, target_limit: int, notes: str = "") -> str:
    """Create a new ingest run ledger entry and return its run_id."""
    run_id = f"ingest-{uuid.uuid4().hex[:12]}"
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO ingest_runs (run_id, started_at, target_limit, notes)
            VALUES (?, ?, ?, ?)
            """,
            (run_id, utc_now_iso(), target_limit, notes),
        )
    return run_id


def record_batch_results(
    db_path: Path,
    run_id: str,
    results: list[dict[str, Any]],
) -> tuple[int, int]:
    """Persist per-ticker ingestion status and attempt logs in a single transaction."""
    now = utc_now_iso()
    succeeded = sum(1 for r in results if r["status"] == "ok")
    failed = len(results) - succeeded
    with connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ingest_attempts (
                run_id, ticker, status, rows_fetched, error_message, attempted_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (run_id, r["ticker"], r["status"], r["rows_fetched"], r.get("error"), now)
                for r in results
            ],
        )
        conn.executemany(
            """
            UPDATE tickers
            SET ingest_status = ?,
                first_trade_date = COALESCE(?, first_trade_date),
                last_trade_date = COALESCE(?, last_trade_date),
                row_count = CASE WHEN ? > 0 THEN ? ELSE row_count END
            WHERE ticker = ?
            """,
            [
                (
                    r["status"],
                    r.get("first_trade_date"),
                    r.get("last_trade_date"),
                    r["rows_fetched"],
                    r["rows_fetched"],
                    r["ticker"],
                )
                for r in results
            ],
        )
        conn.execute(
            """
            UPDATE ingest_runs
            SET succeeded_count = succeeded_count + ?,
                failed_count = failed_count + ?
            WHERE run_id = ?
            """,
            (succeeded, failed, run_id),
        )
    return succeeded, failed


def finish_ingest_run(db_path: Path, run_id: str, notes: str | None = None) -> None:
    """Mark an ingest run finished."""
    with connect(db_path) as conn:
        if notes is None:
            conn.execute(
                "UPDATE ingest_runs SET finished_at = ? WHERE run_id = ?",
                (utc_now_iso(), run_id),
            )
        else:
            conn.execute(
                "UPDATE ingest_runs SET finished_at = ?, notes = ? WHERE run_id = ?",
                (utc_now_iso(), notes, run_id),
            )


def start_experiment_run(db_path: Path, config: dict[str, Any]) -> str:
    """Create a new experiment run record and return its run_id."""
    run_id = f"exp-{uuid.uuid4().hex[:12]}"
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO experiment_runs (run_id, started_at, config_json)
            VALUES (?, ?, ?)
            """,
            (run_id, utc_now_iso(), json.dumps(config)),
        )
    return run_id


def finish_experiment_run(
    db_path: Path,
    run_id: str,
    *,
    dataset_rows: int,
    ticker_count: int,
    olap_load_sec: float,
    olap_analysis_sec: float,
    total_sec: float,
    metrics: list[dict[str, Any]],
) -> None:
    """Record summary timings and structured metric rows for an experiment run."""
    with connect(db_path) as conn:
        conn.execute(
            """
            UPDATE experiment_runs
            SET finished_at = ?,
                dataset_rows = ?,
                ticker_count = ?,
                olap_load_sec = ?,
                olap_analysis_sec = ?,
                total_sec = ?
            WHERE run_id = ?
            """,
            (
                utc_now_iso(),
                dataset_rows,
                ticker_count,
                round(olap_load_sec, 4),
                round(olap_analysis_sec, 4),
                round(total_sec, 4),
                run_id,
            ),
        )
        conn.executemany(
            """
            INSERT INTO experiment_metrics (
                run_id, suite, metric_name, horizon_days, value, n_firms, detail_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    run_id,
                    m["suite"],
                    m["metric_name"],
                    m.get("horizon_days"),
                    m.get("value"),
                    m.get("n_firms"),
                    json.dumps(m["detail"]) if m.get("detail") is not None else None,
                )
                for m in metrics
            ],
        )


def get_catalog_summary(db_path: Path) -> dict[str, Any]:
    """Return a JSON-serializable summary of OLTP catalog and recent runs."""
    if not db_path.exists():
        return {"exists": False}
    with connect(db_path) as conn:
        status_rows = conn.execute(
            "SELECT ingest_status, COUNT(*) AS n, COALESCE(SUM(row_count), 0) AS total_rows "
            "FROM tickers GROUP BY ingest_status"
        ).fetchall()
        latest_ingest = conn.execute(
            "SELECT * FROM ingest_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        latest_exp = conn.execute(
            "SELECT * FROM experiment_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return {
        "exists": True,
        "ticker_counts": {
            r["ingest_status"]: {"count": r["n"], "rows": r["total_rows"]} for r in status_rows
        },
        "latest_ingest": dict(latest_ingest) if latest_ingest else None,
        "latest_experiment": dict(latest_exp) if latest_exp else None,
    }
