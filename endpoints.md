# Quick API Reference

## Parallel Agent Query Pattern
When user asks for trades or analysis, launch 4 agents in parallel:
1. Options Flow PRO (http://localhost:9080) — WebFetch endpoints
2. Antigravity (http://localhost:5000) — WebFetch endpoints
3. Small-Cap (http://localhost:8888) — WebFetch or curl (WebFetch may fail on localhost)
4. GEX Telegram — Python sqlite3 queries on gex_data.db

## Cross-Reference Checklist
When generating trade ideas, always cross-reference:
- [ ] Regime from Options PRO (large-cap breadth)
- [ ] Regime from Small-Cap (small-cap breadth)
- [ ] RSI/oversold signals from Antigravity
- [ ] Trap signals from Antigravity
- [ ] GEX gamma level (positive vs negative)
- [ ] GEX call wall / put floor levels
- [ ] Live flow data if user provides it
- [ ] Conflicting signals between systems (flag these!)

## Known Issues
- WebFetch may not work on localhost URLs — fallback to curl via Bash
- sqlite3 CLI not installed — use Python sqlite3 module instead
- Antigravity (Flask) doesn't support hot-reload — must restart for code changes
- Options Flow PRO flow data comes from Discord imports, not live — may be stale
- OneDrive Desktop path: `C:\Users\raghu\OneDrive\Desktop\` (not `C:\Users\raghu\Desktop\`)

## Startup Sequence
1. Check all ports: `netstat -ano | grep -E ":9080 |:8888 |:5000 " | grep LISTENING`
2. Start missing servers using background bash or bat files
3. For Antigravity: `cd /c/Code/antigravity/spy_dashboard && python app.py &` (run_in_background)
4. For Small-Cap: `cd /c/Code1/smallcap/backend && python -m uvicorn app:app --host 0.0.0.0 --port 8888 --reload &`
5. For Options PRO: already has --reload in start script
6. GEX Telegram: long-running, usually doesn't die
