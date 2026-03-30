# Trade Analysis Playbook

## CRITICAL RULE: Subagents MUST NOT Interpret Data

Subagents fetch and return raw data. They DO NOT:
- Generate trade ideas or recommendations
- Infer direction (e.g., "whales exiting", "accumulation") beyond what the data field literally says
- Invent entry zones, targets, stops, or confidence levels
- Narrate a story around the numbers
- Cherry-pick bullish or bearish fields while ignoring contradicting ones

**Every claim must cite the exact field and value.** If PI = -1.04, say "PI: -1.04". Don't say "bearish flow" or "puts outweigh calls" — let the orchestrator interpret.

## When User Asks "What Trades?" — Full Workflow

### Step 1: Launch 4 Parallel DATA-ONLY Agents

Each agent prompt MUST include:
```
RULES:
- Return RAW data only. Do NOT interpret, recommend, or generate trades.
- Show exact field names and values.
- If a field is missing or null, say so.
- Do NOT infer sentiment, direction, or conviction.
- Do NOT make up numbers that aren't in the API response.
- For each symbol, show ALL of these fields: price, pct_change, combined_score, signal,
  premium_imbalance, delta_conviction, uw_whale_count, uw_bullish_count, uw_bearish_count,
  uw_bullish_pct, uw_top_strike, mc_call_premium, mc_put_premium, mc_bullish, uw_bullish,
  sources_agree, play_type, long_score, short_score, volume_spike
```

**Agent 1 — Options Flow PRO (http://localhost:9080)**
Fetch these endpoints and return raw JSON:
- `/jackpot` — patterns with tier, win_rate, avg_return
- `/market-signal/daily` — daily direction signal
- `/symbol/{SYM}` for The 7: TSLA, NVDA, AAPL, MSFT, META, GOOG, AVGO
- `/quick-plays` — short-term setups
- `/tomorrow-plays` — next-day setups
- `/bombs/scan` — bomb alerts

Return: raw field values per symbol. Do NOT summarize or recommend.

**Agent 2 — Antigravity Dashboard (http://localhost:5000)**
Fetch via curl (WebFetch may fail on localhost):
- `/api/unified` — index data, regimes, correlations, best opportunity

Return: raw regime, probability, confidence, strategy per index. VIX level. Correlations.

**Agent 3 — Small-Cap Platform (http://localhost:8888)**
Fetch via curl:
- `/api/regime` — breadth, regime, weights
- `/api/scan` — signals with scores
- `/day-trades` — day trade candidates with target/stop

Return: regime data, signal counts by type, top 15 by score with all fields.

**Agent 4 — GEX Engine (C:\Code\gex_telegram\gex_data.db)**
Query via Python sqlite3:
```python
# Latest snapshot
SELECT time_pt, curr_price, net_gamma, call_wall, put_floor, top5_calls, top5_puts
FROM gex_snapshots ORDER BY timestamp_pt DESC LIMIT 1

# Today's range
SELECT MIN(curr_price), MAX(curr_price), MIN(net_gamma), MAX(net_gamma)
FROM gex_snapshots WHERE date_pt='YYYY-MM-DD'

# 5-day EOD trend
SELECT date_pt, curr_price, net_gamma, call_wall, put_floor
FROM gex_snapshots WHERE session_tag IN ('RTH','TRANSITION','NEXT_DAY_PREVIEW')
GROUP BY date_pt ORDER BY date_pt DESC LIMIT 5
```

Return: raw numbers only.

### Step 2: Orchestrator Synthesizes (Main Context Only)

**The orchestrator (not subagents) does ALL of the following:**

1. Build a cross-system comparison table showing exact values
2. Flag CONFLICTS where systems disagree:
   - PI negative but whales bullish = conflict
   - MC_bullish=0 but UW_bullish=1 = conflict
   - Score high + signal=EXHAUSTION = crowded, not "strong buy"
   - sources_agree < 2 = weak conviction
3. Check these red flags before calling anything a trade:
   - Is PI positive or negative? (direction of broad flow)
   - Is mc_bullish = 1? (does MarketCap flow agree?)
   - sources_agree >= 2? (do multiple data sources confirm?)
   - long_score > 0? short_score > 0? (which direction has actual signal?)
   - What's the actual call vs put premium? (net flow direction)

### Step 3: Generate Trade Ideas (Orchestrator Only)

For each trade provide:
- **Instrument:** Ticker + strike + expiry
- **Direction:** Long/Short, Calls/Puts
- **Data basis:** Which exact fields support this (with values)
- **Conflicts:** Which fields contradict this
- **Target:** From system data (GEX levels, strikes) — NOT invented
- **Stop:** From system data — NOT invented
- **Size:** Full/50%/25% based on sources_agree count and conflict severity
- **Conviction:** Based on agreement count, not narrative

### Step 4: Decision Tree for Open
Provide if/then based on GEX levels:
- Gap above call wall → specific scenarios
- Inside CW/PF range → wait conditions
- Gap below put floor → specific scenarios

## Key Concepts

### Conflict Detection Rules
| Condition | Meaning |
|-----------|---------|
| PI > 0.3 AND mc_bullish=1 AND uw_bullish=1 | Clean LONG |
| PI < -0.3 AND mc_bullish=0 AND uw_bullish=0 | Clean SHORT |
| PI < -0.3 BUT uw_bullish=1 | CONFLICT — broad flow bearish but whales bullish |
| PI > 0.3 BUT mc_bullish=0 | CONFLICT — imbalance positive but MarketCap disagrees |
| sources_agree=1 | WEAK — only one data source confirms |
| score > 80 AND signal=EXHAUSTION | CROWDED — high score but overextended |
| long_score=0 AND short_score > 50 | System favors SHORT despite other bullish signals |

### GEX (Gamma Exposure)
- **Positive gamma:** Dealers long gamma → sell rallies, buy dips → STABLE, mean-reverting
- **Negative gamma:** Dealers short gamma → sell dips, buy rallies → VOLATILE, trend-amplifying
- **Call wall:** Strike with most call gamma → resistance
- **Put floor:** Strike with most put gamma → support

### Options Flow Signals
- **Bomb:** Volume spike 2x+ with strong premium imbalance
- **Jackpot patterns:** Backtested setups (S-tier 100% WR, A-tier 69-75%)
  - QUIET FADE: Delta near 0, low volume → puts
  - PUT BOMB: High gamma, low bullish whale % → bearish
  - MOONSHOT: PI > 2, delta > 0.9 → long
- **ACCUMULATION signal:** Low score = base building (NOT high conviction long)
- **EXHAUSTION signal:** High score = overextended (NOT "strong momentum")

### Regime
- EXTREME_OVERSOLD (breadth < 20%): Lean long
- OVERSOLD (20-35%): Favor longs
- NEUTRAL (35-65%): Both sides
- OVERBOUGHT (65-80%): Favor shorts
- EXTREME_OVERBOUGHT (>80%): Lean short

### What ACCUMULATION Actually Means
ACCUMULATION = low combined_score. The system interprets low score as "smart money quietly building positions before a move." It does NOT mean "whales are accumulating" — check the actual whale data separately. A stock can have ACCUMULATION signal with bearish flow.

### What EXHAUSTION Actually Means
EXHAUSTION = high combined_score. The system interprets high score as "move has gone too far, likely to reverse." It does NOT mean "whales are exiting" — check the actual whale data separately. A stock can have EXHAUSTION signal with bullish flow. That's a CONFLICT to flag.
