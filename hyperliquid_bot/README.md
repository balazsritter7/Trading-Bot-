# Hyperliquid 26-coin RS Long/Short — Paper & Testnet Bot

Production paper/shadow trading bot (with optional Hyperliquid Testnet mirroring) for the calibrated **26-coin Risk-Adjusted Relative Strength Long/Short** strategy.

## Safety Guarantee
- **ZERO real-money orders.** Mainnet (`https://api.hyperliquid.xyz/info`) is accessed strictly read-only for live candles, mark/oracle prices, L2 orderbook spreads, and exact historical hourly funding rates.
- Testnet execution (`https://api.hyperliquid-testnet.xyz`) is disabled by default and activates **only** if both `--testnet` is passed and `HL_TESTNET_PRIVATE_KEY` is set in the environment.

## Calibrated Live Strategy
- **Universe (26 Hyperliquid perps):** `BTC, ETH, SOL, HYPE, VVV, SUI, XRP, DOGE, AVAX, LINK, AAVE, TAO, ZEC, NEAR, PUMP, STRK, XMR, ENA, UNI, BNB, PAXG, kPEPE, FARTCOIN, WIF, SPX, kBONK`
- **History guard:** a coin with fewer than 21 completed daily candles, or a failed candle fetch, is skipped for that run instead of aborting the whole rebalance. Top 3 / Bottom 3 ranking still requires at least 6 scored coins.
- **Signal:** 14-day return / 20-day annualized volatility (strictly completed UTC daily bars, zero lookahead)
- **Portfolio:** Long Top 3 (+60%, +20% each) / Short Bottom 3 (-40%, -13.33% each)
- **Regime Filter:** Active only when `BTC completed 1d close > SMA20` (otherwise 100% Cash)
- **Risk Sizing:** `VT35 / 1.00x` leverage, daily `R1` rebalance (hard gross leverage cap `3.0x`)
- **Inverse-vol weights:** Top 3 / Bottom 3 keep the 60/40 budget, but names are weighted by inverse 20-day vol. High-vol / memecoin perps (`FARTCOIN`, `kPEPE`, `SPX`, `kBONK`, `WIF`, `ZEC`) are capped at `10%` base weight and `12%` after leverage.
- **Turnover buffer:** same-side partial rebalances are skipped when the notional drift is below `3%` of equity or `$150` (`HL_REBALANCE_DEADBAND_FRAC`, `HL_MIN_TRADE_NOTIONAL_USD`). Opens, flips, flatten-to-cash, and stop exits still trade.
- **Rank hysteresis:** an existing long/short is kept while it remains inside Top/Bottom `K+2`, so a one-rank wobble does not force a full rotation.
- **Per-position stop:** checked on every run; flatten if the adverse move is `<= -6%` or `>= 2.5 × ATR14`.
- **Drawdown brake:** peak-to-trough DD `<= -4.0%` halves target gross; `<= -6.5%` goes to cash. After a cash brake, RISK-ON recovery resumes at half size until DD is better than `-3%`. The BTC `<= SMA20` cash filter stays in force.
- **Macro throttle:** if the shared 4-quadrant model reports total Risk-Off probability `>= 60%`, target gross exposure is scaled by `0.75×`. The 60/40 RS long-short book stays intact. The snapshot is stored in `portfolio.json` as `last_macro_regime`.
- **Paper Execution Realism:** Live HL L2 top-of-book bid/ask + `1.5 bps` extra slippage + `3.5 bps` HL taker fee + exact hourly funding settlement from `/info fundingHistory`.

## CLI Usage
Run from the repository root:

```bash
pip install -r requirements.txt

# 1. Dry-run (live signals + macro readout + proposed orders, no state mutation)
python3 hyperliquid_bot/hl_rs_bot.py --mode dry-run

# 2. Execute daily paper rebalance (idempotent per completed UTC daily bar)
python3 hyperliquid_bot/hl_rs_bot.py --mode execute

# 3. Print Go/No-Go Paper Scorecard (add --live-mark to refresh live prices)
python3 hyperliquid_bot/hl_rs_bot.py --mode report --live-mark
```

The default paper state directory is `hyperliquid_bot/state/`, resolved from the script location so GitHub Actions can invoke the bot from the repo root.

## State & Ledger Files (`state/`)
- `state/portfolio.json` — Persistent positions, cash, realized/unrealized PnL, cumulative funding & fees, peak equity, max DD, and idempotency markers.
- `state/trades.csv` — Append-only paper execution log with live bid/ask spread, slippage, and fees.
- `state/equity_curve.csv` — Daily equity curve (showing both `$10,000` full paper scale and `35% / $3,500` allocation scale).

## Daily GitHub Actions Schedule
Hyperliquid daily candles close at `00:00 UTC`. The workflow runs 10 minutes later:
- **UTC:** `00:10` daily (`10 0 * * *`)
- Manual test: **Actions → Hyperliquid Daily Paper Rebalance → Run workflow**

## Plugging In a Hyperliquid Testnet Wallet Later (Optional)
1. Create a **dedicated throwaway Ethereum wallet** (never use a mainnet wallet with real funds).
2. Claim free Mock USDC on the Hyperliquid Testnet faucet (`https://app.hyperliquid-testnet.xyz/drip`).
3. Install the optional SDK:
   ```bash
   pip install hyperliquid-python-sdk eth-account
   ```
4. Export the testnet-only key and run with `--testnet`:
   ```bash
   export HL_TESTNET_PRIVATE_KEY="0x..."
   python3 hyperliquid_bot/hl_rs_bot.py --mode execute --testnet
   ```
