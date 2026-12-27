#!/usr/bin/env python3
"""Paper-only Strategy #3 checks: $10k book, pullback fill, no live orders."""
from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import paper_trader as pt

NOW = datetime(2026, 12, 27, 16, 0, tzinfo=timezone.utc)


def spike(symbol: str = "AAA") -> dict:
    return {
        "symbol": symbol,
        "asset_class": "crypto",
        "direction": "UP",
        "price": 100.0,
        "pullback_entry": 99.0,
        "stop_loss": 97.5,
        "target_2r": 102.0,
        "bar_status": "closed",
    }


class PaperBookTests(unittest.TestCase):
    def test_new_book_starts_at_ten_thousand(self):
        book = pt.new_portfolio(NOW)
        self.assertEqual(book["starting_equity_usd"], 10_000.0)
        self.assertEqual(book["equity_usd"], 10_000.0)
        self.assertTrue(book["paper_trading_only"])
        self.assertEqual(book["mode"], "paper")

    def test_pullback_waits_for_a_later_executable_bar(self):
        book = pt.new_portfolio(NOW)
        pt.queue_signal(book, spike(), NOW)
        pt.try_fill_pending(book, {"AAA": {"h": 100.2, "l": 99.8, "c": 100.0, "t": "2026-12-27T16:00:00Z"}}, NOW)
        self.assertEqual(book["open_positions"], [])
        later = NOW + timedelta(minutes=15)
        pt.try_fill_pending(book, {"AAA": {"h": 100.0, "l": 98.9, "c": 99.2, "t": "2026-12-27T16:15:00Z"}}, later)
        self.assertEqual(len(book["open_positions"]), 1)
        self.assertAlmostEqual(book["open_positions"][0]["entry"], 99.0 * (1 + pt.SLIPPAGE_RATE))

    def test_execute_cycle_writes_only_the_temp_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper_portfolio.json"
            book = pt.run_execute_cycle([spike()], {"AAA": {"h": 100.2, "l": 99.8, "c": 100.0}}, now=NOW, path=path)
            self.assertTrue(path.exists())
            self.assertEqual(book["pending_signals"][0]["symbol"], "AAA")
            self.assertEqual(book["open_positions"], [])


if __name__ == "__main__":
    unittest.main()
