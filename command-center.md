# Command Center — Full Agent Handoff

> **Path:** `C:\Code\command-center\`
> **Port:** 5500 (Flask, debug mode)
> **Start:** `start.bat` or `python app.py`
> **Last updated:** 2026-02-18

---

## What This Is

A unified trading dashboard that aggregates data from 4 other services + 2 SQLite databases into 5 pages. It is the single pane of glass for the user's trading workflow. Also contains a watchdog that monitors all trading systems every 5 min.

---

## File Inventory

| File | Purpose |
|------|---------|
| `app.py` | Flask server — all routes, DB queries, proxy logic, grading |
| `start.bat` | Launcher: `python app.py` |
| `requirements.txt` | flask, pytz, requests |
| `events.db` | Local writable DB for earnings/events calendar |
| `SCORECARD_HANDOFF.md` | Detailed scorecard feature doc |
| `watchdog.py` | System monitor — checks all services, auto-restarts GEX, Discord alerts |
| `watchdog.cmd` | Task Scheduler wrapper for watchdog.py |
| `watchdog_state.json` | Alert cooldown state |
| `watchdog.log` | Run log |
| `templates/market.html` | Page 1: Market overview |
| `templates/the7.html` | Page 2: Mega-cap flow |
| `templates/trades.html` | Page 3: Trade setups |
| `templates/upload.html` | Page 4: CSV upload |
| `templates/scorecard.html` | Page 5: Signal grading |
| `static/` | Empty — all CSS/JS is inline in templates |

---

## 5 Pages

| # | Route | Template | What It Shows |
|---|-------|----------|---------------|
| 1 | `/market` | market.html | GEX regime + intraday chart (Chart.js) + index cards (SPY/QQQ/IWM/DIA/VIX) + sector rankings |
| 2 | `/the7` | the7.html | Flow data for TSLA, AVGO, AAPL, GOOG, NVDA, MSFT, META |
| 3 | `/trades` | trades.html | SPX 0DTE setups (rule-based) + stock trades (5 sources) + small-cap day trades |
| 4 | `/upload` | upload.html | CSV upload for MarketCap, Premium Flow, Market Summary + re-score pipeline |
| 5 | `/scorecard` | scorecard.html | Signal grading (5D/current/peak), symbol drill-down, events calendar |

`GET /` redirects to `/market`.

---

## API Endpoints

### GEX (reads gex_data.db directly)
| Endpoint | Returns |
|----------|---------|
| `GET /api/gex-summary` | Latest snapshot: price, net_gamma_bn, call_wall, put_floor, regime, confidence, range_forecast, gamma_slope, top strikes, data age |
| `GET /api/gex-intraday` | Today's snapshots resampled to 1-min: price + net_gamma_bn + call_wall + put_floor |

### Scorecard (reads options_pro.db, writes events.db)
| Endpoint | Returns |
|----------|---------|
| `GET /api/scorecard` | Summary stats + last 200 graded signals |
| `GET /api/scorecard/symbol/<sym>` | Full history: graded signals, daily flow (60 rows), outcomes (30 rows), events |
| `GET /api/events` | All saved events |
| `POST /api/events` | Insert one event: `{symbol, event_date, event_type, notes}` |
| `POST /api/events/parse` | Parse freeform text → events, optionally save |

### Proxy (CORS bypass to other services)
| Endpoint | Targets |
|----------|---------|
| `GET/POST /api/proxy/<service>/<path>` | antigravity→:5000, options→:9080, smallcap→:8888 |

---

## Databases

### Reads (READ-ONLY)
| DB | Path | Tables Used |
|----|------|-------------|
| gex_data.db | `C:\Code\gex_telegram\gex_data.db` | `gex_snapshots` (37K+ rows) — price, net_gamma, call_wall, put_floor, top5 strikes |
| options_pro.db | `C:\Code1\options-pro-with-patterns-diagnostics\backend\options_pro.db` | `signal_alerts` (1,644 rows), `combined_daily` (6,335 rows), `outcome_tracking` (2,741 rows) |

### Writes
| DB | Path | Tables |
|----|------|--------|
| events.db | `C:\Code\command-center\events.db` | `events` — id, symbol, event_date, event_type, notes, created_at. UNIQUE(symbol, event_date, event_type) |

---

## External Service Dependencies

| Service | Port | What Command Center fetches |
|---------|------|-----------------------------|
| Antigravity | 5000 | `/api/unified` (index cards, sectors), upload endpoints |
| Options Flow PRO | 9080 | `/symbol/{sym}`, `/jackpot`, `/bombs/scan`, `/quick-plays`, `/tomorrow-plays`, `/market-signal/daily`, `/upload/marketcap`, `/flow/pipeline/run` |
| Small-Cap | 8888 | `/api/regime`, `/api/scan`, `/day-trades` |
| Chart.js CDN | — | `cdn.jsdelivr.net/npm/chart.js@4` (market + scorecard pages) |

---

## Key Business Logic in app.py

### GEX Regime Classification
| Net Gamma (Bn) | Regime |
|-----------------|--------|
| > +10 | EXTREME_POSITIVE |
| +5 to +10 | CONTROLLED_PIN |
| +1 to +5 | MILD_POSITIVE |
| -1 to +1 | NEUTRAL |
| -5 to -1 | MILD_NEGATIVE |
| < -5 | NEGATIVE_GAMMA |

Confidence: HIGH if |ng| > 8Bn, MEDIUM if > 3Bn, LOW otherwise.

### Signal Grading (`grade_signal()`)
- **5D return**: raw `return_5d` from signal_alerts, flipped for SHORT signals
- **Current return**: computed from latest price in `combined_daily` vs entry_price
- **Peak return**: `peak_after` (LONG) or `trough_after` (SHORT) vs entry_price
- **Rescued flag**: 5D was a loss but peak was a win (the "rescued wins" insight — 405 of them, peak win rate 59.9% vs 5D 28.3%)

### SPX 0DTE Setups (trades page)
4 rule-based setups computed from GEX summary:
1. CALL WALL FADE (Lotto): GEX > +10Bn, price near call wall
2. RUBBER BAND: GEX < -5Bn, price near put floor
3. GAMMA CEILING: GEX > +10Bn, post-15pt-rally short
4. CONSENSUS BREAKOUT: GEX > +5Bn

### Stock Trade Sources (trades page, priority order)
1. `/jackpot` — JACKPOT (highest)
2. `/bombs/scan` — BOMBS
3. `/quick-plays` — QUICK
4. `/tomorrow-plays` — TOMORROW
5. `/api/scan` — SC (small-cap)

---

## Gotchas / Design Decisions

1. **No static files** — ALL CSS and JS is inline in each template. The `static/` dir is empty.
2. **SHORT direction flipping** — `return_5d` is raw price change. For SHORT, positive return = loss. Grader flips: `adj_5d = -return_5d if is_short else return_5d`.
3. **Current price priority** — Uses `combined_daily` latest upload_date price, falls back to `signal_alerts.current_price`.
4. **Proxy 503** — If a downstream service is offline, proxy returns `503 {service} is offline`. All frontends degrade gracefully.
5. **Events UNIQUE constraint** — `(symbol, event_date, event_type)` — duplicates silently ignored via INSERT OR IGNORE.
6. **Scorecard caps** — API: 200 signals max. Frontend: 100 displayed. Daily flow: 60 (API) / 30 (display). Outcomes: 30.
7. **detect_direction()** — Infers LONG/SHORT from pattern name keywords or premium imbalance sign (PI > 0.3 = LONG, < -0.3 = SHORT).

---

## Watchdog (watchdog.py)

Runs every 5 min via Windows Task Scheduler (`TradingWatchdog`).

**Checks:**
1. GEX engine process (wmic for `main.py` in python processes) → auto-restart if down + backfill
2. GEX data freshness during RTH (6:30a–1:05p PT weekdays) → alert if >10 min stale
3. HTTP health: Options PRO (9080), Small-Cap (8888), Antigravity (5000), Command Center (5500)

**Alerts:** Discord webhook with 15-min cooldown per issue. Recovery alerts when issues resolve.

**Discord webhook:** `https://discord.com/api/webhooks/1470940051977408564/WpsNBFm5buSH2H-5M5hL32DVWrVnVmWSR0ANzm4Jzik1w3nxjeW_OZ8DKLKWHje8CDB8`

**Files:** `watchdog_state.json` (cooldown state), `watchdog.log` (run history)

---

## How to Start Everything

```bash
# Command Center
cd C:\Code\command-center && python app.py
# → http://localhost:5500

# Watchdog (already in Task Scheduler, runs every 5 min automatically)
# Manual run: python watchdog.py
```
