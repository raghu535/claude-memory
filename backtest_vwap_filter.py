#!/usr/bin/env python3
"""Backtest GAMMA_SNAP signals with SPY 5m session VWAP overlay."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timedelta

import pandas as pd
import pytz
import yfinance as yf

PT = pytz.timezone("US/Pacific")
UTC = pytz.UTC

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
    parser.add_argument("--symbol", default="SPY", help="Ticker for VWAP overlay")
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

            events.append(
                {
                    "signal": SIGNAL_NAME[tier_label],
                    "tier": tier_label,
                    "side": side,
                    "date_pt": s["date_pt"],
                    "time_pt": s["time_pt"],
                    "timestamp_pt": now_ts,
                    "event_dt_pt": datetime.fromtimestamp(now_ts, PT),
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


def fetch_spy_5m_with_vwap(symbol: str, start_pt: datetime, end_pt: datetime) -> pd.DataFrame:
    start = (start_pt - timedelta(days=2)).astimezone(UTC).date().isoformat()
    end = (end_pt + timedelta(days=2)).astimezone(UTC).date().isoformat()
    bars = yf.download(
        symbol,
        start=start,
        end=end,
        interval="5m",
        auto_adjust=False,
        progress=False,
        prepost=False,
        threads=False,
    )
    if bars.empty:
        raise RuntimeError(f"No 5m bars returned for {symbol}.")

    if isinstance(bars.columns, pd.MultiIndex):
        bars.columns = bars.columns.get_level_values(0)

    if bars.index.tz is None:
        bars.index = bars.index.tz_localize("UTC")
    bars.index = bars.index.tz_convert(PT)
    bars = bars.sort_index()

    bars["pt_date"] = bars.index.date
    tp = (bars["High"] + bars["Low"] + bars["Close"]) / 3.0
    bars["cum_pv"] = (tp * bars["Volume"]).groupby(bars["pt_date"]).cumsum()
    bars["cum_v"] = bars["Volume"].groupby(bars["pt_date"]).cumsum()
    bars["vwap"] = bars["cum_pv"] / bars["cum_v"]
    bars["bar_ts_s"] = bars.index.map(lambda x: int(x.timestamp())).astype("int64")
    return bars[["Close", "vwap", "bar_ts_s"]]


def add_vwap_tags(events: pd.DataFrame, bars: pd.DataFrame) -> pd.DataFrame:
    out = events.sort_values("event_dt_pt").copy()
    out["event_ts_s"] = out["timestamp_pt"].astype("int64")
    right = bars.reset_index().rename(columns={"index": "bar_time"}).sort_values("bar_ts_s")

    merged = pd.merge_asof(
        out.sort_values("event_ts_s"),
        right[["bar_ts_s", "Close", "vwap"]],
        left_on="event_ts_s",
        right_on="bar_ts_s",
        direction="backward",
        tolerance=30 * 60,
    )
    merged["vwap_tag"] = merged.apply(
        lambda r: "no_data"
        if pd.isna(r["vwap"]) or pd.isna(r["Close"])
        else ("above_vwap" if r["Close"] >= r["vwap"] else "below_vwap"),
        axis=1,
    )
    return merged


def verdict(win_pct: float, avg_net: float) -> str:
    if win_pct > 50 and avg_net > 10:
        return "ADD_TO_TELEGRAM"
    if win_pct < 50:
        return "HIGH_NET_OK" if avg_net >= 30 else "REJECT"
    return "BORDERLINE"


def summarize(events: pd.DataFrame) -> pd.DataFrame:
    grp = (
        events.groupby(["signal", "vwap_tag"], dropna=False)
        .agg(N=("net", "size"), win_rate=("win", "mean"), avg_net=("net", "mean"))
        .reset_index()
    )
    grp["win_pct"] = grp["win_rate"] * 100.0
    grp["verdict"] = grp.apply(lambda r: verdict(float(r["win_pct"]), float(r["avg_net"])), axis=1)
    grp = grp[["signal", "vwap_tag", "N", "win_pct", "avg_net", "verdict"]]
    return grp.sort_values(["signal", "vwap_tag"]).reset_index(drop=True)


def print_table(df: pd.DataFrame) -> None:
    if df.empty:
        print("No events found for T1/S2/L1/S3 with valid 30m lookahead.")
        return
    out = df.copy()
    out["win_pct"] = out["win_pct"].map(lambda x: f"{x:5.1f}%")
    out["avg_net"] = out["avg_net"].map(lambda x: f"{x:+7.2f}")
    print(out.to_string(index=False))


def print_t1_comparison(events: pd.DataFrame) -> None:
    t1 = events[(events["tier"] == "T1") & (events["vwap_tag"].isin(["below_vwap", "above_vwap"]))]
    if t1.empty:
        print("\nT1 LONG comparison: no matching events with VWAP data.")
        return
    comp = (
        t1.groupby("vwap_tag")
        .agg(N=("net", "size"), win_rate=("win", "mean"), avg_net=("net", "mean"))
        .reset_index()
    )
    comp["win_pct"] = comp["win_rate"] * 100.0
    comp["win_pct"] = comp["win_pct"].map(lambda x: f"{x:5.1f}%")
    comp["avg_net"] = comp["avg_net"].map(lambda x: f"{x:+7.2f}")
    print("\nT1 LONG: below VWAP vs above VWAP")
    print(comp[["vwap_tag", "N", "win_pct", "avg_net"]].to_string(index=False))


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

    start_pt = events["event_dt_pt"].min()
    end_pt = events["event_dt_pt"].max()
    bars = fetch_spy_5m_with_vwap(args.symbol, start_pt, end_pt)
    tagged = add_vwap_tags(events, bars)

    print("=" * 90)
    print("GAMMA_SNAP + SESSION VWAP FILTER")
    print("Rows = signal + VWAP side at trigger time")
    print("=" * 90)
    print_table(summarize(tagged))
    print_t1_comparison(tagged)


if __name__ == "__main__":
    main()
