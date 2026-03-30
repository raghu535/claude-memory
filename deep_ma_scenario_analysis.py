#!/usr/bin/env python3
"""Deep multi-timeframe scenario analysis using MA(20/50/200) + GEX context."""

from __future__ import annotations

import argparse
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Iterable, List

import numpy as np
import pandas as pd
import pytz
import yfinance as yf

PT = pytz.timezone("US/Pacific")
UTC = pytz.UTC

HORIZONS_MIN = [5, 15, 30, 60]
HORIZON_THRESH = {5: 2.0, 15: 4.0, 30: 6.0, 60: 8.0}


@dataclass
class Config:
    db_path: str
    out_dir: str
    min_n_coarse: int
    min_n_deep: int
    daily_symbol: str


def parse_args() -> Config:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=r"C:\Code\gex_telegram\gex_data.db")
    parser.add_argument("--out-dir", default="reports")
    parser.add_argument("--min-n-coarse", type=int, default=50)
    parser.add_argument("--min-n-deep", type=int, default=35)
    parser.add_argument("--daily-symbol", default="^GSPC")
    args = parser.parse_args()
    return Config(
        db_path=args.db,
        out_dir=args.out_dir,
        min_n_coarse=args.min_n_coarse,
        min_n_deep=args.min_n_deep,
        daily_symbol=args.daily_symbol,
    )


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
    df = df.drop_duplicates(subset=["date_pt", "timestamp_pt"]).reset_index(drop=True)
    df["timestamp_pt"] = df["timestamp_pt"].astype(float)
    df["price"] = df["curr_price"].astype(float)
    df["gamma_bn"] = df["net_gamma"].astype(float) / 1e9
    df["dt_pt"] = df["timestamp_pt"].map(lambda x: datetime.fromtimestamp(float(x), PT))
    df["mod"] = df["dt_pt"].map(lambda x: x.hour * 60 + x.minute + x.second / 60.0)
    return df


def fetch_daily_mas(symbol: str, start_dt: datetime, end_dt: datetime) -> pd.DataFrame:
    start = (start_dt - timedelta(days=420)).date().isoformat()
    end = (end_dt + timedelta(days=5)).date().isoformat()
    bars = yf.download(
        symbol,
        start=start,
        end=end,
        interval="1d",
        auto_adjust=False,
        progress=False,
        prepost=False,
        threads=False,
    )
    if bars.empty:
        raise RuntimeError(f"No daily bars returned for {symbol}.")
    if isinstance(bars.columns, pd.MultiIndex):
        bars.columns = bars.columns.get_level_values(0)
    daily = pd.DataFrame(index=pd.to_datetime(bars.index))
    daily["daily_close"] = bars["Close"].astype(float)
    daily["d_ma20"] = daily["daily_close"].rolling(20).mean()
    daily["d_ma50"] = daily["daily_close"].rolling(50).mean()
    daily["d_ma200"] = daily["daily_close"].rolling(200).mean()
    daily["d_ma20_slope5"] = daily["d_ma20"] - daily["d_ma20"].shift(5)
    daily["d_ma50_slope5"] = daily["d_ma50"] - daily["d_ma50"].shift(5)
    daily = daily.reset_index()
    first_col = daily.columns[0]
    daily = daily.rename(columns={first_col: "daily_date"})
    daily["daily_date"] = pd.to_datetime(daily["daily_date"]).dt.normalize()
    return daily


def build_intraday_ma_features(df: pd.DataFrame) -> pd.DataFrame:
    s = df.set_index("dt_pt")["price"].sort_index()

    bars30 = s.resample("30min", origin="start_day", offset="6h30min").last().dropna()
    bars1h = s.resample("1h", origin="start_day", offset="6h30min").last().dropna()

    bars30_df = pd.DataFrame({"bar30_close": bars30})
    bars30_df["m30_ma20"] = bars30_df["bar30_close"].rolling(20).mean()
    bars30_df["m30_ma50"] = bars30_df["bar30_close"].rolling(50).mean()
    bars30_df["m30_ma200"] = bars30_df["bar30_close"].rolling(200).mean()

    bars1h_df = pd.DataFrame({"bar1h_close": bars1h})
    bars1h_df["h1_ma20"] = bars1h_df["bar1h_close"].rolling(20).mean()
    bars1h_df["h1_ma50"] = bars1h_df["bar1h_close"].rolling(50).mean()
    bars1h_df["h1_ma200"] = bars1h_df["bar1h_close"].rolling(200).mean()

    left = df.sort_values("dt_pt").copy()

    bars30_reset = bars30_df.reset_index()
    bars30_reset = bars30_reset.rename(columns={bars30_reset.columns[0]: "bar30_ts"})
    left = pd.merge_asof(
        left,
        bars30_reset.sort_values("bar30_ts"),
        left_on="dt_pt",
        right_on="bar30_ts",
        direction="backward",
    )

    bars1h_reset = bars1h_df.reset_index()
    bars1h_reset = bars1h_reset.rename(columns={bars1h_reset.columns[0]: "bar1h_ts"})
    left = pd.merge_asof(
        left.sort_values("dt_pt"),
        bars1h_reset.sort_values("bar1h_ts"),
        left_on="dt_pt",
        right_on="bar1h_ts",
        direction="backward",
    )
    return left


def attach_daily_features(df: pd.DataFrame, daily: pd.DataFrame) -> pd.DataFrame:
    left = df.sort_values("dt_pt").copy()
    left["date_key"] = pd.to_datetime(left["date_pt"]).dt.normalize().astype("datetime64[ns]")
    right = daily.sort_values("daily_date")
    right["daily_date"] = pd.to_datetime(right["daily_date"]).astype("datetime64[ns]")
    merged = pd.merge_asof(
        left.sort_values("date_key"),
        right,
        left_on="date_key",
        right_on="daily_date",
        direction="backward",
        allow_exact_matches=False,
    )
    return merged


def regime_state(price: float, ma20: float, ma50: float, ma200: float) -> str:
    if np.isnan(price) or np.isnan(ma20) or np.isnan(ma50) or np.isnan(ma200):
        return "na"
    if price > ma20 > ma50 > ma200:
        return "bull"
    if price < ma20 < ma50 < ma200:
        return "bear"
    return "mixed"


def gamma_bin(gamma_bn: float) -> str:
    if np.isnan(gamma_bn):
        return "na"
    if gamma_bn >= 10:
        return "strong_pos"
    if gamma_bn >= 3:
        return "pos"
    if gamma_bn > -3:
        return "neutral"
    if gamma_bn > -10:
        return "neg"
    return "strong_neg"


def wall_bin(price: float, put_floor: float, call_wall: float) -> str:
    if np.isnan(price) or np.isnan(put_floor) or np.isnan(call_wall):
        return "na"
    if price >= call_wall + 2:
        return "above_call"
    if abs(price - call_wall) <= 2:
        return "near_call"
    if price <= put_floor - 2:
        return "below_put"
    if abs(price - put_floor) <= 2:
        return "near_put"
    return "between_walls"


def add_state_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["daily_state"] = out.apply(
        lambda r: regime_state(r["price"], r["d_ma20"], r["d_ma50"], r["d_ma200"]), axis=1
    )
    out["h1_state"] = out.apply(
        lambda r: regime_state(r["price"], r["h1_ma20"], r["h1_ma50"], r["h1_ma200"]), axis=1
    )
    out["m30_state"] = out.apply(
        lambda r: regime_state(r["price"], r["m30_ma20"], r["m30_ma50"], r["m30_ma200"]), axis=1
    )
    out["gamma_bucket"] = out["gamma_bn"].map(gamma_bin)
    out["wall_bucket"] = out.apply(
        lambda r: wall_bin(r["price"], r["put_floor"], r["call_wall"]), axis=1
    )
    score_map = {"bear": -1, "mixed": 0, "bull": 1}
    out["align_score"] = (
        out["daily_state"].map(score_map).fillna(0)
        + out["h1_state"].map(score_map).fillna(0)
        + out["m30_state"].map(score_map).fillna(0)
    )
    return out


def compute_intraday_outcomes(df: pd.DataFrame) -> pd.DataFrame:
    frames = []
    for _, g in df.groupby("date_pt", sort=True):
        g = g.sort_values("timestamp_pt").copy().reset_index(drop=True)
        ts = g["timestamp_pt"].to_numpy()
        px = g["price"].to_numpy()
        gg = g["gamma_bn"].to_numpy()
        close_px = float(px[-1])

        recs: List[Dict[str, float]] = []
        for i in range(len(g)):
            row: Dict[str, float] = {}
            now_ts = ts[i]

            for m in [5, 15, 30, 60]:
                t_lb = now_ts - m * 60
                j_lb = int(np.searchsorted(ts, t_lb, side="right") - 1)
                if j_lb >= 0:
                    row[f"dP{m}"] = float(px[i] - px[j_lb])
                    row[f"dG{m}"] = float(gg[i] - gg[j_lb])
                else:
                    row[f"dP{m}"] = np.nan
                    row[f"dG{m}"] = np.nan

                t_fw = now_ts + m * 60
                j_fw = int(np.searchsorted(ts, t_fw, side="right") - 1)
                row[f"r{m}"] = float(px[j_fw] - px[i]) if j_fw > i else np.nan

            row["to_close"] = float(close_px - px[i])
            recs.append(row)

        add = pd.DataFrame(recs)
        frames.append(pd.concat([g, add], axis=1))

    return pd.concat(frames, ignore_index=True)


def build_close_gap_frame(df: pd.DataFrame) -> pd.DataFrame:
    day_rows = []
    for d, g in df.groupby("date_pt", sort=True):
        g = g.sort_values("timestamp_pt").reset_index(drop=True)
        open_cand = g[g["mod"] >= 390]
        close_cand = g[g["mod"] <= 780]
        if open_cand.empty or close_cand.empty:
            continue
        op = open_cand.iloc[0]
        cl = close_cand.iloc[-1]
        day_rows.append(
            {
                "date_pt": str(d),
                "open_px": float(op["price"]),
                "close_px": float(cl["price"]),
                "close_ts": float(cl["timestamp_pt"]),
                "close_gamma_bn": float(cl["gamma_bn"]),
                "close_dist_call": float(cl["call_wall"] - cl["price"]),
                "close_dist_put": float(cl["price"] - cl["put_floor"]),
                "close_above_call": float(cl["price"] - cl["call_wall"]),
                "close_move_day": float(cl["price"] - op["price"]),
                "daily_state": cl["daily_state"],
                "h1_state": cl["h1_state"],
                "m30_state": cl["m30_state"],
                "gamma_bucket": cl["gamma_bucket"],
                "wall_bucket": cl["wall_bucket"],
                "align_score": int(cl["align_score"]),
            }
        )
    day = pd.DataFrame(day_rows).sort_values("date_pt").reset_index(drop=True)
    if len(day) < 2:
        return pd.DataFrame()

    rows = []
    for i in range(len(day) - 1):
        cur = day.iloc[i]
        nxt = day.iloc[i + 1]
        gap = float(nxt["open_px"] - cur["close_px"])
        out = cur.to_dict()
        out["next_date"] = nxt["date_pt"]
        out["next_open_px"] = float(nxt["open_px"])
        out["gap"] = gap
        out["abs_gap"] = abs(gap)
        rows.append(out)
    return pd.DataFrame(rows)


def summarize_scenarios(
    df: pd.DataFrame,
    group_cols: List[str],
    min_n: int,
) -> pd.DataFrame:
    rows = []
    grouped = df.groupby(group_cols, dropna=False)
    for key, s in grouped:
        n = len(s)
        if n < min_n:
            continue
        rec: Dict[str, float] = {}
        if isinstance(key, tuple):
            for c, v in zip(group_cols, key):
                rec[c] = v
        else:
            rec[group_cols[0]] = key
        rec["N"] = n
        for m in HORIZONS_MIN:
            col = f"r{m}"
            r = s[col].dropna()
            if len(r) == 0:
                continue
            thr = HORIZON_THRESH[m]
            rec[f"avg_{col}"] = float(r.mean())
            rec[f"p_up_{col}"] = float((r > 0).mean() * 100)
            rec[f"p_dn_{col}"] = float((r < 0).mean() * 100)
            rec[f"p_big_up_{col}"] = float((r >= thr).mean() * 100)
            rec[f"p_big_dn_{col}"] = float((r <= -thr).mean() * 100)

        tc = s["to_close"].dropna()
        if len(tc) > 0:
            rec["avg_to_close"] = float(tc.mean())
            rec["p_up_to_close"] = float((tc > 0).mean() * 100)
            rec["p_dn_to_close"] = float((tc < 0).mean() * 100)
            rec["p_close_ge_10"] = float((tc >= 10).mean() * 100)
            rec["p_close_le_-10"] = float((tc <= -10).mean() * 100)
        rows.append(rec)
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows).sort_values("N", ascending=False).reset_index(drop=True)
    return out


def summarize_gap_scenarios(df: pd.DataFrame, group_cols: List[str], min_n: int) -> pd.DataFrame:
    rows = []
    grouped = df.groupby(group_cols, dropna=False)
    for key, s in grouped:
        n = len(s)
        if n < min_n:
            continue
        rec: Dict[str, float] = {}
        if isinstance(key, tuple):
            for c, v in zip(group_cols, key):
                rec[c] = v
        else:
            rec[group_cols[0]] = key
        gap = s["gap"]
        rec["N"] = n
        rec["avg_gap"] = float(gap.mean())
        rec["med_gap"] = float(gap.median())
        rec["avg_abs_gap"] = float(s["abs_gap"].mean())
        rec["p_gap_up"] = float((gap > 0).mean() * 100)
        rec["p_gap_dn"] = float((gap < 0).mean() * 100)
        rec["p_abs_gap_ge_5"] = float((s["abs_gap"] >= 5).mean() * 100)
        rec["p_abs_gap_ge_10"] = float((s["abs_gap"] >= 10).mean() * 100)
        rec["p_abs_gap_ge_20"] = float((s["abs_gap"] >= 20).mean() * 100)
        rows.append(rec)
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values("N", ascending=False).reset_index(drop=True)


def preclose_anchor_accuracy(df: pd.DataFrame) -> pd.DataFrame:
    leads = [60, 45, 30, 20, 15, 10, 5, 3]
    rows = []
    for d, g in df.groupby("date_pt", sort=True):
        g = g.sort_values("timestamp_pt").reset_index(drop=True)
        close_cand = g[g["mod"] <= 780]
        if close_cand.empty:
            continue
        close = close_cand.iloc[-1]
        close_px = float(close["price"])
        close_mod = float(close["mod"])
        if close_mod < 740:
            continue
        for lead in leads:
            target_mod = 780 - lead
            cand = g[(g["mod"] >= target_mod - 8) & (g["mod"] <= target_mod + 8)]
            if cand.empty:
                continue
            i = (cand["mod"] - target_mod).abs().idxmin()
            a = g.loc[i]
            if float(a["mod"]) >= close_mod:
                continue
            err = close_px - float(a["price"])
            rows.append(
                {
                    "date_pt": d,
                    "lead_min": lead,
                    "abs_err": abs(err),
                    "err": err,
                    "daily_state": a["daily_state"],
                    "h1_state": a["h1_state"],
                    "m30_state": a["m30_state"],
                }
            )
    if not rows:
        return pd.DataFrame()
    out = pd.DataFrame(rows)
    summary = (
        out.groupby("lead_min")
        .agg(
            samples=("err", "size"),
            mae=("abs_err", "mean"),
            rmse=("err", lambda s: float(np.sqrt(np.mean(np.square(s))))),
            p_within_2=("abs_err", lambda s: float((s <= 2).mean() * 100)),
            p_within_5=("abs_err", lambda s: float((s <= 5).mean() * 100)),
            p_within_10=("abs_err", lambda s: float((s <= 10).mean() * 100)),
        )
        .reset_index()
        .sort_values("lead_min")
    )
    return summary


def format_pct(v: float) -> str:
    return f"{v:5.1f}%"


def print_table(df: pd.DataFrame, cols: List[str], title: str, limit: int = 20) -> None:
    print("\n" + title)
    if df.empty:
        print("  (no rows)")
        return
    view = df[cols].head(limit).copy()
    for c in view.columns:
        if c.startswith("p_"):
            view[c] = view[c].map(format_pct)
        if c.startswith("avg_") or c.endswith("_gap") or c.endswith("_close"):
            if view[c].dtype.kind in "f":
                view[c] = view[c].map(lambda x: f"{x:+7.2f}")
    print(view.to_string(index=False))


def run(cfg: Config) -> None:
    out_dir = Path(cfg.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    df = load_snapshots(cfg.db_path)
    print(f"Loaded snapshots: {len(df)}")
    print(f"Date range: {df['date_pt'].min()} -> {df['date_pt'].max()}")

    daily = fetch_daily_mas(cfg.daily_symbol, df["dt_pt"].min(), df["dt_pt"].max())
    df = build_intraday_ma_features(df)
    df = attach_daily_features(df, daily)
    df = add_state_columns(df)
    df = compute_intraday_outcomes(df)

    valid = df[
        (df["daily_state"] != "na") & (df["h1_state"] != "na") & (df["m30_state"] != "na")
    ].copy()
    print(f"Valid rows with all MA states: {len(valid)}")

    # Coarse scenarios: timeframe-only
    coarse_cols = ["daily_state", "h1_state", "m30_state", "align_score"]
    coarse = summarize_scenarios(valid, coarse_cols, min_n=cfg.min_n_coarse)
    coarse.to_csv(out_dir / "ma_scenarios_intraday_coarse.csv", index=False)

    # Deep scenarios: timeframe + gamma + wall
    deep_cols = ["daily_state", "h1_state", "m30_state", "gamma_bucket", "wall_bucket", "align_score"]
    deep = summarize_scenarios(valid, deep_cols, min_n=cfg.min_n_deep)
    deep.to_csv(out_dir / "ma_scenarios_intraday_deep.csv", index=False)

    # Late-session scenarios for pre-close execution windows.
    late = valid[(valid["mod"] >= 11 * 60) & (valid["mod"] <= 12 * 60 + 58)].copy()
    late_coarse = summarize_scenarios(late, coarse_cols, min_n=max(25, cfg.min_n_coarse // 2))
    late_deep = summarize_scenarios(late, deep_cols, min_n=max(18, cfg.min_n_deep // 2))
    late_coarse.to_csv(out_dir / "ma_scenarios_late_coarse.csv", index=False)
    late_deep.to_csv(out_dir / "ma_scenarios_late_deep.csv", index=False)

    # Gap scenarios from close state
    gap_df = build_close_gap_frame(valid)
    gap_coarse = summarize_gap_scenarios(gap_df, coarse_cols, min_n=16)
    gap_deep = summarize_gap_scenarios(gap_df, deep_cols, min_n=6)
    gap_df.to_csv(out_dir / "ma_gap_raw_pairs.csv", index=False)
    gap_coarse.to_csv(out_dir / "ma_gap_scenarios_coarse.csv", index=False)
    gap_deep.to_csv(out_dir / "ma_gap_scenarios_deep.csv", index=False)

    # Pre-close anchor accuracy
    anchor = preclose_anchor_accuracy(valid)
    anchor.to_csv(out_dir / "ma_preclose_anchor_accuracy.csv", index=False)

    # Current state
    cur = valid.sort_values("timestamp_pt").iloc[-1]
    cur_key = {
        "daily_state": cur["daily_state"],
        "h1_state": cur["h1_state"],
        "m30_state": cur["m30_state"],
        "gamma_bucket": cur["gamma_bucket"],
        "wall_bucket": cur["wall_bucket"],
        "align_score": int(cur["align_score"]),
    }
    cur_match = deep.copy()
    for k, v in cur_key.items():
        if k in cur_match.columns:
            cur_match = cur_match[cur_match[k] == v]
    if cur_match.empty:
        # fallback coarse
        cur_match = coarse[
            (coarse["daily_state"] == cur["daily_state"])
            & (coarse["h1_state"] == cur["h1_state"])
            & (coarse["m30_state"] == cur["m30_state"])
            & (coarse["align_score"] == int(cur["align_score"]))
        ]

    # console summary
    print("\nCurrent state")
    print(
        f"  {cur['dt_pt']} | price {cur['price']:.2f} | gamma {cur['gamma_bn']:+.2f}Bn | "
        f"daily/h1/m30={cur['daily_state']}/{cur['h1_state']}/{cur['m30_state']} | "
        f"gamma={cur['gamma_bucket']} | wall={cur['wall_bucket']} | align={int(cur['align_score'])}"
    )

    print_table(
        coarse.sort_values("N", ascending=False),
        [
            "daily_state",
            "h1_state",
            "m30_state",
            "align_score",
            "N",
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
        "Top Coarse Intraday Scenarios (by sample size)",
        limit=20,
    )

    print_table(
        deep.sort_values("N", ascending=False),
        [
            "daily_state",
            "h1_state",
            "m30_state",
            "gamma_bucket",
            "wall_bucket",
            "align_score",
            "N",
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
        "Top Deep Intraday Scenarios (by sample size)",
        limit=25,
    )

    print_table(
        late_coarse.sort_values("N", ascending=False),
        [
            "daily_state",
            "h1_state",
            "m30_state",
            "align_score",
            "N",
            "avg_r5",
            "p_up_r5",
            "p_dn_r5",
            "avg_r15",
            "p_up_r15",
            "p_dn_r15",
            "avg_r30",
            "p_up_r30",
            "p_dn_r30",
            "avg_to_close",
            "p_up_to_close",
            "p_dn_to_close",
        ],
        "Late Session Scenarios (Coarse, 11:00-12:58 PT)",
        limit=20,
    )

    print_table(
        late_deep.sort_values("N", ascending=False),
        [
            "daily_state",
            "h1_state",
            "m30_state",
            "gamma_bucket",
            "wall_bucket",
            "align_score",
            "N",
            "avg_r5",
            "p_up_r5",
            "p_dn_r5",
            "avg_r15",
            "p_up_r15",
            "p_dn_r15",
            "avg_r30",
            "p_up_r30",
            "p_dn_r30",
            "avg_to_close",
            "p_up_to_close",
            "p_dn_to_close",
        ],
        "Late Session Scenarios (Deep, 11:00-12:58 PT)",
        limit=25,
    )

    print_table(
        gap_coarse.sort_values("N", ascending=False),
        [
            "daily_state",
            "h1_state",
            "m30_state",
            "align_score",
            "N",
            "avg_gap",
            "med_gap",
            "avg_abs_gap",
            "p_gap_up",
            "p_gap_dn",
            "p_abs_gap_ge_10",
            "p_abs_gap_ge_20",
        ],
        "Gap Scenarios (Coarse)",
        limit=20,
    )

    print_table(
        anchor.sort_values("lead_min"),
        ["lead_min", "samples", "mae", "rmse", "p_within_2", "p_within_5", "p_within_10"],
        "Pre-Close Anchor Accuracy",
        limit=20,
    )

    if not cur_match.empty:
        print_table(
            cur_match.sort_values("N", ascending=False),
            [
                c
                for c in [
                    "daily_state",
                    "h1_state",
                    "m30_state",
                    "gamma_bucket",
                    "wall_bucket",
                    "align_score",
                    "N",
                    "avg_r5",
                    "avg_r15",
                    "avg_r30",
                    "avg_r60",
                    "avg_to_close",
                    "p_up_r5",
                    "p_dn_r5",
                    "p_up_r15",
                    "p_dn_r15",
                    "p_up_r30",
                    "p_dn_r30",
                    "p_up_r60",
                    "p_dn_r60",
                    "p_up_to_close",
                    "p_dn_to_close",
                ]
                if c in cur_match.columns
            ],
            "Current-State Match Scenario",
            limit=5,
        )
    else:
        print("\nCurrent-State Match Scenario\n  (no matching scenario with minimum sample filters)")

    print("\nSaved reports:")
    for p in [
        "ma_scenarios_intraday_coarse.csv",
        "ma_scenarios_intraday_deep.csv",
        "ma_scenarios_late_coarse.csv",
        "ma_scenarios_late_deep.csv",
        "ma_gap_raw_pairs.csv",
        "ma_gap_scenarios_coarse.csv",
        "ma_gap_scenarios_deep.csv",
        "ma_preclose_anchor_accuracy.csv",
    ]:
        print(f"  {out_dir / p}")


def main() -> None:
    cfg = parse_args()
    run(cfg)


if __name__ == "__main__":
    main()
