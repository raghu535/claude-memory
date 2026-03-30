#!/usr/bin/env python3
"""Compute multi-timeframe MAs and store them in SQLite."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime

import pandas as pd
import pytz

PT = pytz.timezone("US/Pacific")

TIMEFRAMES = [
    ("1m", "1min", None),
    ("3m", "3min", "6h30min"),
    ("5m", "5min", "6h30min"),
    ("15m", "15min", "6h30min"),
    ("30m", "30min", "6h30min"),
    ("60m", "1h", "6h30min"),
]
MA_PERIODS = [20, 50, 200]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=r"C:\Code\gex_telegram\gex_data.db")
    p.add_argument("--table", default="gex_ma_features")
    return p.parse_args()


def load_snapshots(db_path: str) -> pd.DataFrame:
    conn = sqlite3.connect(db_path)
    q = """
    SELECT date_pt, time_pt, timestamp_pt, curr_price
    FROM gex_snapshots
    WHERE session_tag='RTH'
    ORDER BY date_pt, timestamp_pt
    """
    df = pd.read_sql_query(q, conn)
    conn.close()
    df = df.drop_duplicates(subset=["date_pt", "timestamp_pt"]).reset_index(drop=True)
    df["timestamp_pt"] = df["timestamp_pt"].astype(float)
    df["curr_price"] = df["curr_price"].astype(float)
    df["dt_pt"] = df["timestamp_pt"].map(lambda t: datetime.fromtimestamp(float(t), PT))
    return df


def build_timeframe_mas(df: pd.DataFrame) -> pd.DataFrame:
    out = df[["date_pt", "time_pt", "timestamp_pt", "curr_price", "dt_pt"]].copy()
    s = out.set_index("dt_pt")["curr_price"].sort_index()

    for prefix, freq, offset in TIMEFRAMES:
        if offset is None:
            bars = s.resample(freq).last().ffill()
        else:
            bars = s.resample(freq, origin="start_day", offset=offset).last().ffill()
        bdf = pd.DataFrame({"bar": bars})
        for n in MA_PERIODS:
            bdf[f"ma_{prefix}_{n}"] = bdf["bar"].rolling(n).mean()
        rst = bdf.reset_index()
        tcol = rst.columns[0]
        rst = rst.rename(columns={tcol: f"{prefix}_bar_ts"})
        cols = [f"{prefix}_bar_ts"] + [f"ma_{prefix}_{n}" for n in MA_PERIODS]
        out = pd.merge_asof(
            out.sort_values("dt_pt"),
            rst[cols].sort_values(f"{prefix}_bar_ts"),
            left_on="dt_pt",
            right_on=f"{prefix}_bar_ts",
            direction="backward",
        )

    # Daily MA from prior daily close (avoid lookahead)
    daily = (
        out.sort_values("timestamp_pt")
        .groupby("date_pt", as_index=False)
        .agg(daily_close=("curr_price", "last"))
        .sort_values("date_pt")
    )
    daily["daily_close_prev"] = daily["daily_close"].shift(1)
    for n in MA_PERIODS:
        daily[f"ma_d_{n}"] = daily["daily_close_prev"].rolling(n).mean()
    out = out.merge(daily[["date_pt", "ma_d_20", "ma_d_50", "ma_d_200"]], on="date_pt", how="left")

    return out


def ensure_table(conn: sqlite3.Connection, table: str) -> None:
    cols = []
    for prefix, _, _ in TIMEFRAMES:
        for n in MA_PERIODS:
            cols.append(f"ma_{prefix}_{n} REAL")
    cols.extend(["ma_d_20 REAL", "ma_d_50 REAL", "ma_d_200 REAL"])
    cols_sql = ",\n        ".join(cols)

    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {table} (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date_pt TEXT NOT NULL,
            time_pt TEXT NOT NULL,
            timestamp_pt REAL NOT NULL,
            curr_price REAL,
            {cols_sql},
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(date_pt, timestamp_pt)
        )
        """
    )
    conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_ts ON {table}(timestamp_pt)")
    conn.commit()


def upsert_rows(conn: sqlite3.Connection, table: str, df: pd.DataFrame) -> int:
    cols = ["date_pt", "time_pt", "timestamp_pt", "curr_price"]
    for prefix, _, _ in TIMEFRAMES:
        for n in MA_PERIODS:
            cols.append(f"ma_{prefix}_{n}")
    cols.extend(["ma_d_20", "ma_d_50", "ma_d_200"])

    records = df[cols].to_dict("records")
    placeholders = ", ".join(["?"] * len(cols))
    col_sql = ", ".join(cols)
    updates = ", ".join([f"{c}=excluded.{c}" for c in cols if c not in ("date_pt", "timestamp_pt")])

    sql = f"""
    INSERT INTO {table} ({col_sql})
    VALUES ({placeholders})
    ON CONFLICT(date_pt, timestamp_pt) DO UPDATE SET
      {updates},
      updated_at=CURRENT_TIMESTAMP
    """
    vals = [tuple(rec[c] for c in cols) for rec in records]
    conn.executemany(sql, vals)
    conn.commit()
    return len(vals)


def main() -> None:
    args = parse_args()
    src = load_snapshots(args.db)
    feat = build_timeframe_mas(src)

    conn = sqlite3.connect(args.db)
    ensure_table(conn, args.table)
    n = upsert_rows(conn, args.table, feat)
    count = conn.execute(f"SELECT COUNT(*) FROM {args.table}").fetchone()[0]
    conn.close()

    print(f"Built features rows: {n}")
    print(f"Table `{args.table}` total rows: {count}")
    print(f"Date range: {feat['date_pt'].min()} -> {feat['date_pt'].max()}")


if __name__ == "__main__":
    main()
