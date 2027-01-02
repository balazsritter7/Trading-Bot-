"""Crowded-bet same-symbol, cross-book HL guard, direction cap, journal logging."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import crowded_bet as crowded  # noqa: E402
import paper_trader as pt  # noqa: E402
import trade_journal as tj  # noqa: E402
import trade_setups as ts  # noqa: E402

NOW = datetime(2026, 12, 29, 16, 0, tzinfo=timezone.utc)


def _spike(symbol: str, direction: str = "UP", asset_class: str = "crypto") -> dict:
    return {
        "symbol": symbol,
        "asset_class": asset_class,
        "direction": direction,
        "price": 100.0,
        "entry": 100.0,
        "stop_loss": 97.0 if direction in {"UP", "LONG"} else 103.0,
        "target_2r": 106.0 if direction in {"UP", "LONG"} else 94.0,
        "bar_status": "closed",
        "bar_time_utc": "2026-12-29T15:00:00Z",
        "atr": 2.0,
    }


def _open(symbol: str, side: str, asset_class: str = "crypto") -> dict:
    return {
        "symbol": symbol,
        "side": side,
        "qty": 1.0,
        "entry": 100.0,
        "stop": 97.0,
        "target": 106.0,
        "opened_at_utc": pt.iso(NOW),
        "asset_class": asset_class,
    }


def test_missing_hl_portfolio_is_skipped(tmp_path):
    missing = tmp_path / "nope.json"
    assert crowded.hl_open_bets(missing) == []
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    assert crowded.hl_open_bets(empty) == []
    blank_positions = tmp_path / "blank.json"
    blank_positions.write_text(json.dumps({"positions": {}}), encoding="utf-8")
    assert crowded.hl_open_bets(blank_positions) == []


def test_same_symbol_same_direction_on_scanner_book_is_skipped(tmp_path):
    path = tmp_path / "paper_portfolio.json"
    book = pt.new_portfolio(NOW)
    book["open_positions"] = [_open("BTC", "LONG")]
    pt.save_portfolio(book, path)
    hl = tmp_path / "hl.json"
    hl.write_text(json.dumps({"positions": {}}), encoding="utf-8")
    out = pt.run_execute_cycle(
        [_spike("BTC", "UP")],
        {"BTC": {"h": 100.2, "l": 99.8, "c": 100.0}},
        now=NOW,
        path=path,
        hl_path=hl,
        allowed=["PASS", "WAIT", "FAIL"],
    )
    assert out["open_positions"][0]["symbol"] == "BTC"
    assert len(out["open_positions"]) == 1
    skipped = out["last_cycle"]["skipped"]
    assert skipped and skipped[0]["skip_reason"] == "crowded_bet_same_symbol"


def test_cross_book_hl_same_symbol_same_direction_is_skipped(tmp_path):
    path = tmp_path / "paper_portfolio.json"
    pt.save_portfolio(pt.new_portfolio(NOW), path)
    hl = tmp_path / "hl.json"
    hl.write_text(json.dumps({"positions": {"ETH": {"qty": 1.5, "avg_entry_px": 100.0, "mark_px": 100.0}}}), encoding="utf-8")
    out = pt.run_execute_cycle(
        [_spike("ETH", "UP")],
        {"ETH": {"h": 100.2, "l": 99.8, "c": 100.0}},
        now=NOW,
        path=path,
        hl_path=hl,
        allowed=["PASS", "WAIT", "FAIL"],
    )
    assert out["open_positions"] == []
    assert out["last_cycle"]["skipped"][0]["skip_reason"] == "crowded_bet_same_symbol"


def test_cross_book_opposite_direction_is_allowed(tmp_path):
    path = tmp_path / "paper_portfolio.json"
    pt.save_portfolio(pt.new_portfolio(NOW), path)
    hl = tmp_path / "hl.json"
    hl.write_text(json.dumps({"positions": {"SOL": {"qty": -2.0, "avg_entry_px": 100.0, "mark_px": 100.0}}}), encoding="utf-8")
    out = pt.run_execute_cycle(
        [_spike("SOL", "UP")],
        {"SOL": {"h": 100.2, "l": 99.8, "c": 100.0}},
        now=NOW,
        path=path,
        hl_path=hl,
        allowed=["PASS", "WAIT", "FAIL"],
    )
    assert len(out["open_positions"]) == 1
    assert out["open_positions"][0]["symbol"] == "SOL"


def test_same_direction_crypto_cap_skips_the_fourth_long(tmp_path, monkeypatch):
    monkeypatch.setenv("SCANNER_MAX_SAME_DIR_CRYPTO", "3")
    path = tmp_path / "paper_portfolio.json"
    book = pt.new_portfolio(NOW)
    book["open_positions"] = [_open("AAA", "LONG"), _open("BBB", "LONG"), _open("CCC", "LONG")]
    pt.save_portfolio(book, path)
    hl = tmp_path / "hl.json"
    hl.write_text("{}", encoding="utf-8")
    out = pt.run_execute_cycle(
        [_spike("DDD", "UP")],
        {"DDD": {"h": 100.2, "l": 99.8, "c": 100.0}},
        now=NOW,
        path=path,
        hl_path=hl,
        allowed=["PASS", "WAIT", "FAIL"],
    )
    assert len(out["open_positions"]) == 3
    assert out["last_cycle"]["skipped"][0]["skip_reason"] == "crowded_bet_direction_cap"


def test_short_crypto_is_not_blocked_by_long_cap(tmp_path, monkeypatch):
    monkeypatch.setenv("SCANNER_MAX_SAME_DIR_CRYPTO", "3")
    path = tmp_path / "paper_portfolio.json"
    book = pt.new_portfolio(NOW)
    book["open_positions"] = [_open("AAA", "LONG"), _open("BBB", "LONG"), _open("CCC", "LONG")]
    pt.save_portfolio(book, path)
    hl = tmp_path / "hl.json"
    hl.write_text("{}", encoding="utf-8")
    out = pt.run_execute_cycle(
        [_spike("DDD", "DOWN")],
        {"DDD": {"h": 100.2, "l": 99.8, "c": 100.0}},
        now=NOW,
        path=path,
        hl_path=hl,
        allowed=["PASS", "WAIT", "FAIL"],
    )
    assert any(pos["symbol"] == "DDD" and pos["side"] == "SHORT" for pos in out["open_positions"])


def test_crowded_skips_are_journaled(tmp_path):
    path = tmp_path / "paper_portfolio.json"
    pt.save_portfolio(pt.new_portfolio(NOW), path)
    hl = tmp_path / "hl.json"
    hl.write_text(json.dumps({"positions": {"BTC": {"qty": 0.2}}}), encoding="utf-8")
    book = pt.run_execute_cycle(
        [_spike("BTC", "UP")],
        {"BTC": {"h": 100.2, "l": 99.8, "c": 100.0}},
        now=NOW,
        path=path,
        hl_path=hl,
        allowed=["PASS", "WAIT", "FAIL"],
    )
    journal = tj.build_journal(
        previous=tj.empty_journal(NOW),
        state={"last_scan": {"spikes": [_spike("BTC", "UP")]}},
        portfolio=book,
        now=NOW,
        fetch_bars=False,
    )
    reasons = {row.get("skip_reason") for row in journal["entries"] if row.get("status") == "SKIPPED"}
    assert "crowded_bet_same_symbol" in reasons


def test_active_setup_skips_cross_book_and_direction_cap(tmp_path):
    paper = {
        "open_positions": [
            {"symbol": "AAA", "side": "LONG", "asset_class": "crypto"},
            {"symbol": "BBB", "side": "LONG", "asset_class": "crypto"},
            {"symbol": "CCC", "side": "LONG", "asset_class": "crypto"},
        ],
        "closed_trades": [],
    }
    hl = {"positions": {"ETH": {"qty": 1.0}}}
    book = ts.run_engine(
        state={
            "last_scan": {
                "spikes": [
                    _spike("ETH", "UP"),
                    _spike("DDD", "UP"),
                    _spike("SOL", "DOWN"),
                ]
            },
            "alerts": {},
        },
        news={"items": []},
        previous={},
        now=NOW,
        fetch_prices=False,
        paper_portfolio=paper,
        hl_portfolio=hl,
        paper_closed_trades=[],
    )
    skipped = {row["symbol"]: row["skip_reason"] for row in book.get("skipped") or []}
    assert skipped.get("ETH") == "crowded_bet_same_symbol"
    assert skipped.get("DDD") == "crowded_bet_direction_cap"
    active = {row["symbol"] for row in book["setups"] if row["status"] in ts.OPEN_STATUSES}
    assert "SOL" in active
    assert "ETH" not in active
    assert "DDD" not in active
