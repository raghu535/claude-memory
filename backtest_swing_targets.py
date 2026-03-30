#!/usr/bin/env python3
"""Backtest GAMMA_SNAP swing target behavior to session-close horizons."""

from __future__ import annotations

import argparse
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List

import pandas as pd
import pytz

PT = pytz.timezone("US/Pacific")

TARGET_TIERS = {"T1", "S2", "L1", "S3"}
SIGNAL_NAME = {
    "T1": "T1 LONG",
    "S2": "S2 SHORT",
    "L1": "L1 LONG",
    "S3": "S3 SHORT",
}
SIGNAL_SIDE = {
    "T1": "LONG",
    "S2": "SHORT",
    "L1": "LONG",
    "S3": "SHORT",
}


@dataclass
class Event:
    tier: str
    signal: str
    side: str
    date_pt: str
    timestamp_pt: float
    entry_price: float


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="gex_data.db", help="Path to SQLite DB")
    parser.add_argument(
        "--cooldown-seconds",
        type=int,
        default=900,
        help="Per-tier cooldown to avoid duplicate events",
    )
    parser.add_argument(
        "--win-threshold",
        type=float,
        default=10.0,
        help="Net points threshold for swing win%%",
    )
    parser.add_argument(
        "--min-n",
        type=int,
        default=5,
        help="Minimum sample size to display",
    )
    parser.add_argument(
        "--include-plus3",
        action="store_true",
        help="Include +3 day close horizon",
    )
    return parser.parse_args()


def load_snapshots(db_path: str) -> pd.DataFrame:
    conn = sqlite3.connect(db_path)
    query = """
        SELECT date_pt, time_pt, timestamp_pt, curr_price, net_gamma, put_floor, call_wall
        FROM gex_snapshots
        WHERE session_tag='RTH'
        ORDER BY date_pt, timestamp_pt
    """
    df = pd.read_sql_query(query, conn)
    conn.close()
    return df.drop_duplicates(subset=["date_pt", "timestamp_pt"]).reset_index(drop=True)


def build_gamma_snap_events(df: pd.DataFrame, cooldown_seconds: int) -> List[Event]:
    events: List[Event] = []
    last_fire_ts: Dict[str, float] = {}

    for _, day in df.groupby("date_pt", sort=True):
        snaps = day.sort_values("timestamp_pt").to_dict("records")
        n = len(snaps)
        if n < 20:
            continue

        for s in snaps:
            now_ts = float(s["timestamp_pt"])
            price = float(s["curr_price"])
            gamma_bn = float(s["net_gamma"]) / 1e9

            snapshots_1h = [x for x in snaps if now_ts - 3600 <= float(x["timestamp_pt"]) <= now_ts]
            if len(snapshots_1h) < 8:
                continue

            lookback_15m = None
            lookback_20m = None
            for old in reversed(snapshots_1h):
                age_sec = now_ts - float(old["timestamp_pt"])
                if lookback_15m is None and age_sec >= 800:
                    lookback_15m = old
                if lookback_20m is None and age_sec >= 1100:
                    lookback_20m = old
                if lookback_15m is not None and lookback_20m is not None:
                    break
            if lookback_20m is None:
                continue

            dP_20m = price - float(lookback_20m["curr_price"])
            dP_15m = 0.0
            dG_15m = 0.0
            if lookback_15m is not None:
                dP_15m = price - float(lookback_15m["curr_price"])
                dG_15m = gamma_bn - (float(lookback_15m["net_gamma"]) / 1e9)

            tier = None
            if gamma_bn <= -5 and dP_20m <= -15:
                tier = "T1"
            elif dP_15m >= 10 and dG_15m <= -1:
                tier = "S1"
            elif dP_20m >= 15 and gamma_bn >= 10:
                tier = "S2"
            elif len(snapshots_1h) >= 15:
                sweep_lookback = min(30, len(snapshots_1h) - 1)
                recent = snapshots_1h[-sweep_lookback:-3]
                if recent:
                    range_high = max(float(x["curr_price"]) for x in recent)
                    range_low = min(float(x["curr_price"]) for x in recent)
                    if (
                        price < range_low
                        and 0 < (range_low - price) < 8
                        and gamma_bn <= -5
                        and lookback_15m is not None
                        and float(lookback_15m["curr_price"]) > range_low
                    ):
                        tier = "L1"
                    elif (
                        price > range_high
                        and 0 < (price - range_high) < 8
                        and gamma_bn >= 5
                        and lookback_15m is not None
                        and float(lookback_15m["curr_price"]) < range_high
                    ):
                        tier = "S3"

            if tier not in TARGET_TIERS:
                continue

            last_ts = last_fire_ts.get(tier)
            if last_ts is not None and cooldown_seconds > 0 and (now_ts - last_ts) < cooldown_seconds:
                continue

            events.append(
                Event(
                    tier=tier,
                    signal=SIGNAL_NAME[tier],
                    side=SIGNAL_SIDE[tier],
                    date_pt=str(s["date_pt"]),
                    timestamp_pt=now_ts,
                    entry_price=price,
                )
            )
            last_fire_ts[tier] = now_ts

    return events


def verdict(win_pct: float, avg_net: float) -> str:
    if win_pct > 50 and avg_net > 10:
        return "ADD_TO_TELEGRAM"
    if win_pct < 50:
        return "HIGH_NET_OK" if avg_net >= 30 else "REJECT"
    return "BORDERLINE"


def run_swing_analysis(
    events: List[Event],
    all_snaps: pd.DataFrame,
    win_threshold: float,
    include_plus3: bool,
) -> pd.DataFrame:
    if not events:
        return pd.DataFrame()

    snap_df = all_snaps.sort_values("timestamp_pt").reset_index(drop=True).copy()
    snap_df["idx"] = snap_df.index
    snap_df["ts"] = snap_df["timestamp_pt"].astype(float)
    snap_df["px"] = snap_df["curr_price"].astype(float)

    dates = sorted(snap_df["date_pt"].astype(str).unique())
    date_to_pos = {d: i for i, d in enumerate(dates)}
    end_idx_by_date = snap_df.groupby("date_pt")["idx"].max().to_dict()
    arr_ts = snap_df["ts"].to_numpy()

    horizons = [("same_day_close", 0), ("plus_1_day_close", 1), ("plus_2_day_close", 2)]
    if include_plus3:
        horizons.append(("plus_3_day_close", 3))

    rows = []
    for ev in events:
        start_idx = int(arr_ts.searchsorted(ev.timestamp_pt, side="right"))
        if start_idx >= len(snap_df):
            continue

        base_pos = date_to_pos.get(ev.date_pt)
        if base_pos is None:
            continue

        for horizon_name, day_offset in horizons:
            target_pos = min(base_pos + day_offset, len(dates) - 1)
            end_date = dates[target_pos]
            end_idx = int(end_idx_by_date[end_date])
            if end_idx <= start_idx + 2:
                continue

            fut = snap_df.loc[start_idx:end_idx, "px"].to_numpy()
            if len(fut) < 3:
                continue

            if ev.side == "LONG":
                net = float(fut[-1] - ev.entry_price)
                fav = float(fut.max() - ev.entry_price)
                adv = float(ev.entry_price - fut.min())
            else:
                net = float(ev.entry_price - fut[-1])
                fav = float(ev.entry_price - fut.min())
                adv = float(fut.max() - ev.entry_price)

            rows.append(
                {
                    "signal": ev.signal,
                    "tier": ev.tier,
                    "side": ev.side,
                    "horizon": horizon_name,
                    "net": net,
                    "fav": fav,
                    "adv": adv,
                    "win": int(net >= win_threshold),
                    "net_ge_30": int(net >= 30),
                    "net_ge_50": int(net >= 50),
                    "fav_ge_50": int(fav >= 50),
                    "fav_ge_100": int(fav >= 100),
                }
            )

    if not rows:
        return pd.DataFrame()

    out = pd.DataFrame(rows)
    summary = (
        out.groupby(["signal", "horizon"], dropna=False)
        .agg(
            N=("net", "size"),
            win_pct=("win", "mean"),
            avg_net=("net", "mean"),
            avg_fav=("fav", "mean"),
            avg_adv=("adv", "mean"),
            net_ge_30_pct=("net_ge_30", "mean"),
            net_ge_50_pct=("net_ge_50", "mean"),
            fav_ge_50_pct=("fav_ge_50", "mean"),
            fav_ge_100_pct=("fav_ge_100", "mean"),
        )
        .reset_index()
    )
    for c in ["win_pct", "net_ge_30_pct", "net_ge_50_pct", "fav_ge_50_pct", "fav_ge_100_pct"]:
        summary[c] = summary[c] * 100.0
    summary["verdict"] = summary.apply(
        lambda r: verdict(float(r["win_pct"]), float(r["avg_net"])),
        axis=1,
    )
    return summary.sort_values(["signal", "horizon"]).reset_index(drop=True)


def print_summary_table(summary: pd.DataFrame, min_n: int) -> None:
    if summary.empty:
        print("No swing rows found.")
        return
    shown = summary[summary["N"] >= min_n].copy()
    if shown.empty:
        print(f"No rows with N >= {min_n}.")
        return
    fmt = shown.copy()
    for c in ["win_pct", "net_ge_30_pct", "net_ge_50_pct", "fav_ge_50_pct", "fav_ge_100_pct"]:
        fmt[c] = fmt[c].map(lambda x: f"{x:5.1f}%")
    for c in ["avg_net", "avg_fav", "avg_adv"]:
        fmt[c] = fmt[c].map(lambda x: f"{x:+7.2f}")
    print(fmt.to_string(index=False))


def print_leaderboards(summary: pd.DataFrame, min_n: int) -> None:
    if summary.empty:
        return
    s = summary[summary["N"] >= min_n].copy()
    if s.empty:
        return

    top_fav = s.sort_values(["fav_ge_50_pct", "avg_net"], ascending=False).head(8)
    top_net50 = s.sort_values(["net_ge_50_pct", "avg_net"], ascending=False).head(8)

    def _fmt(df: pd.DataFrame) -> pd.DataFrame:
        out = df[["signal", "horizon", "N", "avg_net", "net_ge_50_pct", "fav_ge_50_pct", "fav_ge_100_pct"]].copy()
        out["avg_net"] = out["avg_net"].map(lambda x: f"{x:+7.2f}")
        out["net_ge_50_pct"] = out["net_ge_50_pct"].map(lambda x: f"{x:5.1f}%")
        out["fav_ge_50_pct"] = out["fav_ge_50_pct"].map(lambda x: f"{x:5.1f}%")
        out["fav_ge_100_pct"] = out["fav_ge_100_pct"].map(lambda x: f"{x:5.1f}%")
        return out

    print("\nTop combos by Fav>=50%")
    print(_fmt(top_fav).to_string(index=False))
    print("\nTop combos by Net>=50%")
    print(_fmt(top_net50).to_string(index=False))


def main() -> None:
    args = parse_args()
    snaps = load_snapshots(args.db)
    events = build_gamma_snap_events(snaps, cooldown_seconds=args.cooldown_seconds)
    if not events:
        print("No GAMMA_SNAP events found for T1/S2/L1/S3.")
        return

    summary = run_swing_analysis(
        events=events,
        all_snaps=snaps,
        win_threshold=args.win_threshold,
        include_plus3=args.include_plus3,
    )
    if summary.empty:
        print("No swing rows found.")
        return

    print("=" * 120)
    print("GAMMA_SNAP SWING TARGET BACKTEST (SESSION-CLOSE HORIZONS)")
    print(f"Events: {len(events)} | Win threshold: net >= {args.win_threshold:.1f} pts")
    print("=" * 120)
    print_summary_table(summary, min_n=args.min_n)
    print_leaderboards(summary, min_n=args.min_n)


if __name__ == "__main__":
    main()
