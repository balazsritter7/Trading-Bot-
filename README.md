# V-Master Trading Bot (Alpaca Paper)

**Zero-Survivorship-Bias, 100% Alpaca-Tradable Multi-Sleeve Systematic Portfolio Engine.**

## Architecture (`VM1_50G8_50Crypto`)
1. **Sleeve 1 (50% Capital) — Upgraded Keller BAA 2x (`G8_U12_4Tranche_CG`):**
   - **Canaries:** `SPY`, `EFA`, `EEM`, `AGG` (13612W momentum).
   - **Offensive** (all 4 canaries > 0): top-2 of `QLD`, `SSO`, `UGL`, `QQQ`.
   - **Defensive** (any canary <= 0): top-2 of `BIL`, `IEF`, `UUP`, `GLD`.
   - **4-Tranche Weekly Rebalancing:** 4 staggered tranches (each rebalanced every 4 weeks) eliminate month-end timing luck.
   - **Intra-Month Crash Guard:** Daily check on held leveraged ETFs (`QLD`, `SSO`, `UGL`); if `Close < SMA(50)` or `20d Vol > 35%`, immediately de-risks into top defensive ETF or `BIL`.
2. **Sleeve 2 (50% Capital) — Alpaca Crypto Chandelier Trend (`J3_Alpaca_Crypto`):**
   - **Universe:** `BTC/USD`, `ETH/USD`, `SOL/USD`, `LINK/USD`, `XRP/USD`, `AVAX/USD` (100% Alpaca-tradable).
   - **Entry:** 20-day breakout above `SMA(200)` (max 3 positions, capped at 30% of sleeve each).
   - **Exit:** `3x ATR(14)` Chandelier trailing stop.
   - **Cash Parking:** Idle cash automatically parked in `BIL` (1–3 month US T-Bills).

## 10-Year Backtest Results (2016–2026, Strict Train / Val / Untouched OOS)
- **Full 10Y (2016–2026):** **+16.0% CAGR** | **Sharpe 1.69** | **Max DD −10.4%** | **Calmar 1.53** (vs SPY: +14.2% CAGR, 0.83 Sharpe, −33.7% Max DD).
- **2022 Bear Market:** **+1.2%** (vs SPY −18.2%). **11/11 positive calendar years (2016–2026).**
- **Untouched OOS (2025–2026):** **+14.4% CAGR** | **Sharpe 1.31** | **Max DD −9.0%**.
- **Monte Carlo 1Y 95th-pct Worst DD:** **−10.3%**.
- **Pairwise Sleeve Correlation:** **0.04**.

![V-Master 10-year equity, drawdown, and annual returns vs G8 baseline and SPY](vmaster_10y_chart.png)

Ablation tables: [`ablation_results.csv`](ablation_results.csv) and [`ablation_summary.txt`](ablation_summary.txt).

## Quick Start (Paper Trading Only)
```bash
pip install -r requirements.txt
export ALPACA_API_KEY="your_paper_key"
export ALPACA_SECRET_KEY="your_paper_secret"

python3 vmaster_bot.py --mode status    # Live BAA canary, crash-guard & crypto signals
python3 vmaster_bot.py --mode dry-run   # Preview exact rebalance orders (no orders placed)
python3 vmaster_bot.py --mode execute   # Execute rebalance on Alpaca Paper
python3 vmaster_bot.py --mode report    # 6-month validation scorecard
```
> **Safety:** `vmaster_bot.py` is hard-locked to `https://paper-api.alpaca.markets` and includes a 3% daily loss circuit breaker.
