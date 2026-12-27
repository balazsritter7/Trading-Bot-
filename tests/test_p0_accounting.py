"""P0/P1 regression tests on frozen 2026-12-27 audit fixtures."""
from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accounting.funding import FEE_PROFILE, accrue_from_history, funding_payment
from accounting.hl_ledger import equity_identity, load_fills_csv, reconstruct_ledger
from accounting.macro_math import RISK_OFF_THRESHOLD, decision_risk_off, risk_off_from_raw
from accounting.vmaster import (
    apply_defensive_bil_target,
    client_order_id,
    detect_equity_breaks,
    reconstruct_filled_positions,
    reconcile_account,
    risk_reducing_only,
)
from macro.macro_regime import _ewma_z, _softmax_quadrants
from vmaster.vmaster_bot import apply_macro_overlay

FIXTURES = ROOT / "tests" / "fixtures"


class OverlayBilTests(unittest.TestCase):
    def setUp(self):
        self.info = {
            "baa_mode": "DEFENSIVE",
            "def_scores": {"BIL": 0.1, "IEF": 0.0, "UUP": 0.2, "GLD": 0.0},
            "off_scores": {"QLD": 0.1, "SSO": 0.1, "UGL": 0.1, "QQQ": 0.1},
        }

    def _overlay(self, weights, risk_off):
        info = dict(self.info)
        macro = {"ok": True, "risk_off_probability": risk_off, "dominant": "risk_off_disinflation"}
        out, _, overlay = apply_macro_overlay(dict(weights), info, macro)
        return out, overlay

    def test_bil_uup_defensive_gross_is_one(self):
        weights, overlay = self._overlay({"BIL": 0.625, "UUP": 0.375}, 60.0)
        self.assertTrue(overlay["forced_defensive"])
        self.assertAlmostEqual(sum(weights.values()), 1.0, places=9)
        self.assertAlmostEqual(weights["BIL"], 0.625, places=9)
        self.assertAlmostEqual(weights["UUP"], 0.375, places=9)

    def test_full_bil_stays_one(self):
        weights, _ = self._overlay({"BIL": 1.0}, 60.0)
        self.assertAlmostEqual(weights["BIL"], 1.0, places=9)
        self.assertAlmostEqual(sum(weights.values()), 1.0, places=9)

    def test_threshold_59_9_does_not_force(self):
        weights, overlay = self._overlay({"BIL": 0.625, "UUP": 0.375}, 59.9)
        self.assertFalse(overlay["forced_defensive"])
        self.assertAlmostEqual(weights["BIL"], 0.625, places=9)

    def test_threshold_60_1_forces(self):
        weights, overlay = self._overlay({"BIL": 0.625, "UUP": 0.375}, 60.1)
        self.assertTrue(overlay["forced_defensive"])
        self.assertLessEqual(sum(weights.values()), 1.0 + 1e-12)

    def test_offensive_etf_rotated_and_crypto_halved(self):
        weights, overlay = self._overlay(
            {"QLD": 0.40, "BTC/USD": 0.30, "BIL": 0.30},
            60.0,
        )
        self.assertTrue(overlay["forced_defensive"])
        self.assertNotIn("QLD", weights)
        self.assertAlmostEqual(weights["BTC/USD"], 0.15, places=9)
        self.assertLessEqual(sum(weights.values()), 1.0 + 1e-12)
        self.assertAlmostEqual(weights.get("BIL", 0.0) + sum(v for s, v in weights.items() if s != "BIL"), sum(weights.values()))

    def test_helper_sets_bil_once(self):
        out = apply_defensive_bil_target({"BIL": 0.625, "UUP": 0.375})
        self.assertAlmostEqual(out["BIL"], 0.625)
        self.assertAlmostEqual(sum(out.values()), 1.0)

    def test_over_cap_only_allows_risk_reduction(self):
        self.assertFalse(risk_reducing_only(1.20, 1.25))
        self.assertTrue(risk_reducing_only(1.20, 1.05))
        self.assertTrue(risk_reducing_only(0.90, 1.00))


class HyperliquidLedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_fills_csv(FIXTURES / "hl_trades_2026-12-27T053120Z.csv")
        cls.portfolio = json.loads((FIXTURES / "hl_portfolio_2026-12-27T053120Z.json").read_text())
        cls.ledger = reconstruct_ledger(
            cls.rows,
            aggregate_funding_usd=cls.portfolio["cumulative_funding_usd"],
        )

    def test_frozen_sample_counts(self):
        self.assertEqual(self.ledger.execution_count, 27)
        self.assertEqual(self.ledger.nonzero_realization_count, 17)
        self.assertEqual(len(self.ledger.closed_trades), 4)
        self.assertEqual(len(self.ledger.open_positions), 6)
        self.assertEqual(self.ledger.partial_reduction_count, 13)

    def test_closed_gross_matches_audit(self):
        by_coin = {}
        for trade in self.ledger.closed_trades:
            by_coin.setdefault(trade.coin, []).append(trade)
        self.assertAlmostEqual(by_coin["SUI"][0].gross_pnl_usd, -3.4460, places=3)
        self.assertAlmostEqual(by_coin["SOL"][0].gross_pnl_usd, -4.4006, places=3)
        # Fill-price reconstruction is canonical. The journal's 4-decimal
        # realized_pnl_usd sum for XRP is the audit display figure -64.6758.
        self.assertAlmostEqual(by_coin["XRP"][0].gross_pnl_usd, -64.674072, places=5)
        journal_xrp = sum(float(row["realized_pnl_usd"]) for row in self.rows if row["coin"] == "XRP")
        self.assertAlmostEqual(journal_xrp, -64.6758, places=4)
        self.assertAlmostEqual(by_coin["BTC"][0].gross_pnl_usd, -78.9865, places=3)
        self.assertEqual(self.ledger.winning_closed, 0)
        self.assertEqual(self.ledger.sample_note, "kis minta")
        self.assertIsNone(self.ledger.profit_factor)
        self.assertFalse(self.ledger.funding_complete)
        self.assertIsNone(self.ledger.net_closed_pnl_usd)

    def test_reopened_sui_is_separate_open_position(self):
        self.assertLess(self.ledger.open_positions["SUI"], 0)
        sui_closed = [t for t in self.ledger.closed_trades if t.coin == "SUI"]
        self.assertEqual(len(sui_closed), 1)

    def test_zero_pnl_close_counts(self):
        rows = [
            {"timestamp_utc": "2026-01-01T00:00:00Z", "coin": "AAA", "side": "BUY", "qty": 1, "fill_px": 10, "fee_usd": 0.1, "realized_pnl_usd": 0, "reason": "OPEN"},
            {"timestamp_utc": "2026-01-02T00:00:00Z", "coin": "AAA", "side": "SELL", "qty": 1, "fill_px": 10, "fee_usd": 0.1, "realized_pnl_usd": 0, "reason": "CLOSE"},
        ]
        ledger = reconstruct_ledger(rows)
        self.assertEqual(len(ledger.closed_trades), 1)
        self.assertEqual(ledger.flat_closed, 1)

    def test_duplicate_and_same_timestamp(self):
        row = {"timestamp_utc": "2026-01-01T00:00:00Z", "coin": "AAA", "side": "BUY", "qty": 1, "fill_px": 10, "fee_usd": 0, "realized_pnl_usd": 0, "reason": "OPEN"}
        ledger = reconstruct_ledger([row, dict(row)])
        self.assertEqual(ledger.execution_count, 1)
        self.assertEqual(len(ledger.duplicate_event_ids), 1)

    def test_direction_flip_splits_trade(self):
        rows = [
            {"timestamp_utc": "2026-01-01T00:00:00Z", "coin": "AAA", "side": "BUY", "qty": 2, "fill_px": 10, "fee_usd": 0.2, "realized_pnl_usd": 0, "reason": "OPEN"},
            {"timestamp_utc": "2026-01-02T00:00:00Z", "coin": "AAA", "side": "SELL", "qty": 3, "fill_px": 11, "fee_usd": 0.3, "realized_pnl_usd": 2, "reason": "FLIP"},
        ]
        ledger = reconstruct_ledger(rows)
        self.assertEqual(len(ledger.closed_trades), 1)
        self.assertAlmostEqual(ledger.open_positions["AAA"], -1.0)
        self.assertAlmostEqual(ledger.closed_trades[0].gross_pnl_usd, 2.0)

    def test_equity_identity_on_frozen_portfolio(self):
        p = self.portfolio
        equity = equity_identity(
            p["starting_capital_usd"],
            p["realized_pnl_usd"],
            p["cumulative_fees_usd"],
            p["cumulative_funding_usd"],
            p["unrealized_pnl_usd"],
        )
        self.assertAlmostEqual(equity, p["equity_usd"], places=2)
        self.assertAlmostEqual(equity, 10493.87, places=2)

    def test_concentration_and_stress(self):
        positions = self.portfolio["positions"]
        unreal = {k: v["unrealized_pnl_usd"] for k, v in positions.items()}
        total_u = sum(unreal.values())
        share = (unreal["VVV"] + unreal["TAO"]) / total_u
        self.assertGreater(share, 0.83)
        long_ntl = sum(v["notional_usd"] for v in positions.values() if v["qty"] > 0)
        short_ntl = sum(abs(v["notional_usd"]) for v in positions.values() if v["qty"] < 0)
        stress = -0.05 * long_ntl - 0.05 * short_ntl
        self.assertAlmostEqual(stress, -627.33, places=1)
        equity = self.portfolio["equity_usd"]
        self.assertAlmostEqual(stress / equity * 100.0, -5.98, places=1)


class VmasterContinuityTests(unittest.TestCase):
    def test_submitted_estimate_does_not_change_inventory(self):
        journal = list(__import__("csv").DictReader((FIXTURES / "vmaster_journal_2026-12-27.csv").open()))
        filled = reconstruct_filled_positions(journal)
        self.assertEqual(filled, {})

    def test_partial_then_cancel_keeps_filled_qty_only(self):
        orders = [
            {"symbol": "BIL", "side": "buy", "qty": 10, "status": "partially_filled", "filled_qty": 4},
            {"symbol": "BIL", "side": "buy", "qty": 6, "status": "canceled", "filled_qty": 0},
        ]
        self.assertAlmostEqual(reconstruct_filled_positions(orders)["BIL"], 4.0)

    def test_unexplained_break_is_flagged(self):
        history = json.loads((FIXTURES / "vmaster_state_2026-12-27.json").read_text())["equity_history"]
        breaks = detect_equity_breaks(history)
        self.assertTrue(any(item["reason"] == "unexplained_breakpoint" for item in breaks))

    def test_confirmed_large_loss_is_not_filtered(self):
        history = [
            {"date": "2026-12-22", "equity": 100000.0},
            {"date": "2026-12-23", "equity": 40000.0, "broker_confirmed_loss": True},
        ]
        self.assertEqual(detect_equity_breaks(history), [])

    def test_missing_history_needs_reconciliation(self):
        result = reconcile_account(
            broker_equity=None, cash=None, positions_value=None, pending_value=None, cashflows=None
        )
        self.assertIsNone(result["equity_usd"])
        self.assertEqual(result["status"], "Egyeztetés szükséges")

    def test_forty_percent_proximity_is_not_reconciliation(self):
        result = reconcile_account(
            broker_equity=10000.0,
            cash=100.0,
            positions_value=109426.22,
            pending_value=0.0,
            cashflows=0.0,
        )
        self.assertFalse(result["ok"])

    def test_full_cash_reconciles(self):
        result = reconcile_account(
            broker_equity=10000.0, cash=10000.0, positions_value=0.0, pending_value=0.0, cashflows=0.0
        )
        self.assertTrue(result["ok"])

    def test_client_order_id_stable(self):
        a = client_order_id("vmaster", "2026-12-27", "BIL", "buy", 10)
        b = client_order_id("vmaster", "2026-12-27", "BIL", "buy", 10)
        self.assertEqual(a, b)

    def test_account_change_opens_new_period(self):
        history = [
            {"date": "2026-12-22", "equity": 100000.0},
            {"date": "2026-12-26", "equity": 10000.0},
        ]
        breaks = detect_equity_breaks(history, account_ids=["paper-a", "paper-b"])
        self.assertEqual(breaks[0]["reason"], "account_change")


class MacroPrecisionTests(unittest.TestCase):
    def test_sine_sample_full_precision_below_threshold(self):
        import pandas as pd

        xs = [100 + 4 * math.sin(i / 9 + 0.838) for i in range(252)]
        z = float(_ewma_z(pd.Series(xs)).iloc[-1])
        raw = _softmax_quadrants(z, 0.0, round_display=False)
        risk_off = risk_off_from_raw(raw)
        self.assertLess(risk_off, RISK_OFF_THRESHOLD)
        self.assertFalse(decision_risk_off(risk_off, True))
        display = _softmax_quadrants(z, 0.0, round_display=True)
        self.assertAlmostEqual(display["risk_off_inflation"] + display["risk_off_disinflation"], 59.8, places=1)

    def test_missing_macro_does_not_select_regime(self):
        self.assertFalse(decision_risk_off(80.0, False))


class FundingTests(unittest.TestCase):
    def test_oracle_formula_and_idempotent_replay(self):
        item = funding_payment(2.0, 100.0, 0.0001)
        self.assertAlmostEqual(item["payment_usd"], -0.02)
        self.assertFalse(item["estimated"])
        rows = [{"time": 1, "fundingRate": 0.0001, "oraclePx": 100.0}]
        total, ledger, processed = accrue_from_history(coin="BTC", qty=2.0, rows=rows, processed={})
        total2, ledger2, _ = accrue_from_history(coin="BTC", qty=2.0, rows=rows, processed=processed)
        self.assertEqual(len(ledger), 1)
        self.assertEqual(ledger2, [])
        self.assertAlmostEqual(total2, 0.0)
        self.assertEqual(FEE_PROFILE["taker_fee_bps"], 3.5)

    def test_missing_oracle_is_estimate(self):
        item = funding_payment(-1.0, None, 0.0001, mark_px=50.0)
        self.assertTrue(item["estimated"])
        self.assertEqual(item["label"], "becslés")


if __name__ == "__main__":
    unittest.main()
