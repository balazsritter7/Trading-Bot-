"""HyroTrader Two-Step paper defaults: 0.5% risk, 0.055% fee, 2x notional, readiness."""
from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import paper_trader as pt  # noqa: E402

NOW = datetime(2026, 12, 29, 16, 0, tzinfo=timezone.utc)


def _spike(symbol: str = "AAA") -> dict:
    return {
        "symbol": symbol,
        "asset_class": "crypto",
        "direction": "UP",
        "price": 100.0,
        "entry": 100.0,
        "stop_loss": 97.0,
        "target_2r": 106.0,
        "grade": "PASS",
        "bar_time_utc": "2026-12-29T15:00:00Z",
    }


def test_default_risk_is_half_percent():
    assert pt.risk_per_trade_pct() == 0.5
    qty = pt.size_qty(10_000.0, 100.0, 97.0)
    risk_budget = 10_000.0 * 0.005
    per_unit = 3.0 + 100.0 * (pt.fee_rate() + pt.SLIPPAGE_RATE) * 2.0
    assert abs(qty - min(risk_budget / per_unit, (10_000.0 * pt.MAX_POSITION_FRACTION) / 100.0)) < 1e-9
    assert qty * 3.0 < 60.0


def test_bybit_taker_fee_is_055_pct_per_side():
    assert pt.fee_pct_per_side() == 0.055
    assert abs(pt.fee_usd(1.0, 100.0) - 0.055) < 1e-12
    assert abs(pt.fee_usd(2.0, 50.0) - 0.055) < 1e-12


def test_notional_cap_sizes_down_or_skips():
    book = pt.new_portfolio(NOW)
    book["open_positions"] = [
        {"symbol": "HELD", "side": "LONG", "qty": 199.0, "entry": 100.0, "mark_px": 100.0, "stop": 90.0, "target": 120.0}
    ]
    qty, capped = pt.apply_notional_cap(book, 20.0, 100.0)
    assert capped is True
    assert abs(qty - 1.0) < 1e-9  # $20,000 cap - $19,900 open = $100 room -> 1 unit at $100

    book["open_positions"][0]["qty"] = 200.0
    qty, capped = pt.apply_notional_cap(book, 5.0, 100.0)
    assert capped is True
    assert qty == 0.0


def test_execute_cycle_skips_when_two_x_cap_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.new_portfolio(NOW)
        book["open_positions"] = [
            {
                "symbol": "HELD",
                "side": "LONG",
                "qty": 200.0,
                "entry": 100.0,
                "mark_px": 100.0,
                "stop": 10.0,
                "target": 200.0,
                "opened_at_utc": pt.iso(NOW - timedelta(hours=1)),
            }
        ]
        pt.save_portfolio(book, path)
        book = pt.run_execute_cycle(
            [_spike("NEW")],
            {"HELD": {"h": 100.2, "l": 99.8, "c": 100.0}, "NEW": {"h": 100.2, "l": 99.8, "c": 100.0}},
            now=NOW + timedelta(minutes=15),
            path=path,
        )
        assert all(pos["symbol"] != "NEW" for pos in book["open_positions"])
        assert any(row["skip_reason"] == "MAX_EXPOSURE_2X" for row in book["last_cycle"]["skipped"])


def test_readiness_uses_observed_metrics_and_flags_breach():
    book = pt.new_portfolio(NOW)
    book["equity_usd"] = 9_400.0
    book["equity_history"] = [
        {"timestamp_utc": "2026-12-29T00:00:00Z", "equity_usd": 10_000.0},
        {"timestamp_utc": "2026-12-29T16:00:00Z", "equity_usd": 9_400.0},
    ]
    ready = pt.compute_hyrotrader_readiness(book)
    assert ready["cumulative_return_pct"] == -6.0
    assert ready["worst_daily_dd_pct"] <= -5.0
    assert ready["worst_static_dd_pct"] <= -6.0
    assert ready["status"] == "BREACH"
    assert ready["notional_cap_usd"] == 20_000.0

    fresh = pt.compute_hyrotrader_readiness(pt.new_portfolio(NOW))
    assert fresh["trading_days"] == 0
    assert fresh["status"] == "FIGYELEM"
    assert fresh["phase1_target_pct"] == 10.0
    assert fresh["phase2_target_pct"] == 5.0
