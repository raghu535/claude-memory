#!/usr/bin/env python3
"""Backtest: which MA price retraces to first, and what happens after."""

from __future__ import annotations

import argparse
import sqlite3
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

MA_COLS = [
    "ma_1m_20",
    "ma_1m_50",
    "ma_1m_200",
    "ma_3m_20",
    "ma_3m_50",
    "ma_3m_200",
    "ma_5m_20",
    "ma_5m_50",
    "ma_5m_200",
    "ma_15m_20",
    "ma_15m_50",
    "ma_15m_200",
    "ma_30m_20",
    "ma_30m_50",
    "ma_30m_200",
    "ma_60m_20",
    "ma_60m_50",
    "ma_60m_200",
    "ma_d_20",
    "ma_d_50",
    "ma_d_200",
]

HORIZONS_MIN = [5, 15, 30, 60]


@dataclass
class PivotEvent:
    date_pt: str
    pivot_idx: int
    pivot_ts: float
    pivot_price: float
    pivot_type: str  # "from_high" or "from_low"
    touched_idx: int
    touched_ts: float
    touched_price: float
    touched_ma: str
    wait_min: float


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=r"C:\Code\gex_telegram\gex_data.db")
    p.add_argument("--table", default="gex_ma_features")
    p.add_argument("--left-window", type=int, default=8, help="pivot left lookback rows")
    p.add_argument("--right-window", type=int, default=8, help="pivot right lookahead rows")
    p.add_argument("--min-impulse", type=float, default=6.0, help="min move into pivot")
    p.add_argument("--max-retrace-min", type=int, default=120, help="search window after pivot")
    p.add_argument("--pivot-cooldown-min", type=int, default=15, help="cooldown between pivots")
    p.add_argument("--min-n", type=int, default=20, help="min events per MA row to display")
    return p.parse_args()


def load_data(db_path: str, table: str) -> pd.DataFrame:
    conn = sqlite3.connect(db_path)
    cols = ["date_pt", "time_pt", "timestamp_pt", "curr_price"] + MA_COLS
    q = f"SELECT {', '.join(cols)} FROM {table} ORDER BY date_pt, timestamp_pt"
    df = pd.read_sql_query(q, conn)
    conn.close()
    df = df.drop_duplicates(subset=["date_pt", "timestamp_pt"]).reset_index(drop=True)
    for c in ["timestamp_pt", "curr_price"] + MA_COLS:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["curr_price"]).copy()
    return df


def _first_touch_idx(
    prices: np.ndarray,
    ma_vals: np.ndarray,
    start: int,
    end: int,
    pivot_type: str,
) -> Optional[int]:
    if end <= start:
        return None
    p = prices[start:end]
    m = ma_vals[start:end]
    if pivot_type == "from_high":
        hits = np.where(p <= m)[0]
    else:
        hits = np.where(p >= m)[0]
    if len(hits) == 0:
        return None
    return start + int(hits[0])


def detect_events_for_day(
    g: pd.DataFrame,
    left_window: int,
    right_window: int,
    min_impulse: float,
    max_retrace_min: int,
    pivot_cooldown_min: int,
) -> List[PivotEvent]:
    events: List[PivotEvent] = []
    prices = g["curr_price"].to_numpy(dtype=float)
    ts = g["timestamp_pt"].to_numpy(dtype=float)
    mas = {c: g[c].to_numpy(dtype=float) for c in MA_COLS}
    n = len(g)
    if n < left_window + right_window + 5:
        return events

    cooldown_sec = pivot_cooldown_min * 60.0
    last_pivot_ts = -1e18

    for i in range(left_window, n - right_window):
        t_i = ts[i]
        if t_i - last_pivot_ts < cooldown_sec:
            continue

        left = prices[i - left_window : i]
        right = prices[i + 1 : i + 1 + right_window]
        p_i = prices[i]

        is_high = p_i > np.max(left) and p_i >= np.max(right)
        is_low = p_i < np.min(left) and p_i <= np.min(right)
        if not is_high and not is_low:
            continue

        if is_high:
            impulse = p_i - float(np.min(prices[i - left_window : i + 1]))
            pivot_type = "from_high"
        else:
            impulse = float(np.max(prices[i - left_window : i + 1])) - p_i
            pivot_type = "from_low"

        if impulse < min_impulse:
            continue

        max_end_ts = t_i + max_retrace_min * 60.0
        end = int(np.searchsorted(ts, max_end_ts, side="right"))
        start = i + 1
        if end <= start:
            continue

        first_touch_by_ma: List[Tuple[int, str]] = []
        for c in MA_COLS:
            j = _first_touch_idx(prices, mas[c], start, end, pivot_type)
            if j is not None:
                first_touch_by_ma.append((j, c))

        if not first_touch_by_ma:
            continue

        j_min = min(j for j, _ in first_touch_by_ma)
        tied = [c for j, c in first_touch_by_ma if j == j_min]
        if len(tied) == 1:
            touched_ma = tied[0]
        else:
            # Tie-break: MA closest to price at touch.
            p_touch = prices[j_min]
            touched_ma = min(tied, key=lambda c: abs(p_touch - mas[c][j_min]))

        ev = PivotEvent(
            date_pt=str(g.iloc[i]["date_pt"]),
            pivot_idx=i,
            pivot_ts=t_i,
            pivot_price=p_i,
            pivot_type=pivot_type,
            touched_idx=j_min,
            touched_ts=ts[j_min],
            touched_price=prices[j_min],
            touched_ma=touched_ma,
            wait_min=(ts[j_min] - t_i) / 60.0,
        )
        events.append(ev)
        last_pivot_ts = t_i

    return events


def build_events(
    df: pd.DataFrame,
    left_window: int,
    right_window: int,
    min_impulse: float,
    max_retrace_min: int,
    pivot_cooldown_min: int,
) -> pd.DataFrame:
    all_events: List[PivotEvent] = []
    for _, g in df.groupby("date_pt", sort=True):
        g = g.sort_values("timestamp_pt").reset_index(drop=True)
        all_events.extend(
            detect_events_for_day(
                g,
                left_window=left_window,
                right_window=right_window,
                min_impulse=min_impulse,
                max_retrace_min=max_retrace_min,
                pivot_cooldown_min=pivot_cooldown_min,
            )
        )

    if not all_events:
        return pd.DataFrame()

    recs = []
    for e in all_events:
        recs.append(
            {
                "date_pt": e.date_pt,
                "pivot_idx": e.pivot_idx,
                "pivot_ts": e.pivot_ts,
                "pivot_price": e.pivot_price,
                "pivot_type": e.pivot_type,
                "touched_idx": e.touched_idx,
                "touched_ts": e.touched_ts,
                "touched_price": e.touched_price,
                "touched_ma": e.touched_ma,
                "wait_min": e.wait_min,
            }
        )
    return pd.DataFrame(recs)


def add_outcomes(events: pd.DataFrame, df: pd.DataFrame) -> pd.DataFrame:
    out_rows = []
    for date_pt, g in df.groupby("date_pt", sort=True):
        g = g.sort_values("timestamp_pt").reset_index(drop=True)
        ts = g["timestamp_pt"].to_numpy(dtype=float)
        px = g["curr_price"].to_numpy(dtype=float)
        close_px = float(px[-1])

        ev = events[events["date_pt"] == str(date_pt)]
        if ev.empty:
            continue

        for _, r in ev.iterrows():
            j = int(r["touched_idx"])
            if j >= len(g):
                continue
            p0 = float(px[j])
            rec = r.to_dict()

            for m in HORIZONS_MIN:
                t_end = float(ts[j]) + m * 60.0
                k = int(np.searchsorted(ts, t_end, side="right") - 1)
                rec[f"r{m}"] = float(px[k] - p0) if k > j else np.nan
            rec["to_close"] = close_px - p0
            out_rows.append(rec)

    return pd.DataFrame(out_rows)


def summarize_touch_distribution(events: pd.DataFrame) -> pd.DataFrame:
    total_by_type = events.groupby("pivot_type")["touched_ma"].count().to_dict()
    grp = (
        events.groupby(["pivot_type", "touched_ma"], dropna=False)
        .agg(N=("touched_ma", "size"), avg_wait_min=("wait_min", "mean"))
        .reset_index()
    )
    grp["pct_within_type"] = grp.apply(
        lambda r: 100.0 * r["N"] / total_by_type.get(r["pivot_type"], max(1, r["N"])),
        axis=1,
    )
    return grp.sort_values(["pivot_type", "N"], ascending=[True, False]).reset_index(drop=True)


def summarize_outcomes(out: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (ptype, ma), s in out.groupby(["pivot_type", "touched_ma"], dropna=False):
        n = len(s)
        rec: Dict[str, float] = {"pivot_type": ptype, "touched_ma": ma, "N": n}
        rec["avg_wait_min"] = float(s["wait_min"].mean())
        for m in HORIZONS_MIN:
            col = f"r{m}"
            r = s[col].dropna()
            if len(r) == 0:
                continue
            rec[f"avg_{col}"] = float(r.mean())
            rec[f"p_up_{col}"] = float((r > 0).mean() * 100)
            rec[f"p_dn_{col}"] = float((r < 0).mean() * 100)
        tc = s["to_close"].dropna()
        rec["avg_to_close"] = float(tc.mean()) if len(tc) else np.nan
        rec["p_up_to_close"] = float((tc > 0).mean() * 100) if len(tc) else np.nan
        rec["p_dn_to_close"] = float((tc < 0).mean() * 100) if len(tc) else np.nan
        rows.append(rec)
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values(["pivot_type", "N"], ascending=[True, False]).reset_index(drop=True)


def print_df(df: pd.DataFrame, title: str, min_n: int, cols: List[str], limit: int = 50) -> None:
    print("\n" + title)
    if df.empty:
        print("  (no rows)")
        return
    d = df[df["N"] >= min_n].copy()
    if d.empty:
        print(f"  (no rows with N >= {min_n})")
        return
    d = d[cols].head(limit)
    for c in d.columns:
        if c.startswith("p_") or c.endswith("_pct"):
            d[c] = d[c].map(lambda x: f"{x:5.1f}%")
        if c.startswith("avg_") and d[c].dtype.kind in "f":
            d[c] = d[c].map(lambda x: f"{x:+7.2f}")
    print(d.to_string(index=False))


def main() -> None:
    args = parse_args()
    df = load_data(args.db, args.table)
    print(f"Rows loaded: {len(df)} | Date range: {df['date_pt'].min()} -> {df['date_pt'].max()}")

    events = build_events(
        df,
        left_window=args.left_window,
        right_window=args.right_window,
        min_impulse=args.min_impulse,
        max_retrace_min=args.max_retrace_min,
        pivot_cooldown_min=args.pivot_cooldown_min,
    )
    if events.empty:
        print("No pivot/retrace events detected.")
        return

    out = add_outcomes(events, df)
    dist = summarize_touch_distribution(events)
    summ = summarize_outcomes(out)

    print(f"Pivot events: {len(events)} | Outcome rows: {len(out)}")

    print_df(
        dist,
        "Which MA Was Touched First (distribution by pivot type)",
        min_n=args.min_n,
        cols=["pivot_type", "touched_ma", "N", "pct_within_type", "avg_wait_min"],
        limit=100,
    )

    print_df(
        summ,
        "What Happened After Retrace (by touched MA)",
        min_n=args.min_n,
        cols=[
            "pivot_type",
            "touched_ma",
            "N",
            "avg_wait_min",
            "avg_r5",
            "p_up_r5",
            "p_dn_r5",
            "avg_r15",
            "p_up_r15",
            "p_dn_r15",
            "avg_r30",
            "p_up_r30",
            "p_dn_r30",
            "avg_r60",
            "p_up_r60",
            "p_dn_r60",
            "avg_to_close",
            "p_up_to_close",
            "p_dn_to_close",
        ],
        limit=100,
    )


if __name__ == "__main__":
    main()
