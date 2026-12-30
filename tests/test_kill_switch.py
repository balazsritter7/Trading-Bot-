"""Hard KILL switch blocks new paper entries and keeps SL/TP management."""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import paper_trader as pt  # noqa: E402
import trade_journal as tj  # noqa: E402

NOW = datetime(2026, 12, 30, 16, 0, tzinfo=timezone.utc)


def _spike(symbol: str = "AAA") -> dict:
    return {
        "symbol": symbol,
        "asset_class": "crypto",
        "direction": "UP",
        "price": 100.0,
        "entry": 100.0,
        "stop_loss": 97.0,
        "target_2r": 106.0,
        "bar_status": "closed",
        "grade": "PASS",
        "bar_time_utc": "2026-12-30T15:00:00Z",
    }


def test_env_kill_blocks_new_entries_and_journals_skip_reason():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        os.environ["TRADING_BOT_KILL"] = "1"
        try:
            book = pt.run_execute_cycle(
                [_spike()],
                {"AAA": {"h": 100.2, "l": 99.8, "c": 100.0}},
                now=NOW,
                path=path,
            )
        finally:
            os.environ.pop("TRADING_BOT_KILL", None)
        assert book["kill_switch_active"] is True
        assert book["open_positions"] == []
        assert book["last_cycle"]["skipped"][0]["skip_reason"] == "KILL_SWITCH"
        journal = tj.build_journal(
            previous=tj.empty_journal(NOW),
            state={"last_scan": {"spikes": [_spike()]}},
            portfolio=book,
            now=NOW,
            fetch_bars=False,
        )
        skipped = [row for row in journal["entries"] if row["status"] == "SKIPPED"]
        assert skipped
        assert skipped[0]["skip_reason"] == "KILL_SWITCH"


def test_scanner_kill_file_blocks_entries(tmp_path):
    path = tmp_path / "paper_portfolio.json"
    (tmp_path / "KILL").write_text("stop\n", encoding="utf-8")
    book = pt.run_execute_cycle(
        [_spike()],
        {"AAA": {"h": 100.2, "l": 99.8, "c": 100.0}},
        now=NOW,
        path=path,
    )
    assert book["kill_switch_active"] is True
    assert book["open_positions"] == []


def test_repo_root_kill_file_blocks_entries(tmp_path):
    scanner = tmp_path / "scanner"
    scanner.mkdir()
    path = scanner / "paper_portfolio.json"
    (tmp_path / "KILL").write_text("stop\n", encoding="utf-8")
    book = pt.run_execute_cycle(
        [_spike("BBB")],
        {"BBB": {"h": 100.2, "l": 99.8, "c": 100.0}},
        now=NOW,
        path=path,
    )
    assert book["open_positions"] == []
    assert any(row["skip_reason"] == "KILL_SWITCH" for row in book["last_cycle"]["skipped"])


def test_kill_keeps_existing_stop_management_running():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.new_portfolio(NOW)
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
        os.environ["TRADING_BOT_KILL"] = "1"
        try:
            book = pt.run_execute_cycle(
                [_spike("NEW")],
                {
                    "LOSS": {"h": 99.0, "l": 96.5, "c": 96.8},
                    "NEW": {"h": 100.2, "l": 99.8, "c": 100.0},
                },
                now=NOW + timedelta(minutes=15),
                path=path,
            )
        finally:
            os.environ.pop("TRADING_BOT_KILL", None)
        assert book["open_positions"] == []
        assert book["closed_trades"][0]["reason"] == "stop"
        assert book["closed_trades"][0]["symbol"] == "LOSS"
        assert all(pos["symbol"] != "NEW" for pos in book["open_positions"])
        assert book["kill_switch_active"] is True


def test_kill_inactive_still_allows_pass_entry():
    os.environ.pop("TRADING_BOT_KILL", None)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        book = pt.run_execute_cycle(
            [_spike()],
            {"AAA": {"h": 100.2, "l": 99.8, "c": 100.0}},
            now=NOW,
            path=path,
        )
        assert book["kill_switch_active"] is False
        assert len(book["open_positions"]) == 1
