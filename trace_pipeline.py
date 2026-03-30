import sqlite3, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

db = sqlite3.connect(r"C:\Code1\options-pro-with-patterns-diagnostics\backend\options_pro.db")
db.row_factory = sqlite3.Row

print("="*100)
print("FULL PIPELINE TRACE: RAW UPLOAD -> SYSTEM COMPUTATION -> ACTUAL OUTCOME")
print("="*100)

test_stocks = ["CRML", "MU", "WDC", "CRWD", "WDAY", "NOW"]

for sym in test_stocks:
    print(f"\n\n{chr(35)*80}")
    print(f"# {sym}")
    print(f"{chr(35)*80}")
    
    mc_rows = db.execute("""
        SELECT * FROM market_cap WHERE symbol = ? ORDER BY upload_date
    """, (sym,)).fetchall()
    
    print(f"\n--- RAW MARKET_CAP UPLOAD ({len(mc_rows)} rows) ---")
    if mc_rows:
        for r in mc_rows:
            d = dict(r)
            cp = float(d.get("call_premium") or 0)
            pp = float(d.get("put_premium") or 0)
            tp = cp + pp
            cd2 = float(d.get("call_delta") or 0)
            pd_ = float(d.get("put_delta") or 0)
            cpr = float(d.get("call_put_ratio") or 0)
            raw_pi = (cp - pp) / tp if tp > 0 else 0
            raw_dc = cd2 / (abs(cd2) + abs(pd_)) if (abs(cd2) + abs(pd_)) > 0 else 0.5
            
            print(f"  {d['upload_date']} | Price={d['last_price']} Chg={d['pct_change_open']}%")
            print(f"    CallP={cp:>12,.2f}  PutP={pp:>12,.2f}  TotalP(calc)={tp:>12,.2f}")
            print(f"    CallDelta={cd2:>10,.2f}  PutDelta={pd_:>10,.2f}  C/P Ratio={cpr:.2f}")
            pi_str = f"{raw_pi:>8.4f}" if tp > 0 else "N/A"
            print(f"    MY RAW PI={pi_str}  MY RAW DC={raw_dc:.3f}")
            print(f"    CallGamma={d.get('call_gamma')}  PutGamma={d.get('put_gamma')}  Sigma2={d.get('sigma2_pct_change')}")
    
    uw_rows = db.execute("""
        SELECT * FROM unusual_whales WHERE symbol = ? ORDER BY upload_date
    """, (sym,)).fetchall()
    
    print(f"\n--- RAW UNUSUAL_WHALES UPLOAD ({len(uw_rows)} rows) ---")
    for r in uw_rows:
        d = dict(r)
        print(f"  {d.get('upload_date')} | Whales={d.get('whale_count')} Bull%={d.get('bullish_pct')} BearPct={d.get('bearish_pct')}")
        print(f"    TotalPrem={d.get('total_premium')} AvgDTE={d.get('avg_dte')} AvgStrike={d.get('avg_strike')}")
        interesting = {k:v for k,v in d.items() if v is not None and k not in ("id","symbol","upload_date","created_at")}
        print(f"    All non-null: {interesting}")
    
    et_rows = db.execute("""
        SELECT * FROM etrade WHERE symbol = ? ORDER BY upload_date
    """, (sym,)).fetchall()
    
    print(f"\n--- RAW ETRADE UPLOAD ({len(et_rows)} rows) ---")
    for r in et_rows:
        d = dict(r)
        interesting = {k:v for k,v in d.items() if v is not None and k not in ("id","symbol","upload_date","created_at")}
        print(f"  {d.get('upload_date')} | {interesting}")
    
    cd_rows = db.execute("""
        SELECT * FROM combined_daily WHERE symbol = ? ORDER BY upload_date
    """, (sym,)).fetchall()
    
    print(f"\n--- SYSTEM COMPUTED combined_daily ({len(cd_rows)} rows) ---")
    for r in cd_rows:
        d = dict(r)
        pi = float(d.get("premium_imbalance") or 0)
        dc = float(d.get("delta_conviction") or 0)
        ls = float(d.get("long_score") or 0)
        ss = float(d.get("short_score") or 0)
        cs = float(d.get("combined_score") or 0)
        sig = d.get("signal") or "NONE"
        sig_str = d.get("signal_strength") or "NONE"
        mc_bull = d.get("mc_bullish")
        uw_bull = d.get("uw_bullish")
        sa = d.get("sources_agree")
        
        direction = "LONG" if ls > ss else ("SHORT" if ss > ls else "NEUTRAL")
        
        print(f"  {d.get('upload_date')} | PI={pi:+.4f} DC={dc:.4f}")
        print(f"    LongScore={ls:.1f} ShortScore={ss:.1f} CombinedScore={cs:.1f} -> {direction}")
        print(f"    Signal={sig} Strength={sig_str}")
        print(f"    mc_bullish={mc_bull} uw_bullish={uw_bull} sources_agree={sa}")
        
        computed_fields = {}
        skip_keys = ("id","symbol","upload_date","created_at","premium_imbalance","delta_conviction",
                     "long_score","short_score","combined_score","signal","signal_strength",
                     "mc_bullish","uw_bullish","sources_agree")
        for k in d.keys():
            v = d[k]
            if v is not None and v != 0 and v != "" and k not in skip_keys:
                computed_fields[k] = v
        if computed_fields:
            items = list(computed_fields.items())
            for i in range(0, len(items), 5):
                chunk = dict(items[i:i+5])
                print(f"    {chunk}")
    
    ot_rows = db.execute("""
        SELECT * FROM outcome_tracking WHERE symbol = ? ORDER BY signal_date
    """, (sym,)).fetchall()
    
    print(f"\n--- ACTUAL OUTCOMES ({len(ot_rows)} rows) ---")
    for r in ot_rows:
        d = dict(r)
        pct1d = float(d.get("pct_1d") or 0)
        pct5d = float(d.get("pct_5d") or 0)
        print(f"  {d.get('signal_date')} | Signal={d.get('signal')} Score={d.get('combined_score')} 1D={pct1d:+.2f}% 5D={pct5d:+.2f}%")
        print(f"    EntryPrice={d.get('entry_price')} Outcome1D={d.get('outcome_1d')} Outcome5D={d.get('outcome_5d')} Category={d.get('category')}")
    
    sa_rows = db.execute("""
        SELECT * FROM signal_alerts WHERE symbol = ? ORDER BY alert_date
    """, (sym,)).fetchall()
    
    print(f"\n--- SIGNAL_ALERTS ({len(sa_rows)} rows) ---")
    for r in sa_rows:
        d = dict(r)
        print(f"  {d.get('alert_date')} | Pattern={d.get('pattern')} Dir={d.get('direction')} Tier={d.get('tier')}")
        print(f"    EntryP={d.get('entry_price')} Ret5D={d.get('return_5d')} Peak={d.get('peak_after')} Trough={d.get('trough_after')}")

# 7. CRITICAL comparison
print("\n\n" + "="*100)
print("CRITICAL: WHERE DOES RAW -> COMPUTED GO WRONG?")
print("="*100)

mismatches = db.execute("""
    SELECT mc.symbol, mc.upload_date,
           mc.call_premium as raw_call_p, mc.put_premium as raw_put_p,
           mc.call_delta as raw_call_d, mc.put_delta as raw_put_d,
           cd.premium_imbalance as sys_pi, cd.delta_conviction as sys_dc,
           cd.signal as sys_signal,
           cd.long_score, cd.short_score, cd.combined_score,
           ot.pct_5d
    FROM market_cap mc
    JOIN combined_daily cd ON mc.symbol = cd.symbol AND mc.upload_date = cd.upload_date
    JOIN outcome_tracking ot ON mc.symbol = ot.symbol AND mc.upload_date = ot.signal_date
    WHERE ot.pct_5d IS NOT NULL AND ot.pct_5d != 0
    ORDER BY ABS(ot.pct_5d) DESC
    LIMIT 100
""").fetchall()

print(f"\nRecords with raw + computed + outcome: {len(mismatches)}")

wrong_longs = []
wrong_shorts = []
right_longs = []
right_shorts = []

for r in mismatches:
    raw_cp = float(r["raw_call_p"] or 0)
    raw_pp = float(r["raw_put_p"] or 0)
    raw_tp = raw_cp + raw_pp
    raw_pi = (raw_cp - raw_pp) / raw_tp if raw_tp > 0 else 0
    
    sys_pi = float(r["sys_pi"] or 0)
    ls = float(r["long_score"] or 0)
    ss = float(r["short_score"] or 0)
    sys_dir = "LONG" if ls > ss else ("SHORT" if ss > ls else "NEUTRAL")
    pct5 = float(r["pct_5d"] or 0)
    
    entry = {
        "symbol": r["symbol"], "date": r["upload_date"],
        "raw_call_p": raw_cp, "raw_put_p": raw_pp, "raw_pi": raw_pi,
        "sys_pi": sys_pi, "sys_dir": sys_dir, "sys_signal": r["sys_signal"],
        "pct5": pct5, "long_score": ls, "short_score": ss
    }
    
    if sys_dir == "LONG" and pct5 < -3:
        wrong_longs.append(entry)
    elif sys_dir == "SHORT" and pct5 > 3:
        wrong_shorts.append(entry)
    elif sys_dir == "LONG" and pct5 > 3:
        right_longs.append(entry)
    elif sys_dir == "SHORT" and pct5 < -3:
        right_shorts.append(entry)

print(f"\nWRONG LONGS (system said LONG, dropped >3%): {len(wrong_longs)}")
for e in wrong_longs[:15]:
    print(f"  {e['symbol']} {e['date']} | RawPI={e['raw_pi']:+.3f} SysPI={e['sys_pi']:+.3f} | {e['sys_signal']} -> {e['sys_dir']} | ACTUAL 5D={e['pct5']:+.2f}%")

print(f"\nWRONG SHORTS (system said SHORT, rose >3%): {len(wrong_shorts)}")
for e in wrong_shorts[:15]:
    print(f"  {e['symbol']} {e['date']} | RawPI={e['raw_pi']:+.3f} SysPI={e['sys_pi']:+.3f} | {e['sys_signal']} -> {e['sys_dir']} | ACTUAL 5D={e['pct5']:+.2f}%")

print(f"\nRIGHT LONGS (system said LONG, rose >3%): {len(right_longs)}")
for e in right_longs[:10]:
    print(f"  {e['symbol']} {e['date']} | RawPI={e['raw_pi']:+.3f} SysPI={e['sys_pi']:+.3f} | {e['sys_signal']} -> {e['sys_dir']} | ACTUAL 5D={e['pct5']:+.2f}%")

print(f"\nRIGHT SHORTS (system said SHORT, dropped >3%): {len(right_shorts)}")
for e in right_shorts[:10]:
    print(f"  {e['symbol']} {e['date']} | RawPI={e['raw_pi']:+.3f} SysPI={e['sys_pi']:+.3f} | {e['sys_signal']} -> {e['sys_dir']} | ACTUAL 5D={e['pct5']:+.2f}%")

# 8. RAW PI vs SYSTEM PI comparison
print(f"\n\n{'='*80}")
print("RAW PI vs SYSTEM PI - ARE THEY EVEN THE SAME?")
print("="*80)

pi_compare = db.execute("""
    SELECT mc.symbol, mc.upload_date,
           mc.call_premium, mc.put_premium,
           cd.premium_imbalance as sys_pi,
           cd.mc_call_premium as cd_call_p, cd.mc_put_premium as cd_put_p
    FROM market_cap mc
    JOIN combined_daily cd ON mc.symbol = cd.symbol AND mc.upload_date = cd.upload_date
    ORDER BY mc.upload_date DESC
    LIMIT 50
""").fetchall()

mismatched_pi = 0
for r in pi_compare:
    raw_cp = float(r["call_premium"] or 0)
    raw_pp = float(r["put_premium"] or 0)
    raw_tp = raw_cp + raw_pp
    raw_pi = (raw_cp - raw_pp) / raw_tp if raw_tp > 0 else 0
    
    sys_pi = float(r["sys_pi"] or 0)
    
    cd_cp = float(r["cd_call_p"] or 0)
    cd_pp = float(r["cd_put_p"] or 0)
    
    raw_match = abs(raw_cp - cd_cp) < 1 and abs(raw_pp - cd_pp) < 1
    pi_match = abs(raw_pi - sys_pi) < 0.01
    
    if not raw_match or not pi_match:
        mismatched_pi += 1
        print(f"  MISMATCH {r['symbol']} {r['upload_date']}:")
        print(f"    RAW: CallP={raw_cp:,.2f} PutP={raw_pp:,.2f} TotalP={raw_tp:,.2f} -> PI={raw_pi:+.4f}")
        cd_tp = cd_cp + cd_pp
        cd_pi = (cd_cp - cd_pp) / cd_tp if cd_tp > 0 else 0
        print(f"    SYS: CallP={cd_cp:,.2f} PutP={cd_pp:,.2f} TotalP={cd_tp:,.2f} -> SysPI={sys_pi:+.4f} (recalc={cd_pi:+.4f})")

print(f"\nTotal PI mismatches: {mismatched_pi} out of {len(pi_compare)}")

db.close()
print("\nDONE")
