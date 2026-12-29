"""Daily -2% loss stop and PASS-only paper entry checks."""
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


def _spike(symbol: str = "AAA", grade: str | None = "PASS") -> dict:
    row = {
        "symbol": symbol,
        "asset_class": "crypto",
        "direction": "UP",
        "price": 100.0,
        "entry": 100.0,
        "stop_loss": 97.0,
        "target_2r": 106.0,
        "bar_status": "closed",
        "bar_time_utc": "2026-12-29T15:00:00Z",
    }
    if grade is not None:
        row["grade"] = grade
        row["daily_trend"] = "UP"
        row["h4_trend"] = "UP"
        row["in_mid_range"] = False
    return row


def test_ungraded_legacy_signal_still_enters():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.run_execute_cycle([_spike(grade=None)], {"AAA": {"h": 100.2, "l": 99.8, "c": 100.0}}, now=NOW, path=path)
        assert len(book["open_positions"]) == 1
        assert book["open_positions"][0]["symbol"] == "AAA"


def test_wait_and_fail_are_not_opened():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.run_execute_cycle(
            [_spike("WAIT1", "WAIT"), _spike("FAIL1", "FAIL")],
            {
                "WAIT1": {"h": 100.2, "l": 99.8, "c": 100.0},
                "FAIL1": {"h": 100.2, "l": 99.8, "c": 100.0},
            },
            now=NOW,
            path=path,
        )
        assert book["open_positions"] == []
        reasons = {row["skip_reason"] for row in book["last_cycle"]["skipped"]}
        assert reasons == {"WAIT", "FAIL"}


def test_pass_setup_is_opened():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.run_execute_cycle([_spike()], {"AAA": {"h": 100.2, "l": 99.8, "c": 100.0}}, now=NOW, path=path)
        assert len(book["open_positions"]) == 1
        assert book["last_cycle"]["taken"][0]["symbol"] == "AAA"


def test_daily_stop_triggers_at_minus_two_percent_and_blocks_new_entries():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.new_portfolio(NOW)
        book["open_positions"] = [
            {
                "symbol": "LOSS",
                "side": "LONG",
                "qty": 50.0,
                "entry": 100.0,
                "stop": 10.0,
                "target": 200.0,
                "opened_at_utc": pt.iso(NOW - timedelta(hours=2)),
            }
        ]
        pt.save_portfolio(book, path)
        later = NOW + timedelta(minutes=15)
        book = pt.run_execute_cycle(
            [_spike("NEW")],
            {
                "LOSS": {"h": 96.0, "l": 95.0, "c": 95.0},
                "NEW": {"h": 100.2, "l": 99.8, "c": 100.0},
            },
            now=later,
            path=path,
        )
        risk = book["daily_risk"]
        assert risk["daily_stop_pct"] == -2.0
        assert risk["daily_pnl_pct"] <= -2.0
        assert risk["daily_stop_triggered"] is True
        assert all(pos["symbol"] != "NEW" for pos in book["open_positions"])
        assert any(row["skip_reason"] == "DAILY_STOP" for row in book["last_cycle"]["skipped"])
        assert risk["blocked_today_count"] >= 1
        # Existing loser is still managed; stop is far away so it stays open.
        assert any(pos["symbol"] == "LOSS" for pos in book["open_positions"])


def test_daily_stop_resets_on_next_utc_day():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.new_portfolio(NOW)
        book["daily_risk"] = {
            "day_utc": "2026-12-29",
            "day_start_equity": 10_000.0,
            "daily_pnl_usd": -250.0,
            "daily_pnl_pct": -2.5,
            "daily_stop_pct": -2.0,
            "daily_stop_triggered": True,
            "blocked_today_count": 3,
        }
        pt.save_portfolio(book, path)
        next_day = datetime(2026, 12, 30, 0, 5, tzinfo=timezone.utc)
        book = pt.run_execute_cycle(
            [_spike("NEW")],
            {"NEW": {"h": 100.2, "l": 99.8, "c": 100.0}},
            now=next_day,
            path=path,
        )
        assert book["daily_risk"]["day_utc"] == "2026-12-30"
        assert book["daily_risk"]["daily_stop_triggered"] is False
        assert len(book["open_positions"]) == 1
        assert book["open_positions"][0]["symbol"] == "NEW"


def test_open_positions_still_stop_out_after_daily_circuit_breaker():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.new_portfolio(NOW)
        book["daily_risk"] = {
            "day_utc": "2026-12-29",
            "day_start_equity": 10_000.0,
            "daily_pnl_usd": -250.0,
            "daily_pnl_pct": -2.5,
            "daily_stop_pct": -2.0,
            "daily_stop_triggered": True,
            "blocked_today_count": 1,
        }
        book["open_positions"] = [
            {
                "symbol": "LOSS",
                "side": "LONG",
                "qty": 1.0,
                "entry": 100.0,
                "stop": 97.0,
                "target": 106.0,
                "opened_at_utc": pt.iso(NOW - timedelta(hours=1)),
            }
        ]
        pt.save_portfolio(book, path)
        book = pt.run_execute_cycle(
            [],
            {"LOSS": {"h": 99.0, "l": 96.5, "c": 96.8}},
            now=NOW + timedelta(minutes=15),
            path=path,
        )
        assert book["open_positions"] == []
        assert book["closed_trades"][0]["reason"] == "stop"
        assert book["daily_risk"]["daily_stop_triggered"] is True
