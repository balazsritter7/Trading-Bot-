#!/usr/bin/env python3
"""Unit tests for the Flash-Crash Circuit Breaker (Vészfék)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCANNER_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCANNER_DIR))

import volume_scanner as vs  # noqa: E402


def _bar(open_px: float, high: float, low: float, close: float, t: int = 1_700_000_000_000) -> dict:
    return {"t": t, "T": t + vs.HOUR_MS - 1, "o": open_px, "h": high, "l": low, "c": close, "v": 1000.0}


class AdverseMoveTests(unittest.TestCase):
    def test_long_drop_is_adverse(self):
        bar = _bar(100.0, 101.0, 88.0, 89.0)
        self.assertAlmostEqual(vs.adverse_1h_pct("LONG", 89.0, bar), 12.0)

    def test_long_rally_is_not_adverse(self):
        bar = _bar(100.0, 108.0, 99.5, 107.0)
        self.assertAlmostEqual(vs.adverse_1h_pct("LONG", 107.0, bar), 0.5)

    def test_short_squeeze_is_adverse(self):
        bar = _bar(100.0, 112.0, 99.0, 111.0)
        self.assertAlmostEqual(vs.adverse_1h_pct("SHORT", 111.0, bar), 12.0)

    def test_short_dump_is_not_adverse(self):
        bar = _bar(100.0, 100.4, 92.0, 93.0)
        self.assertAlmostEqual(vs.adverse_1h_pct("SHORT", 93.0, bar), 0.4)


class TriggerTests(unittest.TestCase):
    def test_long_flash_crash_triggers_on_10pct_drop(self):
        reasons = vs.flash_crash_reasons(10.0, -4.0, 1.1)
        self.assertEqual(reasons, ["adverse_1h"])

    def test_short_squeeze_triggers_on_10pct_spike(self):
        reasons = vs.flash_crash_reasons(11.5, 3.0, 1.0)
        self.assertEqual(reasons, ["adverse_1h"])

    def test_drawdown_needs_heavy_volume(self):
        self.assertEqual(vs.flash_crash_reasons(4.0, -16.0, 1.5), [])
        self.assertEqual(vs.flash_crash_reasons(4.0, -16.0, 2.0), ["drawdown_volume"])

    def test_small_move_does_not_trigger(self):
        self.assertEqual(vs.flash_crash_reasons(3.2, -2.0, 3.0), [])


class PositionLoadTests(unittest.TestCase):
    def test_missing_file_is_empty(self):
        missing = Path(tempfile.gettempdir()) / "definitely-missing-hl-state.json"
        positions, src = vs.load_hl_paper_positions((missing,))
        self.assertEqual(positions, [])
        self.assertEqual(src, "missing")

    def test_empty_positions_dict(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text(json.dumps({"positions": {}}), encoding="utf-8")
            positions, src = vs.load_hl_paper_positions((path,))
            self.assertEqual(positions, [])
            self.assertIn("state.json", src)

    def test_portfolio_qty_and_avg_entry_are_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "portfolio.json"
            path.write_text(json.dumps({
                "positions": {
                    "HYPE": {"qty": 10.0, "avg_entry_px": 50.0, "notional_usd": 500.0},
                    "DOGE": {"qty": -1000.0, "avg_entry_px": 0.05, "notional_usd": -50.0},
                    "FLAT": {"qty": 0.0, "avg_entry_px": 1.0},
                }
            }), encoding="utf-8")
            positions, _ = vs.load_hl_paper_positions((path,))
            by_sym = {p["symbol"]: p for p in positions}
            self.assertEqual(set(by_sym), {"HYPE", "DOGE"})
            self.assertEqual(by_sym["HYPE"]["side"], "LONG")
            self.assertEqual(by_sym["DOGE"]["side"], "SHORT")
            self.assertEqual(by_sym["HYPE"]["entry_price"], 50.0)


class EvaluateAndCooldownTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        self.now_ms = int(self.now.timestamp() * 1000)
        self.t = self.now_ms - 10 * 60 * 1000

    def _eval(self, positions, ctxs, bars):
        health, hits, errors = vs.evaluate_position_health(
            positions, ctxs, bars, [], self.now_ms, self.now, hl=None, fetch_missing=False,
        )
        self.assertEqual(errors, [])
        return health, hits

    def test_long_drop_and_short_squeeze_both_trigger(self):
        positions = [
            {"symbol": "AAA", "side": "LONG", "qty": 2.0, "entry_price": 100.0, "notional": 200.0, "saved_mark_px": 100.0},
            {"symbol": "BBB", "side": "SHORT", "qty": -3.0, "entry_price": 50.0, "notional": -150.0, "saved_mark_px": 50.0},
        ]
        ctxs = {"AAA": {"markPx": 89.0}, "BBB": {"markPx": 56.0}}
        bars = {
            "AAA": [_bar(100.0, 100.5, 88.5, 89.0, self.t)],
            "BBB": [_bar(50.0, 56.5, 49.8, 56.0, self.t)],
        }
        health, hits = self._eval(positions, ctxs, bars)
        self.assertEqual(health["status"], "CRITICAL")
        self.assertEqual({h["symbol"] for h in hits}, {"AAA", "BBB"})
        long_hit = next(h for h in hits if h["symbol"] == "AAA")
        short_hit = next(h for h in hits if h["symbol"] == "BBB")
        self.assertGreaterEqual(long_hit["adverse_1h_pct"], 10.0)
        self.assertGreaterEqual(short_hit["adverse_1h_pct"], 10.0)
        self.assertIn("adverse_1h", long_hit["reasons"])
        self.assertIn("adverse_1h", short_hit["reasons"])

    def test_healthy_book_stays_ok(self):
        positions = [
            {"symbol": "HYPE", "side": "LONG", "qty": 1.0, "entry_price": 60.0, "notional": 69.0, "saved_mark_px": 69.0},
        ]
        ctxs = {"HYPE": {"markPx": 69.0}}
        bars = {"HYPE": [_bar(68.5, 69.4, 68.2, 69.0, self.t)]}
        health, hits = self._eval(positions, ctxs, bars)
        self.assertEqual(health["status"], "OK")
        self.assertEqual(hits, [])
        self.assertEqual(health["guard"], "flash_crash_circuit_breaker")
        self.assertEqual(health["label"], "Riasztás – nincs automatikus zárás")

    def test_cooldown_dedup_blocks_repeat_within_4h(self):
        state = {"flash_crash_alerts": {}}
        ok, why = vs.passes_flash_cooldown("HYPE", state, self.now)
        self.assertTrue(ok)
        self.assertEqual(why, "first alert")

        state["flash_crash_alerts"]["HYPE"] = {"alerted_at_utc": vs.iso(self.now)}
        later = self.now + timedelta(hours=1)
        ok, why = vs.passes_flash_cooldown("HYPE", state, later)
        self.assertFalse(ok)
        self.assertIn("cooldown", why)

        after = self.now + timedelta(hours=4, minutes=1)
        ok, why = vs.passes_flash_cooldown("HYPE", state, after)
        self.assertTrue(ok)
        self.assertIn("elapsed", why)

    def test_payload_is_critical_flash_crash_alert(self):
        alert = {
            "symbol": "AAA",
            "side": "LONG",
            "entry_price": 100.0,
            "mark_px": 88.0,
            "qty": 1.0,
            "notional": 88.0,
            "adverse_1h_pct": 12.0,
            "unrealized_pnl_pct": -12.0,
            "vol_ratio": 2.4,
            "reasons": ["adverse_1h"],
            "bar_time_utc": "2026-12-27T12:00:00Z",
        }
        payload = vs.build_flash_payload([alert], [], {"regime": "RISK-ON"}, self.now)
        self.assertEqual(payload["event"], "flash_crash_alert")
        self.assertEqual(payload["severity"], "CRITICAL")
        self.assertEqual(payload["flash_alerts"][0]["symbol"], "AAA")
        self.assertEqual(payload["spikes"], [])


if __name__ == "__main__":
    unittest.main()
