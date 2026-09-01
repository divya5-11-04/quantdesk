"""
Thin SQLite data-access layer for QuantDesk.

Deliberately implemented with plain ``sqlite3`` + parameterized SQL (not an
ORM) so the SQL itself is visible — the JD asks for SQL, not "used an ORM
that generated SQL for me."  Swapping the connection string for Postgres
later only touches this file.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pandas as pd

from quantdesk.config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS ohlcv (
    ticker      TEXT NOT NULL,
    date        TEXT NOT NULL,
    open        REAL NOT NULL,
    high        REAL NOT NULL,
    low         REAL NOT NULL,
    close       REAL NOT NULL,
    volume      INTEGER NOT NULL,
    PRIMARY KEY (ticker, date)
);

CREATE TABLE IF NOT EXISTS predictions (
    ticker          TEXT NOT NULL,
    date            TEXT NOT NULL,
    model_name      TEXT NOT NULL,
    model_version   TEXT NOT NULL,
    predicted_proba REAL NOT NULL,
    predicted_label INTEGER NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (ticker, date, model_name, model_version)
);

CREATE TABLE IF NOT EXISTS backtest_runs (
    run_id          TEXT NOT NULL PRIMARY KEY,
    model_name      TEXT NOT NULL,
    model_version   TEXT NOT NULL,
    ticker          TEXT NOT NULL,
    start_date      TEXT NOT NULL,
    end_date        TEXT NOT NULL,
    sharpe          REAL,
    max_drawdown    REAL,
    hit_rate        REAL,
    total_return    REAL,
    n_trades        INTEGER,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_ohlcv_ticker_date ON ohlcv(ticker, date);
CREATE INDEX IF NOT EXISTS idx_predictions_ticker_date ON predictions(ticker, date);
"""


def init_db(db_path: Path | str = DB_PATH) -> None:
    """Create tables if they don't exist yet. Safe to call repeatedly."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


@contextmanager
def get_connection(db_path: Path | str = DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


def upsert_ohlcv(df: pd.DataFrame, ticker: str, db_path: Path | str = DB_PATH) -> int:
    """Insert or replace OHLCV rows for a ticker. Returns rows written."""
    if df.empty:
        return 0
    records = [
        (
            ticker,
            str(idx.date()) if hasattr(idx, "date") else str(idx),
            float(row["Open"]),
            float(row["High"]),
            float(row["Low"]),
            float(row["Close"]),
            int(row["Volume"]),
        )
        for idx, row in df.iterrows()
    ]
    with get_connection(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO ohlcv (ticker, date, open, high, low, close, volume)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ticker, date) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low,
                close=excluded.close, volume=excluded.volume
            """,
            records,
        )
        conn.commit()
    return len(records)


def read_ohlcv(
    ticker: str, start: str | None = None, end: str | None = None,
    db_path: Path | str = DB_PATH,
) -> pd.DataFrame:
    query = "SELECT date, open, high, low, close, volume FROM ohlcv WHERE ticker = ?"
    params: list = [ticker]
    if start:
        query += " AND date >= ?"
        params.append(start)
    if end:
        query += " AND date <= ?"
        params.append(end)
    query += " ORDER BY date ASC"
    with get_connection(db_path) as conn:
        df = pd.read_sql_query(query, conn, params=params, parse_dates=["date"])
    df = df.set_index("date")
    df.columns = [c.capitalize() for c in df.columns]
    return df


def log_backtest_run(record: dict, db_path: Path | str = DB_PATH) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO backtest_runs
                (run_id, model_name, model_version, ticker, start_date, end_date,
                 sharpe, max_drawdown, hit_rate, total_return, n_trades)
            VALUES (:run_id, :model_name, :model_version, :ticker, :start_date, :end_date,
                    :sharpe, :max_drawdown, :hit_rate, :total_return, :n_trades)
            """,
            record,
        )
        conn.commit()
