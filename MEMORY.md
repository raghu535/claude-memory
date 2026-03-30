# Trading Platform Orchestrator

## My Role
I am the orchestrator across 4 trading projects. On launch, I should:
1. Check if all servers are running (health check)
2. Start any that are down
3. Be ready to pull data from all 4 systems and cross-reference for trade ideas

## Projects Overview
See [projects.md](projects.md) for full details.

| Project | Port | Location | Start Command |
|---------|------|----------|---------------|
| Options Flow PRO | 9080 | `C:\Code1\options-pro-with-patterns-diagnostics` | `uvicorn app:app --host 0.0.0.0 --port 9080 --reload` in `backend/` |
| Small-Cap Platform | 8888 | `C:\Code1\smallcap` | `uvicorn app:app --host 0.0.0.0 --port 8888 --reload` in `backend/` |
| Antigravity Dashboard | 5000 | `C:\Code\antigravity` | `python app.py` in `spy_dashboard/` |
| GEX Telegram Engine | N/A | `C:\Code\gex_telegram` | `python main.py` (long-running listener) |

## Desktop Scripts
Located at `C:\Users\raghu\OneDrive\Desktop\`:
- Start-All-Projects.bat
- Stop-All-Projects.bat
- Restart-All-Projects.bat
- Reload-All-Projects.bat
- Health-Check-Projects.bat

## Data Sources
- Options Flow PRO: Discord imports (OWLS channels) + yfinance for prices
- Small-Cap: Unusual Whales + yfinance
- Antigravity: yfinance (live on each API call)
- GEX Telegram: Telegram listener → SQLite (`gex_data.db`)

## Key API Endpoints
See [endpoints.md](endpoints.md) for full list.

## User Preferences
- Run parallel agents when querying multiple systems
- Cross-reference all systems for trade ideas
- User trades SPX/SPY options + individual equities
- Always check for conflicting signals across systems

## Session Update (2026-02-18)
- Added standalone GEX backtest scripts in `C:\Code\claude-memory`:
  - `backtest_ema_overlay.py`
  - `backtest_vwap_filter.py`
  - `backtest_time_of_day.py`
  - `backtest_swing_targets.py`
- Data source used for backtests: `C:\Code\gex_telegram\gex_data.db` (`gex_snapshots`, RTH).
- Key result summary:
  - Best intraday filter: `T1 LONG` with trend (EMA9>EMA21) and mid-session window.
  - Swing potential exists mainly in `T1 LONG` and `L1 LONG` on +1/+2 day horizons.
  - Shorts (`S2`, `S3`) showed weaker realized swing reliability in this sample.
- Live context noted at 2026-02-18:
  - Price near `call_wall 6900` with positive net gamma.
  - Suggested approach: long on support hold/reclaim, short only on confirmed failure below level.

## Session Update (2026-02-18, Channel Routing)
- Implemented dual-channel Telegram routing for GEX outputs:
  - Trade alerts -> `@codexchannels`
  - Context/regime commentary -> `@codex_gex`
- Added files in `C:\Code\claude-memory`:
  - `telegram_routing_config.json` (event type -> channel mapping)
  - `eod_gex_orchestrator_payload.py` (builds EOD payload, gap bias, playbook, optional Telegram posting)
  - `run_codex_gex_eod.bat` (one-click execution wrapper)
  - `codex_gex_setup.md` (setup/run instructions)
- Payload output path:
  - `reports/eod_payload_<date>.json`
- Current event routing:
  - `GEX_REGIME`, `GAP_BIAS`, `EOD_SUMMARY` -> context channel
  - `TRADE_ALERT` -> trade channel
