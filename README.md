# Trading Bots (Paper Only)

Two production paper-trading bots with daily GitHub Actions execution:

1. **V-Master Turbo** (`vmaster/vmaster_bot.py`) — Alpaca Paper multi-sleeve engine, hard-locked to `https://paper-api.alpaca.markets`.
2. **Hyperliquid Core12 RS Long/Short** (`hyperliquid_bot/hl_rs_bot.py`) — local paper ledger using public Hyperliquid market data. No API keys required.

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
4. **5-pillar macro dashboard:** live telemetry plus an advisory F4 Z-score shadow. Execution stays on pure V-Master Turbo.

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
   Use **paper** keys only. The V-Master runner refuses any non-paper Alpaca URL and never prints secrets.
3. Hyperliquid needs no secrets. It reads public market data and writes local paper state under `hyperliquid_bot/state/`.
4. Test immediately from **Actions → V-Master Daily Paper Rebalance → Run workflow** or **Actions → Hyperliquid Daily Paper Rebalance → Run workflow**.

| Workflow | Schedule (UTC) | Command |
| --- | --- | --- |
| `.github/workflows/vmaster-daily.yml` | Mon–Fri `14:45` | `python vmaster/vmaster_bot.py --mode execute` |
| `.github/workflows/hyperliquid-daily.yml` | Daily `00:10` | `python hyperliquid_bot/hl_rs_bot.py --mode execute` |

If paper state files change, each workflow commits them back with `[skip ci]`.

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
```

> **Safety:** V-Master is hard-locked to `https://paper-api.alpaca.markets` and includes a 3% daily loss circuit breaker. Hyperliquid mainnet access is read-only market data; the daily workflow never sends real-money orders.
