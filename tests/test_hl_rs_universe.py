"""Hyperliquid RS universe expansion and short-history skip behaviour."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hyperliquid_bot.hl_rs_bot import (
    CORE12,
    MIN_DAILY_BARS_FOR_SCORE,
    TOP_K,
    UNIVERSE,
    compute_signals_and_macro,
)

EXPECTED_UNIVERSE = [
    "BTC", "ETH", "SOL", "HYPE", "VVV", "SUI",
    "XRP", "DOGE", "AVAX", "LINK", "AAVE", "TAO",
    "ZEC", "NEAR", "PUMP", "STRK", "XMR", "ENA", "UNI", "BNB", "PAXG",
    "kPEPE", "FARTCOIN", "WIF", "SPX", "kBONK",
]


def _dates(n: int) -> list[str]:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]


def _series(n: int, start_px: float, drift: float) -> dict[str, float]:
    out = {}
    px = start_px
    for i, d in enumerate(_dates(n)):
        shock = 0.03 if i % 2 == 0 else -0.02
        px *= 1.0 + drift + shock
        if px <= 0:
            px = start_px
        out[d] = px
    return out


class FakeClient:
    def __init__(self, candles: dict[str, dict[str, float]], fail: set[str] | None = None):
        self.candles = candles
        self.fail = fail or set()

    def get_completed_daily_candles(self, coin: str, days_back: int = 230) -> dict[str, float]:
        if coin in self.fail:
            raise RuntimeError(f"simulated candle failure for {coin}")
        return dict(self.candles.get(coin) or {})


def _meta(coins: list[str]) -> dict[str, dict]:
    return {
        coin: {
            "szDecimals": 2,
            "maxLeverage": 10.0,
            "markPx": 100.0,
            "oraclePx": 100.0,
            "midPx": 100.0,
            "funding1h": 0.00001,
            "openInterest": 1.0,
            "dayNtlVlm": 1.0,
        }
        for coin in coins
    }


def test_universe_is_26_unique_live_symbols():
    assert UNIVERSE == EXPECTED_UNIVERSE
    assert len(UNIVERSE) == 26
    assert len(set(UNIVERSE)) == 26
    assert CORE12 == EXPECTED_UNIVERSE[:12]
    assert TOP_K == 3
    for coin in ("ZEC", "XMR", "kPEPE", "SPX", "kBONK", "PAXG"):
        assert coin in UNIVERSE


def test_short_history_coin_is_skipped_without_crashing():
    candles = {}
    for i, coin in enumerate(UNIVERSE):
        candles[coin] = _series(80, 100.0 + i, 0.002 + i * 0.0003)
    candles["kBONK"] = _series(MIN_DAILY_BARS_FOR_SCORE - 1, 0.002, 0.01)
    client = FakeClient(candles, fail={"SPX"})
    sig = compute_signals_and_macro(client, _meta(UNIVERSE), vt=0.35, lev=1.0)

    skipped = {coin for coin, _ in sig["skipped_coins"]}
    ranked = {coin for coin, _ in sig["ranked_scores"]}
    assert "kBONK" in skipped
    assert "SPX" in skipped
    assert "kBONK" not in ranked
    assert "SPX" not in ranked
    assert "ZEC" in ranked
    assert "XMR" in ranked
    assert "kPEPE" in ranked
    assert len(sig["ranked_scores"]) >= 2 * TOP_K
    assert len(sig["target_weights"]) == 2 * TOP_K
