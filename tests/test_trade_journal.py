"""Trade journal, skipped-setup logging, and causal hypothetical outcomes."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import trade_journal as tj  # noqa: E402

NOW = datetime(2026, 12, 29, 16, 0, tzinfo=timezone.utc)
SIGNAL = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


def _bar(hours_after: int, high: float, low: float, close: float) -> dict:
    stamp = SIGNAL + timedelta(hours=hours_after)
    t = int(stamp.timestamp() * 1000)
    return {"t": t, "T": t + 3_600_000 - 1, "h": high, "l": low, "c": close}


def test_hypothetical_ignores_signal_bar_and_earlier_candles():
    setup = {
        "direction": "LONG",
        "entry": 100.0,
        "stop": 97.0,
        "tp1": 106.0,
        "tp2": 109.0,
        "bar_time_utc": tj.iso(SIGNAL),
    }
    bars = [
        {"t": int(SIGNAL.timestamp() * 1000), "h": 120.0, "l": 90.0, "c": 100.0},
        _bar(-1, 120.0, 90.0, 100.0),
        _bar(1, 101.0, 99.0, 100.5),
    ]
    tracked = tj.track_hypothetical(setup, bars, now=SIGNAL + timedelta(hours=2))
    assert tracked["outcome"] == "OPEN"
    assert tracked["bars_used"] == 1


def test_hypothetical_hits_tp1_then_does_not_need_tp2():
    setup = {
        "direction": "LONG",
        "entry": 100.0,
        "stop": 97.0,
        "tp1": 106.0,
        "tp2": 109.0,
        "bar_time_utc": tj.iso(SIGNAL),
    }
    bars = [_bar(1, 106.5, 99.5, 106.2)]
    tracked = tj.track_hypothetical(setup, bars, now=SIGNAL + timedelta(hours=2))
    assert tracked["outcome"] == "TP1"
    assert tracked["hypothetical_r"] == 2.0


def test_same_bar_stop_and_target_counts_as_stop():
    setup = {
        "direction": "SHORT",
        "entry": 100.0,
        "stop": 103.0,
        "tp1": 94.0,
        "tp2": 91.0,
        "bar_time_utc": tj.iso(SIGNAL),
    }
    bars = [_bar(1, 104.0, 90.0, 95.0)]
    tracked = tj.track_hypothetical(setup, bars, now=SIGNAL + timedelta(hours=2))
    assert tracked["outcome"] == "SL"
    assert tracked["hypothetical_r"] == -1.0


def test_journal_logs_taken_and_skipped_and_scores_filter():
    state = {
        "last_scan": {
            "held": ["CCC"],
            "spikes": [
                {
                    "symbol": "AAA",
                    "direction": "UP",
                    "grade": "PASS",
                    "daily_trend": "UP",
                    "h4_trend": "UP",
                    "in_mid_range": False,
                    "regime": "ALIGNED",
                    "price": 100.0,
                    "entry": 100.0,
                    "stop_loss": 97.0,
                    "target_2r": 106.0,
                    "tp2": 109.0,
                    "bar_time_utc": tj.iso(SIGNAL),
                    "asset_class": "crypto",
                },
                {
                    "symbol": "BBB",
                    "direction": "UP",
                    "grade": "FAIL",
                    "daily_trend": "DOWN",
                    "h4_trend": "DOWN",
                    "in_mid_range": False,
                    "regime": "COUNTER_TREND",
                    "price": 50.0,
                    "entry": 50.0,
                    "stop_loss": 48.5,
                    "target_2r": 53.0,
                    "tp2": 54.5,
                    "bar_time_utc": tj.iso(SIGNAL),
                    "asset_class": "crypto",
                },
                {
                    "symbol": "CCC",
                    "direction": "DOWN",
                    "grade": "PASS",
                    "price": 20.0,
                    "entry": 20.0,
                    "stop_loss": 20.6,
                    "target_2r": 18.8,
                    "bar_time_utc": tj.iso(SIGNAL),
                    "asset_class": "crypto",
                },
            ],
        }
    }
    portfolio = {
        "last_cycle": {
            "taken": [{"symbol": "AAA", "status": "TAKEN"}],
            "skipped": [
                {
                    "symbol": "BBB",
                    "skip_reason": "FAIL",
                    "grade": "FAIL",
                    "direction": "LONG",
                    "entry": 50.0,
                    "stop": 48.5,
                    "tp1": 53.0,
                    "tp2": 54.5,
                    "bar_time_utc": tj.iso(SIGNAL),
                    "daily_trend": "DOWN",
                    "h4_trend": "DOWN",
                    "in_mid_range": False,
                    "regime": "COUNTER_TREND",
                }
            ],
        },
        "open_positions": [{"symbol": "AAA"}],
        "closed_trades": [],
        "daily_risk": {"daily_stop_triggered": False, "daily_pnl_pct": 0.1},
    }
    bars = {
        "AAA": [_bar(1, 106.2, 99.8, 106.0)],
        "BBB": [_bar(1, 50.2, 48.0, 48.4)],
        "CCC": [_bar(1, 20.1, 19.7, 19.9)],
    }
    journal = tj.build_journal(
        previous={},
        state=state,
        portfolio=portfolio,
        setups={},
        bars_by_symbol=bars,
        now=NOW,
        fetch_bars=False,
    )
    statuses = {(row["symbol"], row["status"], row.get("skip_reason")) for row in journal["entries"]}
    assert ("AAA", "TAKEN", None) in statuses
    assert ("BBB", "SKIPPED", "FAIL") in statuses
    assert ("CCC", "SKIPPED", "COOLDOWN") in statuses
    by_sym = {row["symbol"]: row for row in journal["entries"]}
    assert by_sym["AAA"]["outcome"] == "TP1"
    assert by_sym["BBB"]["outcome"] == "SL"
    assert journal["stats"]["filter_saved_r"] >= 1.0
    assert journal["learning"]["resolved_count"] >= 2
    assert "Eddig" in journal["learning"]["sample_note_hu"]
    assert journal["paper_trading_only"] is True


def test_small_sample_learning_cards_do_not_invent_edge():
    stats = tj.compute_stats([])
    cards = tj.learning_cards(stats)
    assert cards["resolved_count"] == 0
    assert "0" in cards["helps_hu"]
    assert "minta" in cards["helps_hu"].lower() or "Mint" in cards["helps_hu"]
