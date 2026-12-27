#!/usr/bin/env python3
"""Unit tests for the Volume Spike Scanner paper portfolio (Strategy #3)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCANNER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCANNER_DIR))

import paper_trader as pt  # noqa: E402


NOW = datetime(2026, 12, 27, 16, 0, tzinfo=timezone.utc)


def _spike(symbol="AAA", direction="UP", price=100.0, stop=95.0, target=110.0,
           bar_time="2026-12-27T15:00:00Z") -> dict:
    return {
        "symbol": symbol,
        "asset_class": "crypto",
        "direction": direction,
        "price": price,
        "bar_return_pct": 2.0 if direction == "UP" else -2.0,
        "bar_time_utc": bar_time,
        "vol_ratio": 3.0,
        "pullback_entry": price,
        "stop_loss": stop,
        "target_2r": target,
    }


class SizingTests(unittest.TestCase):
    def test_risks_one_percent_of_equity(self):
        sized = pt.size_position(10_000.0, 10_000.0, "LONG", 100.0, 95.0)
        self.assertIsNotNone(sized)
        self.assertAlmostEqual(sized["qty"], 20.0)  # $100 risk / $5 stop
        self.assertAlmostEqual(sized["notional_usd"], 2000.0)
        self.assertFalse(sized["capped"])
        self.assertAlmostEqual(sized["risk_usd"], 100.0)

    def test_caps_notional_at_25_percent(self):
        sized = pt.size_position(10_000.0, 10_000.0, "LONG", 100.0, 99.9)
        self.assertIsNotNone(sized)
        self.assertTrue(sized["capped"])
        self.assertAlmostEqual(sized["notional_usd"], 2500.0, places=4)
        self.assertAlmostEqual(sized["qty"], 25.0, places=6)
        self.assertLess(sized["risk_usd"], 100.0)

    def test_rejects_stop_on_wrong_side(self):
        self.assertIsNone(pt.size_position(10_000.0, 10_000.0, "LONG", 100.0, 101.0))
        self.assertIsNone(pt.size_position(10_000.0, 10_000.0, "SHORT", 100.0, 99.0))


class FeeSlippageTests(unittest.TestCase):
    def test_long_entry_and_exit_fills(self):
        self.assertAlmostEqual(pt.apply_slippage(100.0, "LONG", True), 100.05)
        self.assertAlmostEqual(pt.apply_slippage(100.0, "LONG", False), 99.95)
        self.assertAlmostEqual(pt.apply_slippage(100.0, "SHORT", True), 99.95)
        self.assertAlmostEqual(pt.apply_slippage(100.0, "SHORT", False), 100.05)

    def test_fee_is_five_bps_of_notional(self):
        self.assertAlmostEqual(pt.fee_usd(10.0, 100.05), 10.0 * 100.05 * 0.0005)

    def test_round_trip_pnl_includes_both_sides(self):
        book = pt.new_portfolio(NOW)
        spike = _spike(stop=90.0, target=130.0)
        pos = pt.open_from_spike(book, spike, 100.0, NOW)
        self.assertIsNotNone(pos)
        qty = pos["qty"]
        entry_fill = 100.05
        self.assertAlmostEqual(pos["entry"], entry_fill)
        entry_fee = qty * entry_fill * 0.0005
        self.assertAlmostEqual(pos["entry_fee_usd"], entry_fee, places=6)

        trade = pt.close_position(book, pos, 110.0, "target2R", NOW + timedelta(hours=1))
        exit_fill = 110.0 * 0.9995
        exit_fee = qty * exit_fill * 0.0005
        expected = qty * (exit_fill - entry_fill) - entry_fee - exit_fee
        self.assertAlmostEqual(trade["exit"], round(exit_fill, 5), places=5)
        self.assertAlmostEqual(trade["pnl_usd"], expected, places=5)
        self.assertAlmostEqual(trade["entry_fee_usd"], entry_fee, places=5)
        self.assertAlmostEqual(trade["exit_fee_usd"], exit_fee, places=5)
        self.assertEqual(book["open_positions"], [])


class ExitRuleTests(unittest.TestCase):
    def _open_long(self):
        book = pt.new_portfolio(NOW)
        spike = _spike()
        pos = pt.open_from_spike(book, spike, 100.0, NOW)
        self.assertIsNotNone(pos)
        pt.refresh_portfolio_totals(book, {"AAA": 100.0}, NOW)
        return book

    def test_stop_hit_closes_long(self):
        book = self._open_long()
        closed = pt.manage_open_positions(book, {"AAA": 94.9}, NOW + timedelta(minutes=15))
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["reason"], "stop")
        self.assertEqual(closed[0]["symbol"], "AAA")
        self.assertLess(closed[0]["pnl_usd"], 0)
        self.assertEqual(book["open_positions"], [])

    def test_target_2r_hit_closes_long(self):
        book = self._open_long()
        closed = pt.manage_open_positions(book, {"AAA": 110.0}, NOW + timedelta(minutes=15))
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["reason"], "target2R")
        self.assertGreater(closed[0]["pnl_usd"], 0)
        self.assertGreater(closed[0]["r_multiple"], 1.5)

    def test_short_stop_and_target(self):
        book = pt.new_portfolio(NOW)
        spike = _spike(direction="DOWN", stop=105.0, target=90.0)
        pos = pt.open_from_spike(book, spike, 100.0, NOW)
        self.assertIsNotNone(pos)
        self.assertEqual(pos["side"], "SHORT")
        closed = pt.manage_open_positions(book, {"AAA": 90.0}, NOW + timedelta(minutes=15))
        self.assertEqual(closed[0]["reason"], "target2R")

        book = pt.new_portfolio(NOW)
        pt.open_from_spike(book, spike, 100.0, NOW)
        closed = pt.manage_open_positions(book, {"AAA": 105.1}, NOW + timedelta(minutes=15))
        self.assertEqual(closed[0]["reason"], "stop")

    def test_time_stop_after_48_hours(self):
        book = self._open_long()
        later = NOW + timedelta(hours=47, minutes=59)
        closed = pt.manage_open_positions(book, {"AAA": 101.0}, later)
        self.assertEqual(closed, [])
        self.assertEqual(len(book["open_positions"]), 1)

        closed = pt.manage_open_positions(book, {"AAA": 101.0}, NOW + timedelta(hours=48))
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["reason"], "time")
        self.assertEqual(book["open_positions"], [])


class PortfolioConstraintTests(unittest.TestCase):
    def test_max_four_positions_and_one_per_symbol(self):
        book = pt.new_portfolio(NOW)
        spikes = [
            _spike("AAA", price=100.0, stop=95.0, target=110.0),
            _spike("BBB", price=50.0, stop=47.0, target=56.0),
            _spike("CCC", price=20.0, stop=19.0, target=22.0),
            _spike("DDD", price=10.0, stop=9.5, target=11.0),
            _spike("EEE", price=8.0, stop=7.6, target=8.8),
            _spike("AAA", price=100.0, stop=95.0, target=110.0, bar_time="2026-12-27T16:00:00Z"),
        ]
        prices = {"AAA": 100.0, "BBB": 50.0, "CCC": 20.0, "DDD": 10.0, "EEE": 8.0}
        opened = pt.open_new_spikes(book, spikes, prices, NOW)
        self.assertEqual(len(opened), 4)
        self.assertEqual(len(book["open_positions"]), 4)
        self.assertEqual({p["symbol"] for p in book["open_positions"]}, {"AAA", "BBB", "CCC", "DDD"})

        again = pt.open_new_spikes(book, [_spike("AAA")], prices, NOW + timedelta(minutes=15))
        self.assertEqual(again, [])
        self.assertEqual(len(book["open_positions"]), 4)

    def test_run_cycle_closes_then_opens(self):
        book = pt.new_portfolio(NOW)
        pt.open_from_spike(book, _spike("AAA"), 100.0, NOW)
        later = NOW + timedelta(minutes=15)
        spikes = [_spike("BBB", price=50.0, stop=47.0, target=56.0, bar_time="2026-12-27T16:00:00Z")]
        book, summary = pt.run_cycle(book, spikes, {"AAA": 94.0, "BBB": 50.0}, now=later)
        self.assertEqual(len(summary["closed"]), 1)
        self.assertEqual(summary["closed"][0]["reason"], "stop")
        self.assertEqual(len(summary["opened"]), 1)
        self.assertEqual(summary["opened"][0]["symbol"], "BBB")
        self.assertEqual(book["metrics"]["total_trades"], 1)
        self.assertIn("equity", book["metrics"])
        self.assertTrue(book["equity_history"])

    def test_hourly_equity_snapshot_is_deduplicated(self):
        book = pt.new_portfolio(NOW)
        pt.snapshot_equity(book, NOW + timedelta(minutes=10), "hourly")
        self.assertEqual(len(book["equity_history"]), 1)
        self.assertEqual(book["equity_history"][0]["event"], "init")

        later_hour = NOW + timedelta(hours=1)
        pt.snapshot_equity(book, later_hour, "hourly")
        pt.snapshot_equity(book, later_hour + timedelta(minutes=20), "hourly")
        hourly = [p for p in book["equity_history"] if p["event"] == "hourly"]
        self.assertEqual(len(hourly), 1)
        pt.snapshot_equity(book, later_hour + timedelta(hours=1), "hourly")
        hourly = [p for p in book["equity_history"] if p["event"] == "hourly"]
        self.assertEqual(len(hourly), 2)

        pt.snapshot_equity(book, later_hour + timedelta(hours=1, minutes=5), "close", force=True)
        self.assertEqual(book["equity_history"][-1]["event"], "close")

    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper_portfolio.json"
            book = pt.new_portfolio(NOW)
            pt.open_from_spike(book, _spike(), 100.0, NOW)
            pt.refresh_portfolio_totals(book, {"AAA": 100.0}, NOW)
            pt.save_portfolio(book, path)
            loaded = pt.load_portfolio(path)
            self.assertEqual(loaded["starting_equity_usd"], 10000.0)
            self.assertEqual(len(loaded["open_positions"]), 1)
            self.assertTrue(loaded["paper_trading_only"])
            self.assertEqual(loaded["mode"], "paper")


class PriceMapTests(unittest.TestCase):
    def test_prefers_hyperliquid_mid_over_mark(self):
        prices = pt.prices_from_scan(
            ctxs={"BTC": {"midPx": 101.5, "markPx": 101.0}},
            stock_rows=[{"symbol": "AAPL", "price": 190.25}],
            crypto_rows=[{"symbol": "ETH", "price": 3000.0}],
        )
        self.assertEqual(prices["BTC"], 101.5)
        self.assertEqual(prices["AAPL"], 190.25)
        self.assertEqual(prices["ETH"], 3000.0)


if __name__ == "__main__":
    unittest.main()
