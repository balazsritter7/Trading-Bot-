"""Scanner delivery, flash-crash lookback, and paper immediate-entry tests."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import delivery
import paper_trader as pt
import volume_scanner as vs


class DeliveryTests(unittest.TestCase):
    def test_invalid_url_does_not_need_secret(self):
        ok, reason = delivery.validate_webhook_url("not-a-url")
        self.assertFalse(ok)
        self.assertEqual(reason, "invalid_webhook_url")
        ok, reason = delivery.validate_webhook_url("")
        self.assertEqual(reason, "missing_webhook_url")

    def test_failed_send_keeps_error_on_empty_run(self):
        state = {}
        payload = {"event": "volume_spike", "spikes": [{"symbol": "NEAR"}]}
        delivery.enqueue(state, payload, datetime(2026, 12, 27, 14, 17, tzinfo=timezone.utc))

        def fail(_payload):
            return False, "MissingSchema"

        delivery.deliver_queue(state, fail, datetime(2026, 12, 27, 14, 17, tzinfo=timezone.utc), sleeper=lambda _s: None)
        self.assertEqual(state["last_delivery_error"]["error"], "MissingSchema")
        delivery.deliver_queue(state, fail, datetime(2026, 12, 27, 19, 0, tzinfo=timezone.utc), sleeper=lambda _s: None)
        self.assertEqual(state["last_delivery_error"]["error"], "MissingSchema")
        self.assertEqual(state["last_delivery_result"]["failed"], 0)
        self.assertEqual(state["last_delivery_result"]["parked"], 1)
        self.assertTrue(vs.current_delivery_ok(state, []))
        self.assertEqual(vs.scan_exit_code(crypto_ok=True, delivered=True), 0)

    def test_current_send_failure_still_fails_the_run(self):
        state = {}
        payload = {"event": "volume_spike", "spikes": [{"symbol": "VVV"}]}
        delivery.enqueue(state, payload, datetime(2026, 12, 28, 8, 45, tzinfo=timezone.utc))

        def fail(_payload):
            return False, "HTTP 401"

        delivery.deliver_queue(state, fail, datetime(2026, 12, 28, 8, 45, tzinfo=timezone.utc), sleeper=lambda _s: None)
        self.assertEqual(state["last_delivery_result"]["failed"], 1)
        self.assertFalse(vs.current_delivery_ok(state, [delivery.event_id(payload)]))
        self.assertEqual(vs.scan_exit_code(crypto_ok=True, delivered=False), 3)

    def test_later_success_is_not_blocked_by_parked_failure(self):
        state = {}
        first = {"event": "volume_spike", "timestamp_utc": "2026-12-28T08:45:39Z", "spikes": [{"symbol": "VVV"}]}
        second = {"event": "volume_spike", "timestamp_utc": "2026-12-28T08:48:54Z", "spikes": [{"symbol": "VVV"}]}
        delivery.enqueue(state, first, datetime(2026, 12, 28, 8, 45, tzinfo=timezone.utc))

        def fail(_payload):
            return False, "HTTP 401"

        delivery.deliver_queue(state, fail, datetime(2026, 12, 28, 8, 45, tzinfo=timezone.utc), sleeper=lambda _s: None)
        delivery.enqueue(state, second, datetime(2026, 12, 28, 8, 48, tzinfo=timezone.utc))

        def poster(payload):
            if payload.get("timestamp_utc") == "2026-12-28T08:45:39Z":
                return False, "HTTP 401"
            return True, "HTTP 200"

        delivery.deliver_queue(state, poster, datetime(2026, 12, 28, 8, 48, tzinfo=timezone.utc), sleeper=lambda _s: None)
        self.assertEqual(state["last_delivery_result"]["sent"], 1)
        self.assertEqual(state["last_delivery_result"]["failed"], 0)
        self.assertEqual(state["last_delivery_result"]["parked"], 1)
        self.assertTrue(vs.current_delivery_ok(state, [delivery.event_id(second)]))
        self.assertEqual(vs.scan_exit_code(crypto_ok=True, delivered=True), 0)

    def test_parked_retry_can_recover_without_failing_empty_scan(self):
        state = {}
        payload = {"event": "volume_spike", "n": 1}
        delivery.enqueue(state, payload, datetime(2026, 12, 28, 8, 45, tzinfo=timezone.utc))

        def fail(_payload):
            return False, "HTTP 401"

        delivery.deliver_queue(state, fail, datetime(2026, 12, 28, 8, 45, tzinfo=timezone.utc), sleeper=lambda _s: None)

        def ok(_payload):
            return True, "HTTP 200"

        delivery.deliver_queue(state, ok, datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc), sleeper=lambda _s: None)
        self.assertEqual(state["delivery_queue"][0]["status"], "sent")
        self.assertEqual(state["last_delivery_result"]["sent"], 1)
        self.assertIsNone(state["last_delivery_error"])
        self.assertTrue(vs.current_delivery_ok(state, []))


class ScanExitCodeTests(unittest.TestCase):
    def test_closed_stock_market_is_success_when_crypto_scan_works(self):
        self.assertEqual(vs.scan_exit_code(crypto_ok=True, delivered=True), 0)
        self.assertEqual(vs.scan_exit_code(crypto_ok=True, delivered=True, dry_run=True), 0)

    def test_missing_crypto_data_exits_two(self):
        self.assertEqual(vs.scan_exit_code(crypto_ok=False, delivered=True), 2)
        self.assertEqual(vs.scan_exit_code(crypto_ok=False, dry_run=True), 2)

    def test_stale_stock_skip_is_not_an_error(self):
        import pandas as pd

        stale_index = pd.DatetimeIndex([pd.Timestamp("2026-12-24T16:30:00Z")])
        frame = pd.DataFrame(
            {"Open": [100.0], "High": [101.0], "Low": [99.0], "Close": [100.5], "Volume": [1_000_000]},
            index=stale_index,
        )

        class FakeYF:
            @staticmethod
            def download(*_args, **_kwargs):
                return frame

        original_symbols = vs.STOCK_SYMBOLS
        original_batch = vs.STOCK_BATCH_SIZE
        original_pause = vs.STOCK_BATCH_PAUSE_S
        try:
            vs.STOCK_SYMBOLS = ["SPY"]
            vs.STOCK_BATCH_SIZE = 1
            vs.STOCK_BATCH_PAUSE_S = 0
            import sys
            sys.modules["yfinance"] = FakeYF
            rows, status, errors = vs.scan_stocks(2.2, 2.0, lambda _msg: None)
        finally:
            vs.STOCK_SYMBOLS = original_symbols
            vs.STOCK_BATCH_SIZE = original_batch
            vs.STOCK_BATCH_PAUSE_S = original_pause
            sys.modules.pop("yfinance", None)

        self.assertEqual(rows, [])
        self.assertIn("market closed / stale", status)
        self.assertEqual(errors, [])
        self.assertEqual(vs.scan_exit_code(crypto_ok=True, delivered=True), 0)

    def test_success_timeout_and_dedup(self):
        state = {}
        payload = {"event": "volume_spike", "n": 1}
        delivery.enqueue(state, payload)
        calls = {"n": 0}

        def flaky(_payload):
            calls["n"] += 1
            if calls["n"] == 1:
                return False, "Timeout"
            return True, "HTTP 200"

        delivery.deliver_queue(state, flaky, sleeper=lambda _s: None)
        self.assertEqual(state["delivery_queue"][0]["status"], "sent")
        seen = set()
        eid = state["delivery_queue"][0]["event_id"]
        self.assertTrue(delivery.receiver_accept(seen, eid))
        self.assertFalse(delivery.receiver_accept(seen, eid))


class FlashCrashLookbackTests(unittest.TestCase):
    def test_hour_roll_does_not_hide_prior_drop(self):
        now = datetime(2026, 12, 27, 19, 1, tzinfo=timezone.utc)
        now_ms = int(now.timestamp() * 1000)
        prev_start = int(datetime(2026, 12, 27, 18, 0, tzinfo=timezone.utc).timestamp() * 1000)
        new_start = int(datetime(2026, 12, 27, 19, 0, tzinfo=timezone.utc).timestamp() * 1000)
        bars = [
            {"t": prev_start, "T": prev_start + vs.HOUR_MS - 1, "o": 100.0, "h": 100.0, "l": 88.0, "c": 99.0, "v": 10.0},
            {"t": new_start, "T": new_start + vs.HOUR_MS - 1, "o": 99.0, "h": 99.0, "l": 99.0, "c": 99.0, "v": 1.0},
        ]
        latest = vs.latest_1h_bar(bars, now_ms)
        self.assertEqual(latest["o"], 99.0)
        self.assertAlmostEqual(vs.adverse_1h_pct("LONG", 99.0, latest), 0.0)
        positions = [{"symbol": "AAA", "side": "LONG", "qty": 1.0, "entry_price": 100.0, "notional": 99.0, "saved_mark_px": 99.0, "opened_at_ms": prev_start}]
        health, hits, errors = vs.evaluate_position_health(
            positions,
            {"AAA": {"markPx": 99.0}},
            {"AAA": bars},
            [],
            now_ms,
            now,
            hl=None,
            fetch_missing=False,
            last_check_ms=prev_start,
        )
        self.assertEqual(errors, [])
        self.assertEqual(health["status"], "CRITICAL")
        self.assertGreaterEqual(health["positions"][0]["adverse_1h_pct"], 10.0)
        self.assertEqual(health["label"], "Riasztás – nincs automatikus zárás")

    def test_missing_portfolio_is_unknown(self):
        health, _, _ = vs.evaluate_position_health(
            [], {}, {}, [], 0, datetime.now(timezone.utc), hl=None, fetch_missing=False, portfolio_status="missing"
        )
        self.assertEqual(health["status"], "UNKNOWN")

    def test_verified_empty_book(self):
        health, _, _ = vs.evaluate_position_health(
            [], {}, {}, [], 0, datetime.now(timezone.utc), hl=None, fetch_missing=False, portfolio_status="empty"
        )
        self.assertEqual(health["status"], "NO_POSITION")
        self.assertEqual(health["label"], "Riasztás – nincs automatikus zárás")


class PaperTraderTests(unittest.TestCase):
    def test_corrupt_portfolio_halts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper_portfolio.json"
            path.write_text("{not-json", encoding="utf-8")
            with self.assertRaises(pt.CorruptPortfolioError):
                pt.load_portfolio(path)
            self.assertEqual(path.read_text(encoding="utf-8"), "{not-json")

    def test_immediate_entry_fills_at_signal_close_with_slippage(self):
        now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        portfolio = pt.new_portfolio(now)
        spike = {
            "symbol": "AAA",
            "asset_class": "crypto",
            "direction": "UP",
            "price": 100.0,
            "entry": 100.0,
            "stop_loss": 97.0,
            "target_2r": 106.0,
            "bar_status": "closed",
        }
        self.assertTrue(pt.enter_signal_now(portfolio, spike, now))
        self.assertEqual(portfolio["pending_signals"], [])
        self.assertEqual(len(portfolio["open_positions"]), 1)
        pos = portfolio["open_positions"][0]
        self.assertAlmostEqual(pos["planned_entry"], 100.0)
        self.assertAlmostEqual(pos["entry"], 100.0 * (1 + pt.SLIPPAGE_RATE))
        self.assertAlmostEqual(pos["planned_r"], 2.0)
        self.assertIsNotNone(pos["actual_r"])

    def test_legacy_pending_pullback_still_fills_and_expires(self):
        now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        portfolio = pt.new_portfolio(now)
        pt.queue_signal(
            portfolio,
            {
                "symbol": "AAA",
                "asset_class": "crypto",
                "direction": "UP",
                "price": 100.0,
                "pullback_entry": 99.0,
                "stop_loss": 96.0,
                "target_2r": 105.0,
                "bar_status": "closed",
            },
            now,
        )
        later = datetime(2026, 12, 27, 12, 15, tzinfo=timezone.utc)
        pt.try_fill_pending(portfolio, {"AAA": {"h": 100.2, "l": 99.8, "c": 100.0, "t": "2026-12-27T12:15:00Z"}}, later)
        self.assertEqual(portfolio["open_positions"], [])
        pt.try_fill_pending(portfolio, {"AAA": {"h": 100.0, "l": 98.9, "c": 99.2, "t": "2026-12-27T12:30:00Z"}}, later)
        self.assertEqual(len(portfolio["open_positions"]), 1)
        pos = portfolio["open_positions"][0]
        self.assertLess(pos["entry"], 100.0)
        self.assertAlmostEqual(pos["planned_r"], 2.0)

        short_book = pt.new_portfolio(now)
        pt.queue_signal(
            short_book,
            {
                "symbol": "BBB",
                "asset_class": "crypto",
                "direction": "DOWN",
                "price": 100.0,
                "pullback_entry": 101.0,
                "stop_loss": 104.0,
                "target_2r": 95.0,
            },
            now,
        )
        pt.try_fill_pending(short_book, {"BBB": {"h": 100.4, "l": 99.5, "c": 100.1}}, now)
        self.assertEqual(short_book["open_positions"], [])
        expired = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
        pt.try_fill_pending(short_book, {"BBB": {"h": 102.0, "l": 100.0, "c": 101.0}}, expired)
        self.assertEqual(short_book["pending_signals"], [])

    def test_scanner_levels_use_immediate_close_entry(self):
        row = vs.add_levels({"price": 100.0, "atr": 2.0, "bar_return_pct": 1.8})
        self.assertEqual(row["direction"], "UP")
        self.assertEqual(row["entry"], 100.0)
        self.assertEqual(row["pullback_entry"], 100.0)
        self.assertEqual(row["stop_loss"], 97.0)
        self.assertEqual(row["target_2r"], 106.0)
        short = vs.add_levels({"price": 100.0, "atr": 2.0, "bar_return_pct": -1.8})
        self.assertEqual(short["direction"], "DOWN")
        self.assertEqual(short["entry"], 100.0)
        self.assertEqual(short["stop_loss"], 103.0)
        self.assertEqual(short["target_2r"], 94.0)

    def test_same_bar_stop_and_target_is_uncertain(self):
        now = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        portfolio = pt.new_portfolio(now)
        portfolio["open_positions"] = [{
            "symbol": "AAA",
            "side": "LONG",
            "qty": 1.0,
            "entry": 99.0,
            "stop": 96.0,
            "target": 105.0,
            "opened_at_utc": pt.iso(now),
        }]
        later = datetime(2026, 12, 27, 13, 0, tzinfo=timezone.utc)
        pt.evaluate_open_positions(portfolio, {"AAA": {"h": 106.0, "l": 95.0, "c": 100.0}}, later)
        self.assertTrue(portfolio["closed_trades"][0]["uncertain"])
        self.assertEqual(portfolio["closed_trades"][0]["reason"], "stop_and_target_same_bar")

    def test_example_2r_cost_model(self):
        fill = pt.apply_slippage(100.0, "LONG", True)
        self.assertAlmostEqual(fill, 100.05, places=4)


if __name__ == "__main__":
    unittest.main()
