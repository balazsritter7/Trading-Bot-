"""Night Watch: drawdown warning, gaps, missing stops, KILL, feed health."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import night_watch as nw  # noqa: E402

NOW = datetime(2026, 12, 30, 18, 0, tzinfo=timezone.utc)


def _ok_probe():
    return {"hyperliquid": True, "yahoo": True}


def test_ok_when_book_is_quiet_and_feeds_are_up():
    paper = {
        "daily_risk": {"daily_pnl_pct": -0.2, "daily_stop_triggered": False},
        "open_positions": [{"symbol": "HYPE", "side": "SHORT", "mark_px": 10.0, "stop": 10.4}],
    }
    report = nw.build_watch(
        now=NOW,
        paper=paper,
        scanner_state={"last_scan_utc": "2026-12-30T17:50:00Z"},
        kill_active=False,
        feed_probe=_ok_probe,
    )
    assert report["status"] == "OK"
    assert report["alerts"] == []
    assert report["opens_positions"] is False
    assert report["read_only"] is True


def test_daily_drawdown_warning_at_minus_1_5_before_hard_stop():
    paper = {"daily_risk": {"daily_pnl_pct": -1.6, "daily_stop_triggered": False}, "open_positions": []}
    report = nw.build_watch(
        now=NOW,
        paper=paper,
        scanner_state={"last_scan_utc": "2026-12-30T17:50:00Z"},
        kill_active=False,
        feed_probe=_ok_probe,
    )
    assert report["status"] == "WARNING"
    assert any(row["code"] == "DAILY_DD_WARN" for row in report["alerts"])


def test_hard_daily_stop_is_critical():
    paper = {"daily_risk": {"daily_pnl_pct": -2.1, "daily_stop_triggered": True}, "open_positions": []}
    report = nw.build_watch(
        now=NOW,
        paper=paper,
        scanner_state={"last_scan_utc": "2026-12-30T17:50:00Z"},
        kill_active=False,
        feed_probe=_ok_probe,
    )
    assert report["status"] == "CRITICAL"
    assert any(row["code"] == "DAILY_STOP" for row in report["alerts"])


def test_missing_scanner_stop_and_adverse_gap_are_critical():
    paper = {
        "daily_risk": {"daily_pnl_pct": 0.1},
        "open_positions": [
            {"symbol": "AAA", "side": "LONG", "mark_px": 96.0, "stop": 90.0},
            {"symbol": "BBB", "side": "LONG", "mark_px": 10.0},
        ],
    }
    previous = {"last_marks": {"scanner:AAA": {"mark_px": 100.0}}}
    report = nw.build_watch(
        now=NOW,
        paper=paper,
        scanner_state={"last_scan_utc": "2026-12-30T17:50:00Z"},
        previous=previous,
        kill_active=False,
        feed_probe=_ok_probe,
    )
    codes = {row["code"] for row in report["alerts"]}
    assert "ADVERSE_GAP" in codes
    assert "MISSING_STOP" in codes
    assert report["status"] == "CRITICAL"


def test_kill_switch_is_critical_and_feeds_degraded_warn():
    report = nw.build_watch(
        now=NOW,
        paper={"daily_risk": {"daily_pnl_pct": 0.0}, "open_positions": []},
        scanner_state={"last_scan_utc": nw.iso(NOW - timedelta(minutes=5))},
        kill_active=True,
        feed_probe=lambda: {"hyperliquid": False, "yahoo": True},
    )
    assert report["kill_switch_active"] is True
    assert report["status"] == "CRITICAL"
    codes = {row["code"] for row in report["alerts"]}
    assert "KILL_SWITCH" in codes
    assert "FEED_DEGRADED" in codes


def test_both_feeds_down_is_critical():
    report = nw.build_watch(
        now=NOW,
        paper={"daily_risk": {"daily_pnl_pct": 0.0}, "open_positions": []},
        scanner_state={"last_scan_utc": nw.iso(NOW)},
        kill_active=False,
        feed_probe=lambda: {"hyperliquid": False, "yahoo": False},
    )
    assert report["status"] == "CRITICAL"
    assert any(row["code"] == "FEEDS_DOWN" for row in report["alerts"])


def test_webhook_errors_never_raise():
    result = nw.ping_critical_webhook({"event": "x"}, url="http://127.0.0.1:1/nowhere")
    assert result["attempted"] is True
    assert result["ok"] is False


def test_kill_file_and_env(tmp_path):
    scanner = tmp_path / "scanner"
    scanner.mkdir()
    assert nw.kill_switch_active(repo_root=tmp_path, scanner_dir=scanner, env={}) is False
    (tmp_path / "KILL").write_text("1\n", encoding="utf-8")
    assert nw.kill_switch_active(repo_root=tmp_path, scanner_dir=scanner, env={}) is True
    (tmp_path / "KILL").unlink()
    (scanner / "KILL").write_text("1\n", encoding="utf-8")
    assert nw.kill_switch_active(repo_root=tmp_path, scanner_dir=scanner, env={}) is True
    assert nw.kill_switch_active(repo_root=tmp_path, scanner_dir=scanner, env={"TRADING_BOT_KILL": "1"}) is True
