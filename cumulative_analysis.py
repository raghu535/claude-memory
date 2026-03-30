import sqlite3, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

db = sqlite3.connect(r"C:\Code1\options-pro-with-patterns-diagnostics\backend\options_pro.db")
db.row_factory = sqlite3.Row

cols = [r[1] for r in db.execute("PRAGMA table_info(combined_daily)").fetchall()]
print("=== combined_daily columns ===")
print(cols)

dates = db.execute("SELECT MIN(upload_date), MAX(upload_date), COUNT(DISTINCT upload_date) FROM combined_daily").fetchone()
print(f"\nDate range: {dates[0]} to {dates[1]}, {dates[2]} distinct dates")

test_stocks = ["MU", "SNDK", "WDC", "CRWD", "WDAY", "NOW"]
for sym in test_stocks:
    rows = db.execute("""
        SELECT upload_date, premium_imbalance, delta_conviction, 
               mc_call_premium, mc_put_premium,
               uw_whale_count, uw_bullish_pct, uw_total_premium,
               long_score, short_score, signal, dir_1d
        FROM combined_daily 
        WHERE symbol = ? 
        ORDER BY upload_date
    """, (sym,)).fetchall()
    print(f"\n=== {sym} ({len(rows)} days) ===")
    for r in rows:
        pi = r["premium_imbalance"] or 0
        dc = r["delta_conviction"] or 0
        call_p = r["mc_call_premium"] or 0
        put_p = r["mc_put_premium"] or 0
        whales = r["uw_whale_count"] or 0
        bull_pct = r["uw_bullish_pct"] or 0
        ls = r["long_score"] or 0
        ss = r["short_score"] or 0
        sig = r["signal"] or "NONE"
        dirn = r["dir_1d"] or "NONE"
        print(f"  {r['upload_date']} | PI={pi:+.3f} DC={dc:.3f} | CallP={call_p:,.0f} PutP={put_p:,.0f} | Whales={whales} Bull%={bull_pct:.0f}% | L={ls:.0f} S={ss:.0f} | {sig} -> {dirn}")

print("\n\n=== HEAVY CALL PREMIUM EVENTS (top 5% by call premium per symbol) ===")
rows = db.execute("""
    WITH ranked AS (
        SELECT symbol, upload_date, mc_call_premium, mc_put_premium,
               premium_imbalance, delta_conviction, dir_1d, signal,
               NTILE(20) OVER (PARTITION BY symbol ORDER BY mc_call_premium) as pctile
        FROM combined_daily
        WHERE mc_call_premium > 0
    )
    SELECT symbol, upload_date, mc_call_premium, mc_put_premium, 
           premium_imbalance, delta_conviction, dir_1d, signal
    FROM ranked 
    WHERE pctile = 20
    ORDER BY mc_call_premium DESC
    LIMIT 50
""").fetchall()
print(f"Found {len(rows)} heavy call premium events")
for r in rows:
    print(f"  {r['symbol']} {r['upload_date']} | CallPrem={r['mc_call_premium']:,.0f} PutPrem={r['mc_put_premium']:,.0f} | PI={r['premium_imbalance'] or 0:+.3f} DC={r['delta_conviction'] or 0:.3f} | {r['signal']} -> {r['dir_1d']}")

print("\n\n=== HEAVY CALL PREMIUM -> OUTCOMES ===")
results = db.execute("""
    WITH heavy_calls AS (
        SELECT cd.symbol, cd.upload_date, cd.mc_call_premium, cd.premium_imbalance, cd.dir_1d
        FROM combined_daily cd
        WHERE cd.mc_call_premium > 0
        AND cd.mc_call_premium > (
            SELECT AVG(mc_call_premium) + 1.5 * 
                   (MAX(mc_call_premium) - AVG(mc_call_premium)) * 0.5
            FROM combined_daily cd2 
            WHERE cd2.symbol = cd.symbol AND cd2.mc_call_premium > 0
        )
    )
    SELECT hc.symbol, hc.upload_date, hc.mc_call_premium, hc.premium_imbalance, hc.dir_1d,
           ot.pct_1d, ot.pct_3d, ot.pct_5d, ot.outcome_5d
    FROM heavy_calls hc
    JOIN outcome_tracking ot ON hc.symbol = ot.symbol AND hc.upload_date = ot.signal_date
    ORDER BY hc.mc_call_premium DESC
    LIMIT 80
""").fetchall()
print(f"Found {len(results)} with outcomes")
up_5d = 0
down_5d = 0
total_5d_ret = 0
for r in results:
    p5 = r["pct_5d"] or 0
    total_5d_ret += p5
    if p5 > 0: up_5d += 1
    else: down_5d += 1
    print(f"  {r['symbol']} {r['upload_date']} | CallPrem={r['mc_call_premium']:,.0f} PI={r['premium_imbalance'] or 0:+.3f} Dir={r['dir_1d']} | 1D={r['pct_1d'] or 0:+.2f}% 3D={r['pct_3d'] or 0:+.2f}% 5D={p5:+.2f}% Out={r['outcome_5d']}")

if len(results) > 0:
    print(f"\nHeavy Call Premium Summary:")
    print(f"  Total events with outcomes: {len(results)}")
    print(f"  Up after 5D: {up_5d} ({100*up_5d/len(results):.1f}%)")
    print(f"  Down after 5D: {down_5d} ({100*down_5d/len(results):.1f}%)")
    print(f"  Avg 5D return: {total_5d_ret/len(results):+.2f}%")

print("\n\n=== CUMULATIVE BULLISH STREAKS (3+ consecutive PI>0 days) ===")
streak_results = db.execute("""
    WITH daily_bull AS (
        SELECT symbol, upload_date, premium_imbalance, delta_conviction,
               LAG(upload_date) OVER (PARTITION BY symbol ORDER BY upload_date) as prev_date,
               LAG(premium_imbalance) OVER (PARTITION BY symbol ORDER BY upload_date) as prev_pi,
               LAG(premium_imbalance, 2) OVER (PARTITION BY symbol ORDER BY upload_date) as prev2_pi
        FROM combined_daily
        WHERE premium_imbalance IS NOT NULL
    )
    SELECT db.symbol, db.upload_date, db.premium_imbalance, db.delta_conviction,
           db.prev_pi, db.prev2_pi,
           ot.pct_1d, ot.pct_3d, ot.pct_5d, ot.outcome_5d
    FROM daily_bull db
    JOIN outcome_tracking ot ON db.symbol = ot.symbol AND db.upload_date = ot.signal_date
    WHERE db.premium_imbalance > 0 AND db.prev_pi > 0 AND db.prev2_pi > 0
    ORDER BY db.upload_date DESC
    LIMIT 50
""").fetchall()
print(f"Found {len(streak_results)} 3+ day bullish streaks with outcomes")
streak_up = sum(1 for r in streak_results if (r["pct_5d"] or 0) > 0)
streak_avg = sum(r["pct_5d"] or 0 for r in streak_results) / max(len(streak_results), 1)
if streak_results:
    print(f"  Up after 5D: {streak_up}/{len(streak_results)} ({100*streak_up/len(streak_results):.1f}%)")
    print(f"  Avg 5D return: {streak_avg:+.2f}%")
    for r in streak_results[:20]:
        print(f"  {r['symbol']} {r['upload_date']} | PI={r['premium_imbalance']:+.3f} (prev={r['prev_pi']:+.3f}, prev2={r['prev2_pi']:+.3f}) DC={r['delta_conviction']:.3f} | 5D={r['pct_5d'] or 0:+.2f}%")

print("\n\n=== CUMULATIVE BEARISH STREAKS (3+ consecutive PI<0 days) ===")
bear_results = db.execute("""
    WITH daily_bear AS (
        SELECT symbol, upload_date, premium_imbalance, delta_conviction,
               LAG(premium_imbalance) OVER (PARTITION BY symbol ORDER BY upload_date) as prev_pi,
               LAG(premium_imbalance, 2) OVER (PARTITION BY symbol ORDER BY upload_date) as prev2_pi
        FROM combined_daily
        WHERE premium_imbalance IS NOT NULL
    )
    SELECT db.symbol, db.upload_date, db.premium_imbalance, db.delta_conviction,
           db.prev_pi, db.prev2_pi,
           ot.pct_1d, ot.pct_3d, ot.pct_5d, ot.outcome_5d
    FROM daily_bear db
    JOIN outcome_tracking ot ON db.symbol = ot.symbol AND db.upload_date = ot.signal_date
    WHERE db.premium_imbalance < 0 AND db.prev_pi < 0 AND db.prev2_pi < 0
    ORDER BY db.upload_date DESC
    LIMIT 50
""").fetchall()
print(f"Found {len(bear_results)} 3+ day bearish streaks with outcomes")
bear_up = sum(1 for r in bear_results if (r["pct_5d"] or 0) > 0)
bear_avg = sum(r["pct_5d"] or 0 for r in bear_results) / max(len(bear_results), 1)
if bear_results:
    print(f"  Up after 5D: {bear_up}/{len(bear_results)} ({100*bear_up/len(bear_results):.1f}%)")
    print(f"  Avg 5D return: {bear_avg:+.2f}%")
    for r in bear_results[:20]:
        print(f"  {r['symbol']} {r['upload_date']} | PI={r['premium_imbalance']:+.3f} (prev={r['prev_pi']:+.3f}, prev2={r['prev2_pi']:+.3f}) DC={r['delta_conviction']:.3f} | 5D={r['pct_5d'] or 0:+.2f}%")

db.close()
