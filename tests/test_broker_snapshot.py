"""V-Master broker snapshot persistence and reconciliation."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accounting.vmaster import detect_equity_breaks, reconcile_account
from vmaster.vmaster_bot import append_live_equity, build_broker_snapshot, persist_live_broker_snapshot

STATE = ROOT / "vmaster" / "state.json"
JOURNAL = ROOT / "vmaster" / "paper_journal.csv"


class BrokerSnapshotTests(unittest.TestCase):
    def test_saved_snapshot_reconciles_exactly(self):
        state = json.loads(STATE.read_text())
        snapshot = state["broker_snapshot"]
        positions_value = sum(float(pos["market_value_usd"]) for pos in snapshot["positions"])
        result = reconcile_account(
            broker_equity=float(snapshot["equity_usd"]),
            cash=float(snapshot["cash_usd"]),
            positions_value=positions_value,
            pending_value=0.0,
            cashflows=0.0,
        )
        self.assertTrue(result["ok"])
        self.assertAlmostEqual(float(snapshot["equity_usd"]), 10000.91, places=2)
        self.assertAlmostEqual(float(snapshot["cash_usd"]), 66.38, places=2)
        self.assertLessEqual(abs(float(snapshot["cash_usd"]) + positions_value - float(snapshot["equity_usd"])), 1.0)
        self.assertEqual(detect_equity_breaks(state["equity_history"]), [])
        self.assertEqual(float(state.get("starting_equity_usd") or 0.0), 10000.0)
        self.assertEqual(float(state["equity_history"][0]["equity"]), 10000.0)
        self.assertFalse(any(float(row.get("equity") or 0.0) >= 50000.0 for row in state["equity_history"]))
        positions = {pos["symbol"]: float(pos["qty"]) for pos in snapshot["positions"]}
        self.assertEqual(positions.get("BIL"), 68.0)
        self.assertEqual(positions.get("UUP"), 125.0)
        journal = list(__import__("csv").DictReader(JOURNAL.open()))
        self.assertTrue(journal)
        self.assertTrue(all(float(row["notional"]) < 10000.0 for row in journal))
        self.assertEqual({row["symbol"] for row in journal}, {"BIL", "UUP"})

    def test_mismatched_snapshot_is_not_reconciled(self):
        result = reconcile_account(
            broker_equity=10000.91,
            cash=66.38,
            positions_value=1000.0,
            pending_value=0.0,
            cashflows=0.0,
        )
        self.assertFalse(result["ok"])
        self.assertIsNone(result["equity_usd"])

    def test_live_snapshot_uses_account_reading(self):
        now = datetime(2026, 12, 27, 23, 31, tzinfo=timezone.utc)
        snapshot = build_broker_snapshot(
            {
                "status": "ACTIVE",
                "equity": "10000.91",
                "last_equity": "10000.0",
                "cash": "66.38",
                "buying_power": "10067.29",
            },
            [
                {"symbol": "BIL", "qty": "68", "market_value": "6210.95", "unrealized_pl": "-0.17", "side": "long"},
                {"symbol": "UUP", "qty": "125", "market_value": "3723.75", "unrealized_pl": "1.25", "side": "long"},
            ],
            now=now,
        )
        self.assertEqual(snapshot["source"], "alpaca_paper")
        self.assertEqual(snapshot["reconciled_at_utc"], "2026-12-27T23:31:00Z")
        self.assertAlmostEqual(snapshot["equity_usd"], 10000.91)

    def test_unreachable_broker_does_not_write_fallback_equity(self):
        state = {"equity_history": [{"date": "2026-12-27", "equity": 10000.0}]}
        append_live_equity(state, None)
        self.assertEqual(state["equity_history"], [{"date": "2026-12-27", "equity": 10000.0}])
        with self.assertRaises(RuntimeError):
            persist_live_broker_snapshot(state, {"status": "ACTIVE"}, [])
        self.assertNotIn("broker_snapshot", state)
        self.assertEqual(state["equity_history"], [{"date": "2026-12-27", "equity": 10000.0}])


if __name__ == "__main__":
    unittest.main()
