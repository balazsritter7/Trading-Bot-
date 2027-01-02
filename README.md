# Trading Bots (Paper Only)

Three independent `$10,000` paper strategies, with daily GitHub Actions execution and a 24/7 volume-spike scanner:

1. **V-Master Turbo** (`vmaster/vmaster_bot.py`) — Alpaca Paper multi-sleeve engine, hard-locked to `https://paper-api.alpaca.markets`. Starting paper equity is `$10,000`.
2. **Hyperliquid 26-coin RS Long/Short** (`hyperliquid_bot/hl_rs_bot.py`) — local paper ledger using public Hyperliquid market data. No API keys required. Starting paper equity is `$10,000`. Universe: `BTC, ETH, SOL, HYPE, VVV, SUI, XRP, DOGE, AVAX, LINK, AAVE, TAO, ZEC, NEAR, PUMP, STRK, XMR, ENA, UNI, BNB, PAXG, kPEPE, FARTCOIN, WIF, SPX, kBONK`. Daily turnover is buffered with a rebalance deadband and rank hysteresis; peak-to-trough drawdown of `-4%` halves gross exposure and `-6.5%` moves the book to cash, inside HyroTrader's `-10%` static max-loss guard.
3. **Volume Spike Scanner paper book** (`scanner/paper_trader.py`) plus the 24/7 scanner (`scanner/volume_scanner.py`) — zero-token scanner over Hyperliquid perps and US stocks/ETFs, with an independent `$10,000` paper account. New spikes are POSTed to a webhook that feeds the 4-role AI desk.

Combined paper baseline across the three strategies is `$30,000`.

## V-Master Turbo Architecture (`FB4_VM2x_VT22_RegT`)
1. **Sleeve 1 (50% base) — Upgraded Keller BAA 2x (`G8_U12_4Tranche_CG`):**
   - **Canaries:** `SPY`, `EFA`, `EEM`, `AGG` (13612W momentum).
   - **Offensive** (all 4 canaries > 0): top-2 of `QLD`, `SSO`, `UGL`, `QQQ`.
   - **Defensive** (any canary <= 0): top-2 of `BIL`, `IEF`, `UUP`, `GLD`.
   - **4-Tranche Weekly Rebalancing** plus a daily intra-month crash guard on `QLD`, `SSO`, and `UGL`.
2. **Sleeve 2 (50% base) — Alpaca Crypto Chandelier Trend (`J3_Alpaca_Crypto`):**
   - **Universe:** `BTC/USD`, `ETH/USD`, `SOL/USD`, `LINK/USD`, `XRP/USD`, `AVAX/USD`.
   - **Entry:** 20-day breakout above `SMA(200)` (max 3 positions). **Exit:** `3x ATR(14)` Chandelier stop.
3. **Turbo overlay:** causal 20-day realized vol targeting at 22%, with a hard live Reg-T cap of 1.50x gross.
4. **5-pillar macro dashboard:** live telemetry plus an advisory F4 Z-score shadow.
5. **4-quadrant macro overlay** (`macro/macro_regime.py`): Risk-On/Off × Inflation/Disinflation probabilities from free Yahoo/Stooq daily proxies. If total Risk-Off probability is at least 60%, V-Master forces defensive sizing and Hyperliquid scales target gross exposure by `0.75×`. A missing ticker never crashes the daily run.

## Backtest reproducibility
`backtest_vmaster.py` still depends on external `quant_lab/run_lab.py`, `quant_lab_v2/data`, and `data/AVAX-USD.csv`. Those files are not in this repository, so the 10-year study cannot be reproduced from the repo alone. Use only lawfully obtained market data with documented versions. A small synthetic fixture lives in `tests/fixtures/` for accounting checks. The published VM1 15.96% annualized figure belongs to the earlier ablation, not the current Turbo + macro overlay.

## 10-Year Backtest Results (2016–2026, Strict Train / Val / Untouched OOS)
These published results are for the earlier `VM1_50G8_50Crypto` ablation study:
- **Full 10Y (2016–2026):** **+16.0% CAGR** | **Sharpe 1.69** | **Max DD −10.4%** | **Calmar 1.53** (vs SPY: +14.2% CAGR, 0.83 Sharpe, −33.7% Max DD).
- **2022 Bear Market:** **+1.2%** (vs SPY −18.2%). **11/11 positive calendar years (2016–2026).**
- **Untouched OOS (2025–2026):** **+14.4% CAGR** | **Sharpe 1.31** | **Max DD −9.0%**.

![V-Master 10-year equity, drawdown, and annual returns vs G8 baseline and SPY](vmaster_10y_chart.png)

Ablation tables: [`ablation_results.csv`](ablation_results.csv) and [`ablation_summary.txt`](ablation_summary.txt).

## GitHub Actions Setup
Scheduled runs start only after this workflow is on the default branch (`main`).

1. Merge this pull request into `main`.
2. Open **Settings → Secrets and variables → Actions** and add:
   - `ALPACA_API_KEY`
   - `ALPACA_SECRET_KEY`
   - `VOLUME_WEBHOOK_URL`
   - `VOLUME_WEBHOOK_SECRET`
   Use **paper** Alpaca keys only. The V-Master runner refuses any non-paper Alpaca URL and never prints secrets. The scanner signs webhook bodies with `X-Hub-Signature-256` and never prints the webhook URL or secret.
3. Hyperliquid needs no secrets. It reads public market data and writes local paper state under `hyperliquid_bot/state/`.
4. Test immediately from **Actions → V-Master Daily Paper Rebalance → Run workflow**, **Actions → Hyperliquid Daily Paper Rebalance → Run workflow**, or **Actions → Volume Spike Scanner → Run workflow**.

| Workflow | Schedule (UTC) | Command |
| --- | --- | --- |
| `.github/workflows/vmaster-daily.yml` | Mon–Fri `14:45` | `python vmaster/vmaster_bot.py --mode execute` |
| `.github/workflows/hyperliquid-daily.yml` | Daily `00:10` | `python hyperliquid_bot/hl_rs_bot.py --mode execute` |
| `.github/workflows/volume-scanner.yml` | Every 15 minutes | `python scanner/volume_scanner.py --execute` then `python scanner/breaking_news_fetcher.py` then `python scanner/trade_setups.py` then `python scanner/trade_journal.py` then `python scanner/event_radar.py` then `python scanner/night_watch.py` then `python scanner/drift_check.py` |
| `.github/workflows/breaking-news.yml` | Every 10 minutes | `python scanner/breaking_news_fetcher.py --skip-alpha` then `python scanner/trading_alpha_fetcher.py` |

If paper or scanner state files change, each workflow commits them back with `[skip ci]`.

## Volume Spike Scanner + 4-Role AI Desk
The scanner uses public Hyperliquid and Yahoo Finance data only. It needs no exchange API keys and spends no AI tokens. Every 15 minutes it:
1. Scores 1h volume spikes on the top 100 Hyperliquid perps by 24h notional volume and 100 liquid US stocks/ETFs.
2. Applies a 6-hour per-symbol cooldown stored in `scanner/state.json`.
3. Runs the **Flash-Crash Circuit Breaker (Vészfék)** on open Hyperliquid paper positions from `hyperliquid_bot/state/portfolio.json`. A CRITICAL `flash_crash_alert` fires when the adverse 1h move is at least 10% (drop for LONG, squeeze for SHORT), or when unrealized PnL is at most −15% with `vol_ratio >= 2.0`. Per-symbol cooldown is 4 hours under `flash_crash_alerts`. The latest `position_health` snapshot is stored in `scanner/state.json`. The breaker never places orders.
4. POSTs the top 3 new spikes to `VOLUME_WEBHOOK_URL`, signed with `VOLUME_WEBHOOK_SECRET`. Flash-crash alerts use the same webhook with `event: "flash_crash_alert"` and `severity: "CRITICAL"`.
5. Hands those alerts to the 4-role AI desk through the webhook.

Local dry-run (no POST, no state write):
```bash
python3 scanner/volume_scanner.py --dry-run
python3 scanner/test_flash_crash.py
```

## Breaking News & Hack Feed
`scanner/breaking_news.json` is refreshed by `scanner/breaking_news_fetcher.py` from free, keyless sources only: Tree of Alpha, public Telegram channel previews, and the DeFiLlama hacks API. The fetcher spends no AI tokens, needs no API keys, and never fails the volume scanner if an upstream feed times out. GitHub Actions runs it every 10 minutes, and the 15-minute volume-scanner workflow also refreshes the same file so the Mio Trading Desk stays current even when `schedule:` crons lag.

```bash
python3 scanner/breaking_news_fetcher.py --dry-run
python3 -m pytest tests/test_breaking_news.py
```

## Trading Alpha curated feed
`scanner/trading_alpha_feed.json` tracks the 11 public handles from the Trading Alpha list (`Makró`, `Kripto`, `Nyersanyag`, `Quant / AI`). `scanner/trading_alpha_fetcher.py` pulls free public X RSS bridges and, when those fail, keeps the previous items for that handle and supplements with labeled public RSS (`source_type: "rss"`). No API keys, no LLM calls. The Mio Trading Desk **Hírek** tab shows this feed above Breaking News.

```bash
python3 scanner/trading_alpha_fetcher.py --dry-run
python3 -m pytest tests/test_trading_alpha.py
```

## News + Volume Trade Setup Engine
`scanner/trade_setups.py` is a 0-token paper engine. Every 15 minutes, after the volume scanner and the breaking-news fetcher, it matches fresh volume spikes to headlines from the last 12 hours (direct ticker or oil / gold / silver / crypto themes), writes 1:2 and 1:3 RR entry–stop–target levels, and tracks each paper setup until TP, stop, or 48-hour expiry. Results land in `scanner/trade_setups.json` and appear on the Mio Trading Desk. The engine never places orders and cannot fail the scanner workflow.

```bash
python3 scanner/trade_setups.py --dry-run
python3 -m pytest tests/test_trade_setups.py
```

## Daily + 4H regime filter, daily loss stop, and learning journal
Each spike candidate is graded `PASS` / `WAIT` / `FAIL` from completed Daily and 4H structure (`scanner/regime_filter.py`). Paper entries default to `PASS` only. A hard UTC-day loss stop (`daily_stop_pct = -2.0`) blocks new paper entries after the scanner book is down 2% from the UTC-day start equity; open positions still follow SL/TP. After a stop-loss, the same symbol stays blocked for 4 hours (`SCANNER_STOP_COOLDOWN_HOURS`, any side by default via `SCANNER_STOP_COOLDOWN_ANY_SIDE`). Skipped re-entries are journaled as `cooldown_after_stop`. Target hits do not start this cooldown. `scanner/trade_journal.py` logs taken and skipped setups and scores skipped ideas with later candles only. All of these layers are 0-token.

## HyroTrader Two-Step paper profile
The scanner paper book defaults to HyroTrader Two-Step (Bybit USDT Perpetual) sizing: `0.5%` risk per trade, `0.055%` taker fee per side, `-2.0%` internal UTC daily stop, and a `2.0×` starting-balance notional cap. `scanner/paper_portfolio.json` stores a deterministic `hyrotrader_readiness` block for the March 2027 challenge dry-run.

Before a new Scanner paper fill or `ACTIVE` setup, `scanner/crowded_bet.py` skips a duplicate same-direction symbol already open on the Scanner book or Hyperliquid RS (`crowded_bet_same_symbol`) and caps concurrent same-direction crypto positions (`SCANNER_MAX_SAME_DIR_CRYPTO`, default `3`, skip reason `crowded_bet_direction_cap`). Missing Hyperliquid state is ignored. Skips are written to `scanner/trade_journal.json`.

```bash
python3 scanner/trade_journal.py --dry-run
python3 -m pytest tests/test_regime_filter.py tests/test_daily_stop.py tests/test_trade_journal.py
```

## Event Radar, Overfit Killer, Night Watch, and KILL switch
These layers are 0-token: no LLM or AI API calls.

- `scanner/event_radar.py` writes `scanner/event_radar.json` with the verified 2027 FOMC / CPI / NFP calendar (public BLS fetch with a built-in fallback). Unconfirmed dates are marked `unconfirmed: true`. The radar matches the next 7 days against open scanner, Hyperliquid, and V-Master positions and emits a read-only `HOLD` / `TRIM` / `PAUSE_NEW_ENTRIES` plan.
- `scanner/overfit_killer.py` is a causal next-bar backtester with a locked 70/30 split, 2× and 3× cost stress, a Harvey-Liu-Zhu / Bonferroni t-stat hurdle from `totalTrials`, and Attacker stress tests (`drop_top_5_trades`, `delayed_entry_1bar`, `shifted_start_date`). Default verdict is `KILL`. The ledger keeps every evaluated run, including KILL, and exposes `totalTrials` plus `adjustedTStatHurdle`. CLI: `python -m scanner.overfit_killer --demo`.
- `scanner/drift_check.py` writes `scanner/drift_check.json` with `OK` / `WATCH` / `RETIRE` for the three paper strategies. Fewer than 10 closed trades stays `OK` and is labeled `Kevés minta`.
- A hard `KILL` file at the repo root or `scanner/KILL`, or `TRADING_BOT_KILL=1`, blocks new paper entries while SL/TP management continues. Skipped signals are journaled as `KILL_SWITCH`.
- `scanner/night_watch.py` writes `scanner/night_watch.json` with `OK` / `WARNING` / `CRITICAL` status. It never opens a position. A `CRITICAL` alert pings `N8N_ERROR_WEBHOOK_URL` when that secret is set.

```bash
python3 scanner/event_radar.py --dry-run --no-fetch
python3 scanner/night_watch.py --dry-run --no-probe
python3 -m scanner.overfit_killer --demo
python3 scanner/drift_check.py --dry-run
python3 -m pytest tests/test_event_radar.py tests/test_overfit_killer.py tests/test_night_watch.py tests/test_kill_switch.py tests/test_crowded_bet.py tests/test_drift_check.py
```

## Local Quick Start
```bash
pip install -r requirements.txt

# V-Master (Alpaca Paper)
export ALPACA_API_KEY="your_paper_key"
export ALPACA_SECRET_KEY="your_paper_secret"
python3 vmaster/vmaster_bot.py --mode status
python3 vmaster/vmaster_bot.py --mode dry-run
python3 vmaster/vmaster_bot.py --mode execute
python3 vmaster/vmaster_bot.py --mode report

# Hyperliquid paper bot (no keys)
python3 hyperliquid_bot/hl_rs_bot.py --mode dry-run
python3 hyperliquid_bot/hl_rs_bot.py --mode execute
python3 hyperliquid_bot/hl_rs_bot.py --mode report --live-mark

# Volume spike scanner
python3 scanner/volume_scanner.py --dry-run
python3 -m pytest tests scanner/test_flash_crash.py scanner/test_paper_trader.py

# Shared 4-quadrant macro regime
python3 macro/macro_regime.py
```

> **Safety:** V-Master is hard-locked to `https://paper-api.alpaca.markets` and includes a 3% daily loss circuit breaker. Hyperliquid mainnet access is read-only market data; the daily workflow never sends real-money orders.
