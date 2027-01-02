"""Risk controls for Hyperliquid RS: deadband, hysteresis, vol cap, stops, DD brake."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hyperliquid_bot.hl_rs_bot import (
    DD_BRAKE_CASH_PCT,
    DD_BRAKE_HALF_PCT,
    HIGH_VOL_COINS,
    MAX_ABS_WEIGHT_HIGH_VOL,
    MIN_TRADE_NOTIONAL_USD,
    POSITION_STOP_PCT,
    REBALANCE_DEADBAND_FRAC,
    apply_drawdown_brake,
    apply_live_risk_overlays,
    build_proposed_orders,
    inverse_vol_capped_weights,
    load_portfolio,
    position_stop_hit,
    resolve_dd_brake_mode,
    select_long_short_books,
    should_skip_partial_rebalance,
)


def _meta(coins, mark=100.0):
    return {
        coin: {"szDecimals": 2, "markPx": float(mark), "maxLeverage": 10.0}
        for coin in coins
    }


def test_deadband_skips_tiny_partial_rebalance():
    equity = 10_000.0
    # $100 drift is below both the $150 floor and the 3% equity band.
    assert should_skip_partial_rebalance(20.0, 21.0, 100.0, equity) is True
    # $200 is above $150 but still below 3% of $10k ($300).
    assert should_skip_partial_rebalance(20.0, 22.0, 200.0, equity) is True
    # $400 is outside the deadband and should trade.
    assert should_skip_partial_rebalance(20.0, 24.0, 400.0, equity) is False
    # Full exits and new opens are never treated as partials.
    assert should_skip_partial_rebalance(20.0, 0.0, 2_000.0, equity) is False
    assert should_skip_partial_rebalance(0.0, 20.0, 2_000.0, equity) is False

    state = {"positions": {"BTC": {"qty": 20.0}}}
    orders = build_proposed_orders(state, {"BTC": 0.21}, _meta(["BTC"]), equity)
    assert orders == []

    flatten = build_proposed_orders(state, {}, _meta(["BTC"]), equity)
    assert len(flatten) == 1
    assert flatten[0]["reason"] == "FLATTEN_RISK_OFF"
    assert MIN_TRADE_NOTIONAL_USD >= 150.0
    assert REBALANCE_DEADBAND_FRAC >= 0.03


def test_rank_hysteresis_avoids_needless_churn():
    ranked = [
        ("AAA", 5.0),
        ("BBB", 4.0),
        ("DDD", 3.1),
        ("CCC", 3.0),
        ("EEE", 2.0),
        ("FFF", 1.0),
        ("GGG", 0.0),
        ("HHH", -1.0),
        ("III", -2.0),
    ]
    # CCC slipped from rank 3 to rank 4; still inside K+2 so the long is kept.
    held = {
        "AAA": {"qty": 1.0},
        "BBB": {"qty": 1.0},
        "CCC": {"qty": 1.0},
        "GGG": {"qty": -1.0},
        "HHH": {"qty": -1.0},
        "III": {"qty": -1.0},
    }
    longs, shorts = select_long_short_books(ranked, held, top_k=3, hysteresis=2)
    assert longs == ["AAA", "BBB", "CCC"]
    assert "DDD" not in longs
    assert set(shorts) == {"GGG", "HHH", "III"}

    # Without incumbents the raw top-3 would rotate CCC out for DDD.
    fresh_longs, _ = select_long_short_books(ranked, None, top_k=3, hysteresis=2)
    assert fresh_longs == ["AAA", "BBB", "DDD"]

    # A long that falls outside K+2 is replaced.
    broken = dict(held)
    ranked_drop = [
        ("AAA", 5.0),
        ("BBB", 4.0),
        ("DDD", 3.5),
        ("EEE", 3.0),
        ("FFF", 2.5),
        ("CCC", 2.0),
        ("GGG", 0.0),
        ("HHH", -1.0),
        ("III", -2.0),
    ]
    longs_drop, _ = select_long_short_books(ranked_drop, broken, top_k=3, hysteresis=2)
    assert "CCC" not in longs_drop
    assert longs_drop == ["AAA", "BBB", "DDD"]


def test_volatility_cap_limits_high_vol_names():
    longs = ["ZEC", "BTC", "ETH"]
    shorts = ["AAA", "BBB", "CCC"]
    # Very low ZEC vol would otherwise dominate the long book.
    vols = {
        "ZEC": 0.05,
        "BTC": 0.40,
        "ETH": 0.45,
        "AAA": 0.50,
        "BBB": 0.55,
        "CCC": 0.60,
    }
    weights = inverse_vol_capped_weights(longs, shorts, vols)
    assert "ZEC" in HIGH_VOL_COINS
    assert abs(weights["ZEC"]) <= MAX_ABS_WEIGHT_HIGH_VOL + 1e-12
    assert abs(weights["ZEC"]) <= 0.10 + 1e-12
    assert weights["BTC"] > 0 and weights["ETH"] > 0
    assert weights["AAA"] < 0
    long_sum = weights["ZEC"] + weights["BTC"] + weights["ETH"]
    assert long_sum <= 0.60 + 1e-9


def test_per_position_stop_triggers_on_pct_and_atr():
    assert POSITION_STOP_PCT == -6.0
    assert position_stop_hit(1.0, 100.0, 93.9) is True
    assert position_stop_hit(1.0, 100.0, 95.0) is False
    assert position_stop_hit(-1.0, 100.0, 106.1) is True
    assert position_stop_hit(-1.0, 100.0, 104.0) is False
    # 2.5 * ATR(2.0) = 5.0 price units; -5% is inside the pct stop but hits ATR.
    assert position_stop_hit(1.0, 100.0, 94.9, atr=2.0) is True
    assert position_stop_hit(-1.0, 100.0, 105.1, atr=2.0) is True
    assert position_stop_hit(1.0, 100.0, 96.0, atr=2.0) is False

    state = {
        "equity_usd": 10_000.0,
        "peak_equity_usd": 10_000.0,
        "positions": {"ZEC": {"qty": 2.0, "avg_entry_px": 100.0}},
        "dd_brake": {"mode": "normal"},
    }
    sig = {
        "regime_on": True,
        "regime_label": "RISK-ON (BTC > SMA20)",
        "target_weights": {"ZEC": 0.10, "BTC": 0.20},
        "target_gross_x": 0.30,
        "target_net_x": 0.30,
        "effective_scale": 1.0,
        "atr14_by_coin": {"ZEC": 1.0},
    }
    out = apply_live_risk_overlays(sig, state, {"ZEC": {"markPx": 93.0}, "BTC": {"markPx": 100.0}})
    assert "ZEC" in out["stopped_coins"]
    assert "ZEC" not in out["target_weights"]
    orders = build_proposed_orders(
        state,
        out["target_weights"],
        _meta(["ZEC", "BTC"]),
        10_000.0,
        stopped_coins=out["stopped_coins"],
    )
    zec = [o for o in orders if o["coin"] == "ZEC"]
    assert zec and zec[0]["reason"] == "STOP_LOSS"
    assert zec[0]["tgt_qty"] == 0.0


def test_drawdown_brake_halves_then_goes_to_cash():
    assert DD_BRAKE_HALF_PCT == -4.0
    assert DD_BRAKE_CASH_PCT == -6.5
    assert resolve_dd_brake_mode(-3.9, "normal", True) == "normal"
    assert resolve_dd_brake_mode(-4.0, "normal", True) == "half"
    assert resolve_dd_brake_mode(-6.5, "normal", True) == "cash"

    base_sig = {
        "regime_on": True,
        "regime_label": "RISK-ON (BTC > SMA20)",
        "target_weights": {"BTC": 0.20, "ETH": -0.10},
        "target_gross_x": 0.30,
        "target_net_x": 0.10,
        "effective_scale": 1.0,
    }
    half_state = {
        "equity_usd": 9_600.0,
        "peak_equity_usd": 10_000.0,
        "positions": {},
        "dd_brake": {"mode": "normal"},
    }
    half = apply_drawdown_brake(base_sig, half_state)
    assert half["dd_brake_mode"] == "half"
    assert abs(half["target_weights"]["BTC"] - 0.10) < 1e-12
    assert abs(half["target_weights"]["ETH"] + 0.05) < 1e-12
    assert abs(half["target_gross_x"] - 0.15) < 1e-12

    cash_state = {
        "equity_usd": 9_350.0,  # -6.50% peak-to-trough
        "peak_equity_usd": 10_000.0,
        "positions": {"BTC": {"qty": 1.0}},
        "dd_brake": {"mode": "half"},
    }
    cash = apply_drawdown_brake(base_sig, cash_state)
    assert cash["dd_brake_mode"] == "cash"
    assert cash["target_weights"] == {}
    assert cash["target_gross_x"] == 0.0
    assert "RISK-OFF" in cash["regime_label"]

    # BTC SMA20 RISK-OFF still forces cash even with a healthy equity curve.
    risk_off = apply_drawdown_brake(
        {
            **base_sig,
            "regime_on": False,
            "regime_label": "RISK-OFF / CASH (BTC <= SMA20)",
            "target_weights": {},
            "target_gross_x": 0.0,
            "target_net_x": 0.0,
        },
        {"equity_usd": 10_000.0, "peak_equity_usd": 10_000.0, "dd_brake": {"mode": "normal"}},
    )
    assert risk_off["target_weights"] == {}
    assert "BTC <= SMA20" in risk_off["regime_label"]


def test_existing_saved_state_json_still_loads(tmp_path):
    src = ROOT / "hyperliquid_bot" / "state" / "portfolio.json"
    raw = json.loads(src.read_text())
    dest = tmp_path / "portfolio.json"
    dest.write_text(json.dumps(raw))
    loaded, existed = load_portfolio(str(tmp_path), 10_000.0, 0.35, 1.0, False)
    assert existed is True
    assert loaded["starting_capital_usd"] == raw["starting_capital_usd"]
    assert loaded["peak_equity_usd"] == raw["peak_equity_usd"]
    assert loaded["max_drawdown_pct"] == raw["max_drawdown_pct"]
    assert loaded["positions"] == raw["positions"]
    assert loaded["total_trades"] == raw["total_trades"]
    # Desk parser only needs these keys; extra brake metadata must stay optional.
    for key in (
        "cash_usd",
        "equity_usd",
        "last_regime",
        "cumulative_fees_usd",
        "cumulative_funding_usd",
    ):
        assert key in loaded
