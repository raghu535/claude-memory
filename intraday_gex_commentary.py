#!/usr/bin/env python3
"""Generate intraday GEX regime commentary from SQLite snapshots."""

from __future__ import annotations

import argparse
import json
import sqlite3
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db", default=r"C:\Code\gex_telegram\gex_data.db", help="Path to sqlite DB")
    p.add_argument("--date", default=None, help="PT date YYYY-MM-DD (default: latest date in DB)")
    p.add_argument("--start-time", default="06:30:00", help="Start time PT (HH:MM:SS)")
    p.add_argument("--end-time", default="12:30:00", help="End time PT (HH:MM:SS)")
    p.add_argument("--session-tag", default="RTH", help="Session tag filter (default: RTH)")
    p.add_argument("--swing-threshold", type=float, default=20.0, help="Minimum swing size for key swings")
    p.add_argument("--json", action="store_true", help="Emit JSON payload")
    return p.parse_args()


def _safe_float(x: float) -> float:
    if pd.isna(x):
        return float("nan")
    return float(x)


def load_snapshots(db_path: str, date_pt: str | None, session_tag: str) -> Tuple[str, pd.DataFrame]:
    conn = sqlite3.connect(db_path)
    if date_pt is None:
        date_pt = pd.read_sql_query("SELECT MAX(date_pt) d FROM gex_snapshots", conn)["d"].iloc[0]

    query = """
        SELECT date_pt, time_pt, timestamp_pt, curr_price, net_gamma, put_floor, call_wall, session_tag
        FROM gex_snapshots
        WHERE date_pt = ?
          AND (? = '' OR session_tag = ?)
        ORDER BY timestamp_pt
    """
    df = pd.read_sql_query(query, conn, params=[date_pt, session_tag, session_tag])
    conn.close()
    if df.empty:
        return date_pt, df

    for c in ["timestamp_pt", "curr_price", "net_gamma", "put_floor", "call_wall"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    # Dedup noisy rows at same timestamp.
    df = (
        df.groupby("timestamp_pt", as_index=False)
        .agg(
            date_pt=("date_pt", "last"),
            time_pt=("time_pt", "last"),
            curr_price=("curr_price", "last"),
            net_gamma=("net_gamma", "mean"),
            put_floor=("put_floor", "last"),
            call_wall=("call_wall", "last"),
            session_tag=("session_tag", "last"),
        )
        .sort_values("timestamp_pt")
        .reset_index(drop=True)
    )
    return date_pt, df


def filter_window(df: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    return df[(df["time_pt"] >= start) & (df["time_pt"] <= end)].copy().reset_index(drop=True)


def session_summary(df: pd.DataFrame) -> Dict[str, float]:
    ng = df["net_gamma"] / 1e9
    px = df["curr_price"]
    ts = df["timestamp_pt"]
    t_hours = (ts - ts.iloc[0]) / 3600.0
    slope = float(np.polyfit(t_hours, ng, 1)[0]) if len(df) >= 3 and t_hours.iloc[-1] > 0 else 0.0
    sign = np.sign(ng.replace(0, np.nan).dropna().to_numpy())
    flips = int(np.sum(sign[1:] * sign[:-1] < 0)) if len(sign) >= 2 else 0

    near_floor = (px - df["put_floor"]).abs() <= 3
    near_wall = (px - df["call_wall"]).abs() <= 3
    between = (px >= df["put_floor"]) & (px <= df["call_wall"])

    dpx = px.diff().fillna(0.0)
    stale_px_ratio = float((dpx.abs() < 1e-9).mean() * 100.0)
    dng = ng.diff().fillna(0.0)
    stale_ng_ratio = float((dng.abs() < 1e-9).mean() * 100.0)
    ts_np = ts.to_numpy(dtype=float)
    px_np = px.to_numpy(dtype=float)
    artifact_cnt = 0
    for i in range(len(px_np) - 2):
        if ts_np[i + 2] - ts_np[i] > 180:
            continue
        if abs(px_np[i + 1] - px_np[i]) < 20:
            continue
        if abs(px_np[i + 2] - px_np[i + 1]) < 20:
            continue
        if abs(px_np[i + 2] - px_np[i]) <= 2:
            artifact_cnt += 1
    px_rounded = pd.Series(px_np).round(2)
    px_mode_pct = float(px_rounded.value_counts(normalize=True).iloc[0] * 100.0) if len(px_rounded) else 0.0
    px_mode_value = float(px_rounded.mode().iloc[0]) if len(px_rounded) else float("nan")

    return {
        "rows": int(len(df)),
        "open": _safe_float(px.iloc[0]),
        "last": _safe_float(px.iloc[-1]),
        "chg": _safe_float(px.iloc[-1] - px.iloc[0]),
        "high": _safe_float(px.max()),
        "low": _safe_float(px.min()),
        "range": _safe_float(px.max() - px.min()),
        "ng_first": _safe_float(ng.iloc[0]),
        "ng_last": _safe_float(ng.iloc[-1]),
        "ng_mean": _safe_float(ng.mean()),
        "ng_min": _safe_float(ng.min()),
        "ng_max": _safe_float(ng.max()),
        "ng_slope_per_hr": slope,
        "ng_sign_flips": flips,
        "near_floor_pct": float(near_floor.mean() * 100.0),
        "near_wall_pct": float(near_wall.mean() * 100.0),
        "between_levels_pct": float(between.mean() * 100.0),
        "floor_shift_count": int((df["put_floor"].diff().fillna(0.0) != 0).sum()),
        "wall_shift_count": int((df["call_wall"].diff().fillna(0.0) != 0).sum()),
        "stale_px_ratio": stale_px_ratio,
        "stale_ng_ratio": stale_ng_ratio,
        "roundtrip_artifact_count": artifact_cnt,
        "dominant_price_pct": px_mode_pct,
        "dominant_price": px_mode_value,
    }


def bucket_table(df: pd.DataFrame) -> pd.DataFrame:
    buckets = [
        ("open_0630_0700", "06:30:00", "07:00:00"),
        ("early_0700_0830", "07:00:00", "08:30:00"),
        ("mid_0830_1000", "08:30:00", "10:00:00"),
        ("power_1000_1030", "10:00:00", "10:30:00"),
        ("late_1100_1230", "11:00:00", "12:30:00"),
    ]
    rows: List[Dict[str, float]] = []
    for name, a, b in buckets:
        w = df[(df["time_pt"] >= a) & (df["time_pt"] < b)].copy()
        if w.empty:
            continue
        ng = w["net_gamma"] / 1e9
        rows.append(
            {
                "bucket": name,
                "N": len(w),
                "open": float(w["curr_price"].iloc[0]),
                "close": float(w["curr_price"].iloc[-1]),
                "chg": float(w["curr_price"].iloc[-1] - w["curr_price"].iloc[0]),
                "range": float(w["curr_price"].max() - w["curr_price"].min()),
                "ng_mean": float(ng.mean()),
                "ng_min": float(ng.min()),
                "ng_max": float(ng.max()),
            }
        )
    return pd.DataFrame(rows)


def key_swings(df: pd.DataFrame, threshold: float) -> pd.DataFrame:
    px = df["curr_price"].to_numpy(dtype=float)
    ts = df["timestamp_pt"].to_numpy(dtype=float)
    t = df["time_pt"].astype(str).to_numpy()
    px_round = pd.Series(px).round(2)
    freq = px_round.value_counts(normalize=True)
    anchors = set(freq[freq >= 0.10].index.tolist())
    out = []
    for i in range(1, len(px)):
        # Skip obvious A-B-A roundtrip artifacts.
        if 0 < i < len(px) - 1:
            if (
                (ts[i + 1] - ts[i - 1]) <= 180
                and abs(px[i] - px[i - 1]) >= threshold
                and abs(px[i + 1] - px[i]) >= threshold
                and abs(px[i + 1] - px[i - 1]) <= 2
            ):
                continue
        move = float(px[i] - px[i - 1])
        if abs(move) < threshold:
            continue
        if round(px[i - 1], 2) in anchors or round(px[i], 2) in anchors:
            continue
        dt_min = max((ts[i] - ts[i - 1]) / 60.0, 1e-9)
        out.append(
            {
                "time_from": t[i - 1],
                "time_to": t[i],
                "move": move,
                "speed_pts_per_min": move / dt_min,
                "from_px": float(px[i - 1]),
                "to_px": float(px[i]),
            }
        )
    if not out:
        return pd.DataFrame(columns=["time_from", "time_to", "move", "speed_pts_per_min", "from_px", "to_px"])
    return pd.DataFrame(out).sort_values("move", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)


def top_rolling_range_window(df: pd.DataFrame, minutes: int) -> Dict[str, float]:
    ts = df["timestamp_pt"].to_numpy(dtype=float)
    px = df["curr_price"].to_numpy(dtype=float)
    t = df["time_pt"].astype(str).to_numpy()
    if len(df) < 3:
        return {"window_min": minutes, "range": float("nan"), "start_time": "", "end_time": ""}

    best = {"range": -1.0, "start_time": "", "end_time": ""}
    for i in range(len(px)):
        j = int(np.searchsorted(ts, ts[i] + minutes * 60.0, side="right"))
        if j - i < 2:
            continue
        r = float(np.max(px[i:j]) - np.min(px[i:j]))
        if r > best["range"]:
            best = {"range": r, "start_time": t[i], "end_time": t[j - 1]}
    return {"window_min": minutes, **best}


def commentary(summary: Dict[str, float], roll10: Dict[str, float], roll30: Dict[str, float]) -> List[str]:
    lines: List[str] = []

    if summary["ng_mean"] >= 8:
        regime = "Strong +Gamma"
        behavior = "dealer pin/chop with fast reversions around walls"
    elif summary["ng_mean"] >= 3:
        regime = "Moderate +Gamma"
        behavior = "mean reversion dominates, momentum legs fade faster"
    elif summary["ng_mean"] <= -5:
        regime = "Negative Gamma"
        behavior = "dealer amplification, trend extension risk high"
    else:
        regime = "Neutral/Mixed Gamma"
        behavior = "direction less stable; rely on local level reactions"

    lines.append(f"Regime: {regime} ({summary['ng_min']:+.2f} to {summary['ng_max']:+.2f} Bn), {behavior}.")

    slope = summary["ng_slope_per_hr"]
    if slope > 2:
        lines.append(f"Gamma trend: rising fast (+{slope:.2f} Bn/hr), favor pullback longs over breakout shorts.")
    elif slope < -2:
        lines.append(f"Gamma trend: falling fast ({slope:.2f} Bn/hr), upside fades are weaker than downside continuation.")
    else:
        lines.append(f"Gamma trend: mostly flat ({slope:+.2f} Bn/hr), intraday edge comes from level tags and timing.")

    if summary["near_wall_pct"] > summary["near_floor_pct"] + 10:
        lines.append("Level behavior: price interacted with call walls more than put floors; upside magnets dominated.")
    elif summary["near_floor_pct"] > summary["near_wall_pct"] + 10:
        lines.append("Level behavior: price interacted with put floors more than call walls; downside support tests dominated.")
    else:
        lines.append("Level behavior: floor/wall interaction balanced; two-sided auction.")

    lines.append(
        f"Volatility hotspots: best 10m range {roll10['range']:.2f} pts ({roll10['start_time']}->{roll10['end_time']}), "
        f"best 30m range {roll30['range']:.2f} pts ({roll30['start_time']}->{roll30['end_time']})."
    )

    if summary["stale_px_ratio"] > 15:
        lines.append(
            f"Data quality caution: {summary['stale_px_ratio']:.1f}% unchanged prints in selected window; "
            "treat micro-trigger precision as lower confidence."
        )
    if summary.get("roundtrip_artifact_count", 0) >= 5:
        lines.append(
            f"Data quality caution: detected {summary['roundtrip_artifact_count']} rapid roundtrip prints "
            "(A-B-A), likely feed microstructure artifacts."
        )
    if summary.get("dominant_price_pct", 0) >= 12:
        lines.append(
            f"Data quality caution: dominant repeated print at {summary['dominant_price']:.2f} "
            f"({summary['dominant_price_pct']:.1f}% of rows)."
        )
    return lines


def print_outputs(
    date_pt: str,
    summary: Dict[str, float],
    buckets: pd.DataFrame,
    swings: pd.DataFrame,
    lines: List[str],
    as_json: bool,
) -> None:
    payload = {
        "date_pt": date_pt,
        "summary": summary,
        "commentary": lines,
        "buckets": buckets.to_dict(orient="records"),
        "key_swings": swings.head(10).to_dict(orient="records"),
    }

    if as_json:
        print(json.dumps(payload, indent=2))
        return

    print("=" * 94)
    print(f"GEX INTRADAY COMMENTARY | {date_pt}")
    print("=" * 94)
    print(
        f"Rows={summary['rows']} | Open={summary['open']:.2f} Last={summary['last']:.2f} "
        f"Chg={summary['chg']:+.2f} Range={summary['range']:.2f}"
    )
    print(
        f"Gamma(Bn): first={summary['ng_first']:+.2f} last={summary['ng_last']:+.2f} "
        f"mean={summary['ng_mean']:+.2f} min={summary['ng_min']:+.2f} max={summary['ng_max']:+.2f}"
    )
    print(
        f"Level interaction: near_floor={summary['near_floor_pct']:.1f}% near_wall={summary['near_wall_pct']:.1f}% "
        f"between_levels={summary['between_levels_pct']:.1f}% | floor_shifts={summary['floor_shift_count']} "
        f"wall_shifts={summary['wall_shift_count']}"
    )
    print(
        f"Data quality: stale_px={summary['stale_px_ratio']:.1f}% stale_gamma={summary['stale_ng_ratio']:.1f}% "
        f"sign_flips={summary['ng_sign_flips']} roundtrip_artifacts={summary['roundtrip_artifact_count']} "
        f"dominant_px={summary['dominant_price']:.2f} ({summary['dominant_price_pct']:.1f}%)"
    )

    if not buckets.empty:
        d = buckets.copy()
        d["chg"] = d["chg"].map(lambda x: f"{x:+.2f}")
        d["range"] = d["range"].map(lambda x: f"{x:.2f}")
        d["ng_mean"] = d["ng_mean"].map(lambda x: f"{x:+.2f}")
        d["ng_min"] = d["ng_min"].map(lambda x: f"{x:+.2f}")
        d["ng_max"] = d["ng_max"].map(lambda x: f"{x:+.2f}")
        print("\nBucket stats:")
        print(d.to_string(index=False))

    if not swings.empty:
        s = swings.head(10).copy()
        s["move"] = s["move"].map(lambda x: f"{x:+.2f}")
        s["speed_pts_per_min"] = s["speed_pts_per_min"].map(lambda x: f"{x:+.2f}")
        s["from_px"] = s["from_px"].map(lambda x: f"{x:.2f}")
        s["to_px"] = s["to_px"].map(lambda x: f"{x:.2f}")
        print("\nKey swings:")
        print(s.to_string(index=False))

    print("\nCommentary:")
    for ln in lines:
        print(f"- {ln}")


def main() -> None:
    args = parse_args()
    date_pt, raw = load_snapshots(args.db, args.date, args.session_tag)
    if raw.empty:
        print("No rows found for requested date/session.")
        return

    df = filter_window(raw, args.start_time, args.end_time)
    if df.empty:
        print("No rows found in requested time window.")
        return

    summary = session_summary(df)
    buckets = bucket_table(df)
    swings = key_swings(df, threshold=args.swing_threshold)
    roll10 = top_rolling_range_window(df, 10)
    roll30 = top_rolling_range_window(df, 30)
    lines = commentary(summary, roll10, roll30)
    print_outputs(date_pt, summary, buckets, swings, lines, args.json)


if __name__ == "__main__":
    main()
