"""Per-symbol post-stop cooldown for paper entries and trade setups."""
from __future__ import annotations

import copy
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import paper_trader as pt  # noqa: E402
import stop_cooldown as stop_cd  # noqa: E402
import trade_journal as tj  # noqa: E402
import trade_setups as ts  # noqa: E402

NOW = datetime(2026, 12, 29, 16, 30, tzinfo=timezone.utc)
STOP_AT = NOW + timedelta(minutes=15)


def _spike(symbol: str = "ZEC", direction: str = "UP") -> dict:
    long_side = direction in {"UP", "LONG"}
    return {
        "symbol": symbol,
        "asset_class": "crypto",
        "direction": direction,
        "price": 100.0,
        "entry": 100.0,
        "stop_loss": 97.0 if long_side else 103.0,
        "target_2r": 106.0 if long_side else 94.0,
        "bar_status": "closed",
        "grade": "PASS",
        "bar_time_utc": pt.iso(NOW),
        "atr": 2.0,
    }


def _bar(high: float, low: float, close: float) -> dict:
    return {"h": high, "l": low, "c": close}


def _open_then_stop(path: Path, symbol: str = "ZEC") -> dict:
    opened = pt.run_execute_cycle(
        [_spike(symbol)],
        {symbol: _bar(100.2, 99.8, 100.0)},
        now=NOW,
        path=path,
    )
    assert len(opened["open_positions"]) == 1
    stopped = pt.run_execute_cycle(
        [],
        {symbol: _bar(100.1, 96.5, 96.8)},
        now=STOP_AT,
        path=path,
    )
    assert stopped["open_positions"] == []
    assert stopped["closed_trades"][-1]["reason"] == "stop"
    assert stopped["closed_trades"][-1]["symbol"] == symbol
    return stopped


def test_same_symbol_reentry_within_four_hours_is_blocked_and_logged():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        stopped = _open_then_stop(path)
        historical = copy.deepcopy(stopped["closed_trades"])
        retry_at = STOP_AT + timedelta(minutes=15)
        book = pt.run_execute_cycle(
            [_spike("ZEC")],
            {"ZEC": _bar(100.2, 99.8, 100.0)},
            now=retry_at,
            path=path,
        )
        assert book["open_positions"] == []
        skipped = book["last_cycle"]["skipped"]
        assert len(skipped) == 1
        assert skipped[0]["symbol"] == "ZEC"
        assert skipped[0]["skip_reason"] == "cooldown_after_stop"
        assert skipped[0]["cooldown_remaining_minutes"] == 225
        assert "225m remaining" in str(skipped[0]["skip_detail"])
        assert book["closed_trades"] == historical
        assert book["stop_cooldowns"]
        assert book["stop_cooldowns"][0]["symbol"] == "ZEC"
        journal = tj.build_journal(
            previous={},
            state={"last_scan": {"spikes": [_spike("ZEC")]}},
            portfolio=book,
            setups={},
            now=retry_at,
            fetch_bars=False,
        )
        logged = [row for row in journal["entries"] if row.get("symbol") == "ZEC" and row.get("status") == "SKIPPED"]
        assert logged
        assert logged[0]["skip_reason"] == "cooldown_after_stop"
        assert logged[0]["cooldown_remaining_minutes"] == 225


def test_same_cycle_stop_blocks_immediate_reentry():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        pt.run_execute_cycle([_spike("ZEC")], {"ZEC": _bar(100.2, 99.8, 100.0)}, now=NOW, path=path)
        book = pt.run_execute_cycle(
            [_spike("ZEC")],
            {"ZEC": _bar(100.1, 96.5, 96.8)},
            now=STOP_AT,
            path=path,
        )
        assert book["closed_trades"][-1]["reason"] == "stop"
        assert book["open_positions"] == []
        assert book["last_cycle"]["skipped"][0]["skip_reason"] == "cooldown_after_stop"


def test_different_symbol_is_still_allowed_during_cooldown():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        _open_then_stop(path, "ZEC")
        book = pt.run_execute_cycle(
            [_spike("AAA")],
            {"AAA": _bar(100.2, 99.8, 100.0)},
            now=STOP_AT + timedelta(minutes=15),
            path=path,
        )
        assert len(book["open_positions"]) == 1
        assert book["open_positions"][0]["symbol"] == "AAA"
        assert book["last_cycle"]["taken"][0]["symbol"] == "AAA"


def test_same_symbol_reentry_after_four_hours_is_allowed():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        _open_then_stop(path, "ZEC")
        book = pt.run_execute_cycle(
            [_spike("ZEC")],
            {"ZEC": _bar(100.2, 99.8, 100.0)},
            now=STOP_AT + timedelta(hours=4),
            path=path,
        )
        assert len(book["open_positions"]) == 1
        assert book["open_positions"][0]["symbol"] == "ZEC"
        assert book["stop_cooldowns"] == []


def test_target_hit_does_not_start_post_stop_cooldown():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        pt.run_execute_cycle([_spike("ZEC")], {"ZEC": _bar(100.2, 99.8, 100.0)}, now=NOW, path=path)
        closed = pt.run_execute_cycle([], {"ZEC": _bar(106.5, 99.9, 106.2)}, now=STOP_AT, path=path)
        assert closed["closed_trades"][-1]["reason"] == "target"
        book = pt.run_execute_cycle(
            [_spike("ZEC")],
            {"ZEC": _bar(100.2, 99.8, 100.0)},
            now=STOP_AT + timedelta(minutes=15),
            path=path,
        )
        assert len(book["open_positions"]) == 1
        assert book["open_positions"][0]["symbol"] == "ZEC"
        assert book["stop_cooldowns"] == []


def test_opposite_side_is_blocked_by_default_any_side_cooldown():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        _open_then_stop(path, "ZEC")
        book = pt.run_execute_cycle(
            [_spike("ZEC", "DOWN")],
            {"ZEC": _bar(100.2, 99.8, 100.0)},
            now=STOP_AT + timedelta(minutes=15),
            path=path,
        )
        assert book["open_positions"] == []
        assert book["last_cycle"]["skipped"][0]["skip_reason"] == "cooldown_after_stop"


def test_same_side_mode_allows_the_opposite_side(monkeypatch):
    monkeypatch.setenv("SCANNER_STOP_COOLDOWN_ANY_SIDE", "0")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        _open_then_stop(path, "ZEC")
        book = pt.run_execute_cycle(
            [_spike("ZEC", "DOWN")],
            {"ZEC": _bar(100.2, 99.8, 100.0)},
            now=STOP_AT + timedelta(minutes=15),
            path=path,
        )
        assert len(book["open_positions"]) == 1
        assert book["open_positions"][0]["side"] == "SHORT"


def test_cooldown_hours_are_configurable(monkeypatch):
    monkeypatch.setenv("SCANNER_STOP_COOLDOWN_HOURS", "1")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper_portfolio.json"
        _open_then_stop(path, "ZEC")
        blocked = pt.run_execute_cycle(
            [_spike("ZEC")],
            {"ZEC": _bar(100.2, 99.8, 100.0)},
            now=STOP_AT + timedelta(minutes=30),
            path=path,
        )
        assert blocked["open_positions"] == []
        allowed = pt.run_execute_cycle(
            [_spike("ZEC")],
            {"ZEC": _bar(100.2, 99.8, 100.0)},
            now=STOP_AT + timedelta(hours=1),
            path=path,
        )
        assert len(allowed["open_positions"]) == 1


def _stopped_setup(symbol: str, closed_at: datetime, direction: str = "LONG") -> dict:
    return {
        "id": f"{symbol}-stopped",
        "symbol": symbol,
        "asset_class": "crypto",
        "direction": direction,
        "kind": "volume_only",
        "status": "STOPPED",
        "created_at_utc": ts.iso(closed_at - timedelta(hours=1)),
        "updated_at_utc": ts.iso(closed_at),
        "closed_at_utc": ts.iso(closed_at),
        "close_reason": "STOPPED",
        "entry": 100.0,
        "stop_loss": 97.0,
        "tp1": 106.0,
        "tp2": 109.0,
        "realized_r": -1.0,
    }


def test_trade_setups_skip_active_recreation_during_stop_cooldown():
    previous = {"setups": [_stopped_setup("ZEC", STOP_AT)]}
    retry_at = STOP_AT + timedelta(minutes=15)
    book = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("ZEC")]}, "alerts": {}},
        news={"items": []},
        previous=previous,
        now=retry_at,
        fetch_prices=False,
    )
    active = [row for row in book["setups"] if row["symbol"] == "ZEC" and row["status"] in ts.OPEN_STATUSES]
    assert active == []
    assert book["setups"][0]["status"] == "STOPPED"
    assert book["skipped"][0]["skip_reason"] == "cooldown_after_stop"
    assert book["skipped"][0]["cooldown_remaining_minutes"] == 225
    journal = tj.build_journal(
        previous={},
        state={"last_scan": {"spikes": []}},
        portfolio={"last_cycle": {"taken": [], "skipped": []}, "open_positions": [], "closed_trades": []},
        setups=book,
        now=retry_at,
        fetch_bars=False,
    )
    logged = [row for row in journal["entries"] if row.get("skip_reason") == "cooldown_after_stop"]
    assert logged
    assert logged[0]["symbol"] == "ZEC"


def test_trade_setups_allow_other_symbol_and_reentry_after_cooldown():
    previous = {"setups": [_stopped_setup("ZEC", STOP_AT)]}
    other = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("AAA")]}, "alerts": {}},
        news={"items": []},
        previous=previous,
        now=STOP_AT + timedelta(minutes=15),
        fetch_prices=False,
    )
    assert any(row["symbol"] == "AAA" and row["status"] == "ACTIVE" for row in other["setups"])
    later = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("ZEC")]}, "alerts": {}},
        news={"items": []},
        previous=previous,
        now=STOP_AT + timedelta(hours=4),
        fetch_prices=False,
    )
    assert any(row["symbol"] == "ZEC" and row["status"] == "ACTIVE" for row in later["setups"])
    assert later["skipped"] == []


def test_trade_setups_target_hit_does_not_block_new_active_setup():
    previous = {
        "setups": [
            {
                **_stopped_setup("ZEC", STOP_AT),
                "status": "TP1_HIT",
                "close_reason": "TP1_HIT",
                "realized_r": 2.0,
            }
        ]
    }
    book = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("ZEC")]}, "alerts": {}},
        news={"items": []},
        previous=previous,
        now=STOP_AT + timedelta(minutes=15),
        fetch_prices=False,
    )
    assert any(row["symbol"] == "ZEC" and row["status"] == "ACTIVE" for row in book["setups"])
    assert book["skipped"] == []


def test_trade_setups_honor_paper_stop_closed_trades():
    book = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("ZEC")]}, "alerts": {}},
        news={"items": []},
        previous={},
        now=STOP_AT + timedelta(minutes=15),
        fetch_prices=False,
        paper_closed_trades=[
            {
                "symbol": "ZEC",
                "side": "LONG",
                "reason": "stop",
                "closed_at_utc": pt.iso(STOP_AT),
            }
        ],
    )
    assert book["setups"] == []
    assert book["skipped"][0]["skip_reason"] == "cooldown_after_stop"


def test_default_cooldown_hours_constant():
    os.environ.pop("SCANNER_STOP_COOLDOWN_HOURS", None)
    assert stop_cd.stop_cooldown_hours() == 4.0
    assert stop_cd.SKIP_REASON == "cooldown_after_stop"
