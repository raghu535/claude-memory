# Project Details

## 1. Options Flow PRO
- **Path:** `C:\Code1\options-pro-with-patterns-diagnostics`
- **Backend Port:** 9080 — `uvicorn app:app --host 0.0.0.0 --port 9080 --reload` (from `backend/`)
- **Frontend Port:** 9000 — `python -m http.server 9000` (from `frontend/`)
- **Type:** FastAPI + uvicorn (--reload) + separate static file server
- **Backend:** `backend/app.py` (~16,000+ lines)
- **Frontend:** `frontend/` (HTML files — served on port 9000, also some routes on 9080)
- **Database:** `options_pro.db` (SQLite)
- **Data Import:** Discord channels via `discord-today-import.bat` (uses DiscordChatExporter)
  - Token is pre-configured in the bat file
  - Channels: #ab, #jon-and-kian, #common-stock, #neal, #florida-man, #notable-flow
- **Key Endpoints:**
  - `/api/flow/scored` - scored flow data
  - `/api/flow/bombs` - high-volume alerts
  - `/api/picks` - top picks
  - `/api/intelligence` - smart money patterns (stealth accumulation/distribution)
  - `/api/jackpot` - historically high win-rate patterns
  - `/api/market-signal` - daily directional signal
  - `/api/0dte` - zero DTE plays
  - `/api/agents/consensus` - agent consensus
  - `/app` - main frontend UI (serves index.html)
  - `/dashboard`, `/journey`, `/trades`, `/alerts`, `/backtest`, `/daytrades`, `/etrade` - other pages
- **Regime Tracking:** Breadth-based (EXTREME_OVERSOLD / OVERSOLD / NEUTRAL / OVERBOUGHT / EXTREME_OVERBOUGHT)

## 2. Small-Cap Platform
- **Path:** `C:\Code1\smallcap`
- **Port:** 8888
- **Type:** FastAPI + uvicorn (--reload)
- **Backend:** `backend/app.py`
- **Frontend:** `frontend/` (HTML pages)
- **Database:** `backend/small-caps.db` (SQLite)
- **Key Endpoints:**
  - `/api/scan` - signal scanner (regime, breadth, all signals)
  - `/health` - system health + data status
  - `/day-trades` - day trade candidates
  - `/swing-trades` - swing trade setups by time bucket
  - Pages: `/`, `/trades`, `/simulations`, `/daytrades`
- **Regime Tracking:** Breadth-based, separate long_weight/short_weight
- **Data:** Unusual Whales + yfinance

## 3. Antigravity Dashboard
- **Path:** `C:\Code\antigravity`
- **Port:** 5000
- **Type:** Flask (`spy_dashboard/app.py`)
- **Frontend:** Single-page app with 10 tabs
- **Data:** Live yfinance on each API call (no stale data)
- **Key Endpoints:**
  - `/api/trading-recommendation` - current trade recommendation
  - `/api/validated-signals` - statistically validated signals (RSI oversold etc.)
  - `/api/market-data/trap-signal` - TRAP_SHORT/TRAP_LONG detection
  - `/api/market-data/daily-summary` - ETF analysis with bias scores
  - `/api/weekly-forecast` - weekly forecast with levels
  - `/api/monthly-forecast` - monthly forecast
  - `/api/options-flow` - flow data with backtest stats
  - `/api/unified` - large unified data payload
  - `/api/market-data/premium-flow` - premium flow
  - `/api/market-data/summary` - market summary
  - Upload endpoints: `/api/upload/market-summary`, `/api/upload/premium-flow` (POST only)

## 4. GEX Telegram Engine
- **Path:** `C:\Code\gex_telegram`
- **Type:** Long-running Python process (Telegram listener via Telethon)
- **Entry:** `main.py` → `telegram_listener.py`
- **Database:** `gex_data.db` (SQLite)
  - Tables: `gex_snapshots`, `daily_summaries`
  - Schema (gex_snapshots): id, timestamp_pt, date_pt, time_pt, session_tag, curr_price, net_gamma, total_call_gamma, total_put_gamma, call_wall, put_floor, top5_calls, top5_puts, raw_text
- **Log:** `gex_engine.log`
- **Query via Python:** `python -c "import sqlite3; conn=sqlite3.connect(r'C:\Code\gex_telegram\gex_data.db'); ..."`
  - Note: `sqlite3` CLI not available, must use Python
- **Key Data:** SPX gamma exposure snapshots every ~90 seconds during RTH
  - Net gamma (positive = stable, negative = volatile)
  - Call wall (resistance), Put floor (support)
  - Gamma flip level (where positive/negative gamma crosses)
