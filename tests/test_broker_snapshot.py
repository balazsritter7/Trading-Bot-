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
        self.assertAlmostEqual(float(snapshot["cash_usd"]) + positions_value, 99998.0, places=2)
        self.assertEqual(detect_equity_breaks(state["equity_history"]), [])
        self.assertFalse(any(row.get("equity") == 10000.0 for row in state["equity_history"]))

    def test_mismatched_snapshot_is_not_reconciled(self):
        result = reconcile_account(
            broker_equity=99998.0,
            cash=499.04,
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
                "equity": "99998.0",
                "last_equity": "99998.0",
                "cash": "499.04",
                "buying_power": "100497.04",
            },
            [
                {"symbol": "BIL", "qty": "682", "market_value": "62280.24", "unrealized_pl": "27.28", "side": "long"},
                {"symbol": "UUP", "qty": "1254", "market_value": "37218.72", "unrealized_pl": "-29.0", "side": "long"},
            ],
            now=now,
        )
        self.assertEqual(snapshot["source"], "alpaca_paper")
        self.assertEqual(snapshot["reconciled_at_utc"], "2026-12-27T23:31:00Z")
        self.assertAlmostEqual(snapshot["equity_usd"], 99998.0)

    def test_unreachable_broker_does_not_write_fallback_equity(self):
        state = {"equity_history": [{"date": "2026-12-23", "equity": 100106.7}]}
        append_live_equity(state, None)
        self.assertEqual(state["equity_history"], [{"date": "2026-12-23", "equity": 100106.7}])
        with self.assertRaises(RuntimeError):
            persist_live_broker_snapshot(state, {"status": "ACTIVE"}, [])
        self.assertNotIn("broker_snapshot", state)
        self.assertFalse(any(row.get("equity") == 10000.0 for row in state["equity_history"]))


if __name__ == "__main__":
    unittest.main()
