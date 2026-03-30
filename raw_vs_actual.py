import sqlite3, sys, io, statistics
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

db = sqlite3.connect(r'C:\Code1\options-pro-with-patterns-diagnostics\backend\options_pro.db')
db.row_factory = sqlite3.Row

# Step 1: Schema overview
for tbl in ['market_cap', 'unusual_whales', 'etrade', 'combined_daily', 'outcome_tracking']:
    cols = db.execute(f"PRAGMA table_info({tbl})").fetchall()
    count = db.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
    print(f"\n=== {tbl} ({count} rows) ===")
    for c in cols:
        print(f"  {c[1]} ({c[2]})")

# Step 2: Sample rows
print("\n\n=== SAMPLE market_cap ===")
for r in db.execute("SELECT * FROM market_cap LIMIT 3").fetchall():
    print(dict(r))

print("\n\n=== SAMPLE unusual_whales ===")
for r in db.execute("SELECT * FROM unusual_whales LIMIT 3").fetchall():
    print(dict(r))

# Step 3: Date coverage
for tbl in ['market_cap', 'unusual_whales', 'etrade']:
    try:
        dates = db.execute(f"SELECT MIN(upload_date), MAX(upload_date), COUNT(DISTINCT upload_date), COUNT(DISTINCT symbol) FROM {tbl}").fetchone()
        print(f"\n{tbl}: {dates[0]} to {dates[1]}, {dates[2]} dates, {dates[3]} symbols")
    except:
        print(f"\n{tbl}: error reading dates")

# Step 4: Join RAW market_cap data to outcomes
print("\n\n" + "="*80)
print("RAW MARKET_CAP FIELDS vs 5D OUTCOMES")
print("="*80)

SQL4 = (
    "SELECT mc.symbol, mc.upload_date,"
    " mc.call_premium, mc.put_premium,"
    " mc.call_delta, mc.put_delta, mc.call_gamma, mc.put_gamma,"
    " mc.call_put_ratio, mc.sigma2_pct_change,"
    " mc.iv30, mc.iv30_vs_hv30,"
    " ot.pct_1d, ot.pct_5d"
    " FROM market_cap mc"
    " JOIN outcome_tracking ot ON mc.symbol = ot.symbol AND mc.upload_date = ot.signal_date"
    " WHERE ot.pct_5d IS NOT NULL AND ot.pct_5d != 0"
)
raw_vs_outcome = db.execute(SQL4).fetchall()
print(f"Matched records: {len(raw_vs_outcome)}")

if len(raw_vs_outcome) > 0:
    results = []
    for r in raw_vs_outcome:
        call_p = float(r['call_premium'] or 0)
        put_p = float(r['put_premium'] or 0)
        total_p = call_p + put_p
        call_d = float(r['call_delta'] or 0)
        put_d = float(r['put_delta'] or 0)
        call_g = float(r['call_gamma'] or 0)
        put_g = float(r['put_gamma'] or 0)
        cp_ratio = float(r['call_put_ratio'] or 0)
        sigma2 = float(r['sigma2_pct_change'] or 0)
        iv30 = float(r['iv30'] or 0)
        iv_hv = float(r['iv30_vs_hv30'] or 0)
        pct5 = float(r['pct_5d'] or 0)
        pct1 = float(r['pct_1d'] or 0)
        raw_pi = (call_p - put_p) / total_p if total_p > 0 else 0
        raw_dc = call_d / (abs(call_d) + abs(put_d)) if (abs(call_d) + abs(put_d)) > 0 else 0.5
        net_prem = call_p - put_p
        results.append({
            'symbol': r['symbol'], 'date': r['upload_date'],
            'call_p': call_p, 'put_p': put_p, 'total_p': total_p,
            'call_d': call_d, 'put_d': put_d,
            'call_g': call_g, 'put_g': put_g,
            'cp_ratio': cp_ratio, 'sigma2': sigma2,
            'iv30': iv30, 'iv_hv': iv_hv,
            'raw_pi': raw_pi, 'raw_dc': raw_dc, 'net_prem': net_prem,
            'pct1': pct1, 'pct5': pct5
        })

    print(f"\nTotal matched records: {len(results)}")

    def analyze_metric(name, key, threshold_fn):
        high = [r for r in results if threshold_fn(r) == 'HIGH']
        low = [r for r in results if threshold_fn(r) == 'LOW']
        mid = [r for r in results if threshold_fn(r) == 'MID']
        if len(high) < 5 or len(low) < 5:
            print(f"\n  {name}: insufficient data (HIGH={len(high)}, LOW={len(low)})")
            return
        h_avg = statistics.mean([r['pct5'] for r in high])
        l_avg = statistics.mean([r['pct5'] for r in low])
        h_up = sum(1 for r in high if r['pct5'] > 0)
        l_up = sum(1 for r in low if r['pct5'] > 0)
        spread = h_avg - l_avg
        print(f"\n  {name}:")
        print(f"    HIGH ({len(high)}): avg 5D={h_avg:+.2f}%, up={100*h_up/len(high):.0f}%")
        print(f"    LOW  ({len(low)}): avg 5D={l_avg:+.2f}%, up={100*l_up/len(low):.0f}%")
        if mid:
            m_avg = statistics.mean([r['pct5'] for r in mid])
            m_up = sum(1 for r in mid if r['pct5'] > 0)
            print(f"    MID  ({len(mid)}): avg 5D={m_avg:+.2f}%, up={100*m_up/len(mid):.0f}%")
        print(f"    SPREAD (HIGH-LOW): {spread:+.2f}%")
        return spread

    print("\n--- RAW METRIC PREDICTIVE POWER (5D returns) ---")

    analyze_metric("RAW PI (Premium Imbalance)", "raw_pi",
        lambda r: 'HIGH' if r['raw_pi'] > 0.3 else ('LOW' if r['raw_pi'] < -0.3 else 'MID'))

    analyze_metric("RAW Delta Conviction", "raw_dc",
        lambda r: 'HIGH' if r['raw_dc'] > 0.6 else ('LOW' if r['raw_dc'] < 0.4 else 'MID'))

    analyze_metric("Call/Put Ratio (raw)", "cp_ratio",
        lambda r: 'HIGH' if r['cp_ratio'] > 2.0 else ('LOW' if r['cp_ratio'] < 0.5 else 'MID'))

    median_call = statistics.median([r['call_p'] for r in results if r['call_p'] > 0] or [0])
    analyze_metric(f"Call Premium (median={median_call:,.0f})", "call_p",
        lambda r: 'HIGH' if r['call_p'] > median_call * 2 else ('LOW' if r['call_p'] < median_call * 0.5 else 'MID'))

    analyze_metric("Net Premium (Call-Put $)", "net_prem",
        lambda r: 'HIGH' if r['net_prem'] > 1000000 else ('LOW' if r['net_prem'] < -1000000 else 'MID'))

    analyze_metric("Sigma2 pct change", "sigma2",
        lambda r: 'HIGH' if r['sigma2'] > 15 else ('LOW' if r['sigma2'] < -15 else 'MID'))

    analyze_metric("IV30", "iv30",
        lambda r: 'HIGH' if r['iv30'] > 60 else ('LOW' if r['iv30'] < 25 else 'MID'))

    analyze_metric("IV30 vs HV30", "iv_hv",
        lambda r: 'HIGH' if r['iv_hv'] > 20 else ('LOW' if r['iv_hv'] < -20 else 'MID'))

    median_cg = statistics.median([r['call_g'] for r in results if r['call_g'] > 0] or [0])
    analyze_metric(f"Call Gamma (median={median_cg:,.0f})", "call_g",
        lambda r: 'HIGH' if r['call_g'] > median_cg * 2 else ('LOW' if r['call_g'] < median_cg * 0.5 else 'MID'))

# Step 5: Raw UNUSUAL WHALES - aggregate per symbol/date then vs outcomes
print("\n\n" + "="*80)
print("RAW UNUSUAL_WHALES FIELDS vs 5D OUTCOMES")
print("="*80)

SQL_UW_AGG = (
    "SELECT uw.symbol, uw.upload_date,"
    " COUNT(*) as whale_count,"
    " SUM(CASE WHEN uw.bearish_or_bullish='bullish' THEN 1 ELSE 0 END) as bull_count,"
    " SUM(CASE WHEN uw.bearish_or_bullish='bearish' THEN 1 ELSE 0 END) as bear_count,"
    " SUM(uw.premium) as total_premium,"
    " AVG(uw.dte) as avg_dte,"
    " MAX(uw.premium) as max_trade,"
    " AVG(uw.implied_volatility) as avg_iv,"
    " ot.pct_1d, ot.pct_5d"
    " FROM unusual_whales uw"
    " JOIN outcome_tracking ot ON uw.symbol = ot.symbol AND uw.upload_date = ot.signal_date"
    " WHERE ot.pct_5d IS NOT NULL AND ot.pct_5d != 0"
    " GROUP BY uw.symbol, uw.upload_date"
)
uw_agg = db.execute(SQL_UW_AGG).fetchall()
print(f"Matched UW aggregated records: {len(uw_agg)}")

if len(uw_agg) > 0:
    uw_results = []
    for r in uw_agg:
        wc = int(r['whale_count'] or 0)
        bc = int(r['bull_count'] or 0)
        brc = int(r['bear_count'] or 0)
        bull_pct = 100.0 * bc / wc if wc > 0 else 50
        uw_results.append({
            'symbol': r['symbol'], 'date': r['upload_date'],
            'whale_count': wc, 'bull_pct': bull_pct,
            'total_premium': float(r['total_premium'] or 0),
            'avg_dte': float(r['avg_dte'] or 0),
            'max_trade': float(r['max_trade'] or 0),
            'avg_iv': float(r['avg_iv'] or 0),
            'pct5': float(r['pct_5d'] or 0),
            'pct1': float(r['pct_1d'] or 0),
        })

    def uw_analyze(name, threshold_fn):
        high = [r for r in uw_results if threshold_fn(r) == 'HIGH']
        low = [r for r in uw_results if threshold_fn(r) == 'LOW']
        if len(high) < 5 or len(low) < 5:
            print(f"\n  {name}: insufficient data (HIGH={len(high)}, LOW={len(low)})")
            return
        h_avg = statistics.mean([r['pct5'] for r in high])
        l_avg = statistics.mean([r['pct5'] for r in low])
        h_up = sum(1 for r in high if r['pct5'] > 0)
        l_up = sum(1 for r in low if r['pct5'] > 0)
        spread = h_avg - l_avg
        print(f"\n  {name}:")
        print(f"    HIGH ({len(high)}): avg 5D={h_avg:+.2f}%, up={100*h_up/len(high):.0f}%")
        print(f"    LOW  ({len(low)}): avg 5D={l_avg:+.2f}%, up={100*l_up/len(low):.0f}%")
        print(f"    SPREAD: {spread:+.2f}%")
        return spread

    uw_analyze("Whale Count",
        lambda r: 'HIGH' if r['whale_count'] >= 5 else ('LOW' if r['whale_count'] <= 1 else 'MID'))

    uw_analyze("Whale Bullish %",
        lambda r: 'HIGH' if r['bull_pct'] > 65 else ('LOW' if r['bull_pct'] < 40 else 'MID'))

    uw_analyze("UW Total Premium",
        lambda r: 'HIGH' if r['total_premium'] > 500000 else ('LOW' if r['total_premium'] < 100000 else 'MID'))

    uw_analyze("Whale Avg DTE",
        lambda r: 'HIGH' if r['avg_dte'] > 30 else ('LOW' if r['avg_dte'] < 7 else 'MID'))

    uw_analyze("UW Avg IV",
        lambda r: 'HIGH' if r['avg_iv'] > 60 else ('LOW' if r['avg_iv'] < 25 else 'MID'))

    uw_analyze("UW Max Single Trade",
        lambda r: 'HIGH' if r['max_trade'] > 200000 else ('LOW' if r['max_trade'] < 50000 else 'MID'))

# Step 6: Combined daily computed signals vs outcomes (sanity check)
print("\n\n" + "="*80)
print("COMBINED_DAILY COMPUTED FIELDS vs 5D OUTCOMES")
print("="*80)

SQL_CD = (
    "SELECT cd.symbol, cd.upload_date,"
    " cd.premium_imbalance, cd.delta_conviction,"
    " cd.long_score, cd.short_score, cd.combined_score,"
    " cd.uw_whale_count, cd.uw_bullish_pct,"
    " cd.gamma_squeeze_score, cd.volume_spike,"
    " cd.fd_final_score, cd.fd_score_volatility, cd.fd_score_orderflow,"
    " ot.pct_1d, ot.pct_5d"
    " FROM combined_daily cd"
    " JOIN outcome_tracking ot ON cd.symbol = ot.symbol AND cd.upload_date = ot.signal_date"
    " WHERE ot.pct_5d IS NOT NULL AND ot.pct_5d != 0"
)
cd_results_raw = db.execute(SQL_CD).fetchall()
print(f"Matched combined_daily records: {len(cd_results_raw)}")

if len(cd_results_raw) > 0:
    cd_results = []
    for r in cd_results_raw:
        cd_results.append({
            'symbol': r['symbol'], 'date': r['upload_date'],
            'pi': float(r['premium_imbalance'] or 0),
            'dc': float(r['delta_conviction'] or 0),
            'long_score': float(r['long_score'] or 0),
            'short_score': float(r['short_score'] or 0),
            'combined': float(r['combined_score'] or 0),
            'whale_count': int(r['uw_whale_count'] or 0),
            'bull_pct': float(r['uw_bullish_pct'] or 0),
            'gamma_sq': float(r['gamma_squeeze_score'] or 0),
            'vol_spike': float(r['volume_spike'] or 0),
            'fd_score': float(r['fd_final_score'] or 0),
            'fd_vol': float(r['fd_score_volatility'] or 0),
            'fd_flow': float(r['fd_score_orderflow'] or 0),
            'pct5': float(r['pct_5d'] or 0),
            'pct1': float(r['pct_1d'] or 0),
        })

    def cd_analyze(name, threshold_fn):
        high = [r for r in cd_results if threshold_fn(r) == 'HIGH']
        low = [r for r in cd_results if threshold_fn(r) == 'LOW']
        mid = [r for r in cd_results if threshold_fn(r) == 'MID']
        if len(high) < 5 or len(low) < 5:
            print(f"\n  {name}: insufficient data (HIGH={len(high)}, LOW={len(low)})")
            return
        h_avg = statistics.mean([r['pct5'] for r in high])
        l_avg = statistics.mean([r['pct5'] for r in low])
        h_up = sum(1 for r in high if r['pct5'] > 0)
        l_up = sum(1 for r in low if r['pct5'] > 0)
        spread = h_avg - l_avg
        print(f"\n  {name}:")
        print(f"    HIGH ({len(high)}): avg 5D={h_avg:+.2f}%, up={100*h_up/len(high):.0f}%")
        print(f"    LOW  ({len(low)}): avg 5D={l_avg:+.2f}%, up={100*l_up/len(low):.0f}%")
        if mid:
            m_avg = statistics.mean([r['pct5'] for r in mid])
            m_up = sum(1 for r in mid if r['pct5'] > 0)
            print(f"    MID  ({len(mid)}): avg 5D={m_avg:+.2f}%, up={100*m_up/len(mid):.0f}%")
        print(f"    SPREAD (HIGH-LOW): {spread:+.2f}%")
        return spread

    print("\n--- COMPUTED SIGNAL PREDICTIVE POWER (5D returns) ---")

    cd_analyze("Long Score",
        lambda r: 'HIGH' if r['long_score'] > 70 else ('LOW' if r['long_score'] < 30 else 'MID'))

    cd_analyze("Short Score",
        lambda r: 'HIGH' if r['short_score'] > 70 else ('LOW' if r['short_score'] < 30 else 'MID'))

    cd_analyze("Combined Score",
        lambda r: 'HIGH' if r['combined'] > 70 else ('LOW' if r['combined'] < 30 else 'MID'))

    cd_analyze("Premium Imbalance (computed)",
        lambda r: 'HIGH' if r['pi'] > 0.3 else ('LOW' if r['pi'] < -0.3 else 'MID'))

    cd_analyze("Delta Conviction (computed)",
        lambda r: 'HIGH' if r['dc'] > 0.6 else ('LOW' if r['dc'] < 0.4 else 'MID'))

    cd_analyze("Gamma Squeeze Score",
        lambda r: 'HIGH' if r['gamma_sq'] > 5 else ('LOW' if r['gamma_sq'] < 1 else 'MID'))

    cd_analyze("Volume Spike",
        lambda r: 'HIGH' if r['vol_spike'] > 2 else ('LOW' if r['vol_spike'] < 0.5 else 'MID'))

    cd_analyze("FD Final Score",
        lambda r: 'HIGH' if r['fd_score'] > 70 else ('LOW' if r['fd_score'] < 30 else 'MID'))

# Step 7: Specific stocks raw data trail
print("\n\n" + "="*80)
print("SPECIFIC STOCKS: RAW DATA TRAIL")
print("="*80)

SQL_MC = "SELECT upload_date, call_premium, put_premium, call_delta, put_delta, sigma2_pct_change, iv30 FROM market_cap WHERE symbol = ? ORDER BY upload_date"
SQL_UW_SYM = "SELECT upload_date, COUNT(*) as n, SUM(CASE WHEN bearish_or_bullish='bullish' THEN 1 ELSE 0 END) as bulls, SUM(premium) as total_prem, AVG(dte) as avg_dte FROM unusual_whales WHERE symbol = ? GROUP BY upload_date ORDER BY upload_date"
SQL_CD_SYM = "SELECT upload_date, premium_imbalance, delta_conviction, signal, long_score, short_score FROM combined_daily WHERE symbol = ? ORDER BY upload_date"
SQL_OT_SYM = "SELECT signal_date, pct_1d, pct_5d FROM outcome_tracking WHERE symbol = ? ORDER BY signal_date"

for sym in ['MU', 'WDC', 'CRWD', 'WDAY', 'NOW']:
    print(f"\n--- {sym} ---")
    mc_rows = db.execute(SQL_MC, (sym,)).fetchall()
    print(f"  MarketCap uploads: {len(mc_rows)} days")
    for r in mc_rows[-5:]:
        cp = float(r['call_premium'] or 0)
        pp = float(r['put_premium'] or 0)
        tp = cp + pp
        raw_pi = (cp-pp)/tp if tp > 0 else 0
        print(f"    {r['upload_date']} | CallP={cp:,.0f} PutP={pp:,.0f} | RawPI={raw_pi:+.3f} | Delta C={r['call_delta']} P={r['put_delta']} | Sig2={r['sigma2_pct_change']} IV30={r['iv30']}")

    uw_rows = db.execute(SQL_UW_SYM, (sym,)).fetchall()
    print(f"  UW uploads: {len(uw_rows)} days")
    for r in uw_rows[-5:]:
        n = int(r['n'] or 0)
        b = int(r['bulls'] or 0)
        bp = 100*b/n if n > 0 else 0
        print(f"    {r['upload_date']} | Whales={n} Bull%={bp:.0f} Prem={float(r['total_prem'] or 0):,.0f} DTE={float(r['avg_dte'] or 0):.0f}")

    cd_rows = db.execute(SQL_CD_SYM, (sym,)).fetchall()
    print(f"  System computed: {len(cd_rows)} days")
    for r in cd_rows[-5:]:
        print(f"    {r['upload_date']} | SysPI={float(r['premium_imbalance'] or 0):+.3f} SysDC={float(r['delta_conviction'] or 0):.3f} | {r['signal']} | L={r['long_score']} S={r['short_score']}")

    ot_rows = db.execute(SQL_OT_SYM, (sym,)).fetchall()
    print(f"  Outcomes: {len(ot_rows)} tracked")
    for r in ot_rows[-5:]:
        print(f"    {r['signal_date']} | 1D={float(r['pct_1d'] or 0):+.2f}% 5D={float(r['pct_5d'] or 0):+.2f}%")

db.close()
print("\n\nDONE")
