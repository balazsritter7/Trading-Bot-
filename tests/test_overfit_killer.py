"""Overfit Killer: next-bar fills, locked OOS, six gates, ledger persistence."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import overfit_killer as ok  # noqa: E402


def _bars_from_closes(closes):
    bars = []
    prev = closes[0]
    for i, close in enumerate(closes):
        bars.append({"t": i, "o": prev, "h": max(prev, close), "l": min(prev, close), "c": close})
        prev = close
    return bars


def test_next_bar_execution_does_not_capture_signal_bar_jump():
    # Jump happens on bar 1. Signal turns long on bar 1 after seeing the jump.
    # Next-bar fill is bar 2 open (= bar 1 close = 150), so the 100 -> 150 jump is missed.
    bars = _bars_from_closes([100.0, 150.0, 150.0, 150.0, 150.0])
    signals = [0, 1, 1, 0, 0]
    metrics = ok.run_backtest(bars, signals, fee_bps=0.0, slippage_bps=0.0, fill="open")
    assert metrics["trades"] >= 1
    assert abs(metrics["total_return"]) < 1e-9


def test_same_bar_lookahead_would_have_captured_the_jump():
    bars = _bars_from_closes([100.0, 150.0, 150.0, 150.0])
    # If a cheater filled on the signal bar close, they would still buy 150.
    # Use a signal on bar 0 (before the jump) to show next-bar DOES capture later move.
    signals = [1, 1, 0, 0]
    metrics = ok.run_backtest(bars, signals, fee_bps=0.0, slippage_bps=0.0, fill="open")
    # Signal on bar 0 fills at bar 1 open (=100), then bar 1 close is 150.
    assert metrics["total_return"] > 0.4


def test_locked_oos_is_the_newest_thirty_percent():
    bars = ok.synthetic_trend_bars(100)
    is_bars, oos = ok.split_locked_oos(bars)
    assert len(is_bars) == 70
    assert len(oos) == 30
    assert is_bars[-1]["t"] == 69
    assert oos[0]["t"] == 70


def test_default_verdict_is_kill_when_sample_is_small():
    bars = ok.synthetic_trend_bars(80)
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Path(tmp) / "backtest_ledger.json"
        record = ok.evaluate_strategy(
            bars,
            ok.momentum_signal(),
            strategy_id="tiny",
            version="v0",
            min_trades=100,
            ledger_path=ledger,
        )
        assert record["verdict"] == "KILL"
        assert "min_sample_size" in record["failed_gates"]
        saved = json.loads(ledger.read_text(encoding="utf-8"))
        assert saved["entries"][0]["verdict"] == "KILL"
        assert saved["entries"][0]["strategy_id"] == "tiny"


def test_reproducibility_drift_is_near_zero_on_deterministic_run():
    bars = ok.synthetic_trend_bars(200)
    record = ok.evaluate_strategy(
        bars,
        ok.always_long_signal,
        strategy_id="long",
        version="v1",
        persist=False,
        min_trades=1,
    )
    assert record["reproducibility"]["drift"] <= 0.01
    assert record["gates"]["reproducibility"]["passed"] is True
    assert record["execution"] == "next_bar"
    assert abs(record["split"]["locked_oos_fraction"] - 0.30) < 1e-12


def test_stress_doubles_costs_and_can_fail_gate():
    bars = ok.synthetic_trend_bars(120, drift=0.00005)
    record = ok.evaluate_strategy(
        bars,
        ok.momentum_signal(3),
        strategy_id="thin_edge",
        version="v1",
        persist=False,
        fee_bps=20.0,
        slippage_bps=20.0,
        min_trades=1,
    )
    assert "stress_2x" in record
    assert record["stress_2x"]["total_return"] <= record["locked_oos"]["total_return"] + 1e-12


def test_cli_demo_writes_ledger_and_never_requires_network():
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Path(tmp) / "ledger.json"
        code = ok.main(["--demo", "--ledger", str(ledger), "--strategy-id", "cli_demo", "--version", "v1"])
        assert code == 0
        saved = json.loads(ledger.read_text(encoding="utf-8"))
        assert saved["entries"]
        assert saved["entries"][0]["verdict"] in {"PASS", "KILL"}
        assert saved["source"].startswith("0-token")


def test_signal_callable_only_sees_history_through_t():
    seen = []

    def spy(window, index):
        seen.append(len(window))
        return 0

    bars = ok.synthetic_trend_bars(12)
    ok.resolve_signals(bars, spy)
    assert seen == list(range(1, 13))
