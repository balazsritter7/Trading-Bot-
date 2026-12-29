"""Unit tests for the 0-token Daily + 4H regime and mid-range chop filter."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import regime_filter as rf  # noqa: E402

NOW_MS = 1_800_000_000_000
DAY = 86_400_000
H4 = 4 * 3_600_000


def _bars(n: int, start: float, step: float, interval_ms: int, now_ms: int = NOW_MS, wobble: float = 0.4):
    rows = []
    px = start
    first_t = now_ms - (n + 1) * interval_ms
    for i in range(n):
        close = px + step
        high = max(px, close) + wobble
        low = min(px, close) - wobble
        t = first_t + i * interval_ms
        rows.append({"t": t, "T": t + interval_ms - 1, "o": px, "h": high, "l": low, "c": close, "v": 1000.0})
        px = close
    return rows


def _range_bars(n: int, interval_ms: int, mid: float = 100.0, width: float = 10.0, close: float | None = None):
    rows = []
    first_t = NOW_MS - (n + 1) * interval_ms
    for i in range(n):
        wave = width * (0.5 if i % 2 == 0 else -0.5)
        c = mid + wave * 0.2
        t = first_t + i * interval_ms
        rows.append(
            {
                "t": t,
                "T": t + interval_ms - 1,
                "o": mid,
                "h": mid + width / 2.0,
                "l": mid - width / 2.0,
                "c": c,
                "v": 1000.0,
            }
        )
    if close is not None:
        rows[-1]["c"] = close
        rows[-1]["h"] = max(rows[-1]["h"], close)
        rows[-1]["l"] = min(rows[-1]["l"], close)
    return rows


def test_uptrend_classifies_up():
    bars = _bars(60, 100.0, 1.2, DAY)
    assert rf.classify_trend(rf.completed_bars(bars, NOW_MS)) == "UP"


def test_downtrend_classifies_down():
    bars = _bars(60, 200.0, -1.2, DAY)
    assert rf.classify_trend(rf.completed_bars(bars, NOW_MS)) == "DOWN"


def test_pass_when_daily_and_h4_align_with_long():
    daily = _bars(60, 100.0, 1.2, DAY)
    h4 = _bars(60, 100.0, 0.4, H4)
    graded = rf.grade_setup("UP", daily, h4, now_ms=NOW_MS)
    assert graded["grade"] == "PASS"
    assert graded["daily_trend"] == "UP"
    assert graded["h4_trend"] == "UP"
    assert graded["in_mid_range"] is False
    assert any("Daily: UP" in reason for reason in graded["grade_reasons"])


def test_fail_when_long_against_both_downtrends():
    daily = _bars(60, 200.0, -1.2, DAY)
    h4 = _bars(60, 200.0, -0.4, H4)
    graded = rf.grade_setup("LONG", daily, h4, now_ms=NOW_MS)
    assert graded["grade"] == "FAIL"
    assert graded["regime"] == "COUNTER_TREND"


def test_wait_when_daily_and_h4_conflict():
    daily = _bars(60, 100.0, 1.2, DAY)
    h4 = _bars(60, 200.0, -0.4, H4)
    graded = rf.grade_setup("UP", daily, h4, now_ms=NOW_MS)
    assert graded["grade"] == "WAIT"
    assert any("conflict" in reason.lower() or "ellentétes" in reason.lower() for reason in graded["grade_reasons"])


def test_wait_when_one_timeframe_missing():
    daily = _bars(60, 100.0, 1.2, DAY)
    graded = rf.grade_setup("UP", daily, [], now_ms=NOW_MS)
    assert graded["grade"] == "WAIT"
    assert graded["h4_trend"] == "UNKNOWN"


def test_fail_on_mid_range_chop():
    daily = _range_bars(60, DAY, close=100.0)
    h4 = _range_bars(60, H4, close=100.0)
    graded = rf.grade_setup("UP", daily, h4, now_ms=NOW_MS)
    assert graded["in_mid_range"] is True
    assert graded["grade"] == "FAIL"
    assert any("chop" in reason.lower() or "sávközép" in reason.lower() for reason in graded["grade_reasons"])


def test_forming_bar_is_ignored_lookahead_guard():
    daily = _bars(60, 100.0, 1.2, DAY)
    forming = {
        "t": NOW_MS - 1000,
        "T": NOW_MS + DAY,
        "o": 10.0,
        "h": 10.0,
        "l": 1.0,
        "c": 1.0,
        "v": 1.0,
    }
    completed = rf.completed_bars(daily + [forming], NOW_MS)
    assert completed[-1]["c"] != 1.0
    assert rf.classify_trend(completed) == "UP"


def test_annotate_spike_without_fetch_uses_provided_bars():
    spike = {"symbol": "BTC", "asset_class": "crypto", "direction": "UP"}
    graded = rf.annotate_spike(
        spike,
        now_ms=NOW_MS,
        daily_bars=_bars(60, 100.0, 1.2, DAY),
        h4_bars=_bars(60, 100.0, 0.4, H4),
        fetch=False,
    )
    assert graded["grade"] == "PASS"
    assert graded["symbol"] == "BTC"
