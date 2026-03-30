#!/usr/bin/env python3
"""Backtest GAMMA_SNAP signals by PT session bucket: open/mid/close."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, time

import pandas as pd
import pytz

PT = pytz.timezone("US/Pacific")

TARGET_SIGNALS = {"T1", "S2", "L1", "S3"}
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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="gex_data.db", help="Path to SQLite DB")
    parser.add_argument(
        "--cooldown-seconds",
        type=int,
        default=900,
        help="Per-signal cooldown to reduce duplicate alerts",
    )
    parser.add_argument(
        "--win-threshold",
        type=float,
        default=3.0,
        help="Win threshold in points for 30m close",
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


def assign_bucket(dt_pt: datetime) -> str:
    t = dt_pt.timetz().replace(tzinfo=None)
    if time(6, 30) <= t < time(8, 0):
        return "open_0630_0800"
    if time(8, 0) <= t < time(11, 0):
        return "mid_0800_1100"
    if time(11, 0) <= t < time(13, 0):
        return "close_1100_1300"
    return "out_of_range"


def build_gamma_snap_events(
    df: pd.DataFrame,
    cooldown_seconds: int = 900,
    win_threshold: float = 3.0,
) -> pd.DataFrame:
    events = []
    last_fire_ts: dict[str, float] = {}

    for _, day in df.groupby("date_pt", sort=True):
        snaps = day.sort_values("timestamp_pt").to_dict("records")
        n = len(snaps)
        if n < 20:
            continue

        for i in range(n):
            s = snaps[i]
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
            dG_20m = gamma_bn - (float(lookback_20m["net_gamma"]) / 1e9)
            dP_15m = 0.0
            dG_15m = 0.0
            if lookback_15m is not None:
                dP_15m = price - float(lookback_15m["curr_price"])
                dG_15m = gamma_bn - (float(lookback_15m["net_gamma"]) / 1e9)

            tier_label = None

            if gamma_bn <= -5 and dP_20m <= -15:
                tier_label = "T1"
            elif dP_15m >= 10 and dG_15m <= -1:
                tier_label = "S1"
            elif dP_20m >= 15 and gamma_bn >= 10:
                tier_label = "S2"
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
                        tier_label = "L1"
                    elif (
                        price > range_high
                        and 0 < (price - range_high) < 8
                        and gamma_bn >= 5
                        and lookback_15m is not None
                        and float(lookback_15m["curr_price"]) < range_high
                    ):
                        tier_label = "S3"

            if tier_label not in TARGET_SIGNALS:
                continue

            last_ts = last_fire_ts.get(tier_label)
            if last_ts is not None and cooldown_seconds > 0 and (now_ts - last_ts) < cooldown_seconds:
                continue

            future = []
            for j in range(i + 1, n):
                ts_j = float(snaps[j]["timestamp_pt"])
                if ts_j > now_ts + 1800:
                    break
                future.append(float(snaps[j]["curr_price"]))

            if len(future) < 5:
                continue

            close_30m = future[-1] - price
            side = SIGNAL_SIDE[tier_label]
            net = close_30m if side == "LONG" else -close_30m
            win = close_30m > win_threshold if side == "LONG" else close_30m < -win_threshold
            dt_pt = datetime.fromtimestamp(now_ts, PT)

            events.append(
                {
                    "signal": SIGNAL_NAME[tier_label],
                    "tier": tier_label,
                    "side": side,
                    "date_pt": s["date_pt"],
                    "time_pt": s["time_pt"],
                    "timestamp_pt": now_ts,
                    "event_dt_pt": dt_pt,
                    "bucket": assign_bucket(dt_pt),
                    "entry_price": price,
                    "gamma_bn": gamma_bn,
                    "dP_20m": dP_20m,
                    "dG_20m": dG_20m,
                    "close_30m": close_30m,
                    "net": net,
                    "win": int(bool(win)),
                }
            )
            last_fire_ts[tier_label] = now_ts

    return pd.DataFrame(events)


def verdict(win_pct: float, avg_net: float) -> str:
    if win_pct > 50 and avg_net > 10:
        return "ADD_TO_TELEGRAM"
    if win_pct < 50:
        return "HIGH_NET_OK" if avg_net >= 30 else "REJECT"
    return "BORDERLINE"


def summarize(events: pd.DataFrame) -> pd.DataFrame:
    in_range = events[events["bucket"] != "out_of_range"].copy()
    grp = (
        in_range.groupby(["signal", "bucket"], dropna=False)
        .agg(N=("net", "size"), win_rate=("win", "mean"), avg_net=("net", "mean"))
        .reset_index()
    )
    grp["win_pct"] = grp["win_rate"] * 100.0
    grp["verdict"] = grp.apply(lambda r: verdict(float(r["win_pct"]), float(r["avg_net"])), axis=1)
    grp = grp[["signal", "bucket", "N", "win_pct", "avg_net", "verdict"]]
    return grp.sort_values(["signal", "bucket"]).reset_index(drop=True)


def print_table(df: pd.DataFrame) -> None:
    if df.empty:
        print("No events found for T1/S2/L1/S3 with valid 30m lookahead.")
        return
    out = df.copy()
    out["win_pct"] = out["win_pct"].map(lambda x: f"{x:5.1f}%")
    out["avg_net"] = out["avg_net"].map(lambda x: f"{x:+7.2f}")
    print(out.to_string(index=False))


def main() -> None:
    args = parse_args()
    snaps = load_snapshots(args.db)
    events = build_gamma_snap_events(
        snaps,
        cooldown_seconds=args.cooldown_seconds,
        win_threshold=args.win_threshold,
    )

    if events.empty:
        print("No GAMMA_SNAP events found.")
        return

    print("=" * 90)
    print("GAMMA_SNAP + TIME-OF-DAY SLICING (PT)")
    print("Buckets: open 06:30-08:00, mid 08:00-11:00, close 11:00-13:00")
    print("=" * 90)
    print_table(summarize(events))


if __name__ == "__main__":
    main()
