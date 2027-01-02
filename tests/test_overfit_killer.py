"""Overfit Killer: next-bar fills, locked OOS, nine gates, ledger persistence."""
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


def _pulse_trades(moves, start=100.0):
    """Build isolated long round-trips. Signal on bar t fills on t+1."""
    closes = [start]
    signals = [0]
    px = start
    for move in moves:
        px_entry = px
        px_exit = px * (1.0 + move)
        # Hold through the move, then flatten so the next-bar exit realizes it.
        closes.extend([px_entry, px_exit, px_exit])
        signals.extend([1, 1, 0])
        px = px_exit
        closes.append(px)
        signals.append(0)
    return _bars_from_closes(closes), signals


def test_drop_top_5_trades_kills_outlier_driven_strategy():
    # Five huge winners finance a long tail of small losers.
    moves = [0.40, 0.38, 0.36, 0.34, 0.32] + [-0.03] * 20
    bars, signals = _pulse_trades(moves)
    metrics = ok.run_backtest(bars, signals, fee_bps=0.0, slippage_bps=0.0)
    assert metrics["total_return"] > 0
    attacker = ok.run_attacker_tests(ok.normalize_bars(bars), signals, fee_bps=0.0, slippage_bps=0.0, base_metrics=metrics)
    assert attacker["drop_top_5_trades"]["dropped"] == 5
    assert attacker["drop_top_5_trades"]["total_return"] <= 0
    assert attacker["drop_top_5_trades"]["passed"] is False

    record = ok.evaluate_strategy(
        bars,
        signals,
        strategy_id="outliers",
        version="v1",
        persist=False,
        fee_bps=0.0,
        slippage_bps=0.0,
        min_trades=1,
    )
    assert record["verdict"] == "KILL"
    assert "drop_top_5_trades" in record["failed_gates"]
    assert record["attacker"]["drop_top_5_trades"]["passed"] is False
    assert "trade_returns" not in record["metrics"]


def test_drop_top_5_trades_passes_robust_strategy():
    moves = [0.02] * 30
    bars, signals = _pulse_trades(moves)
    metrics = ok.run_backtest(bars, signals, fee_bps=0.0, slippage_bps=0.0)
    attacker = ok.run_attacker_tests(ok.normalize_bars(bars), signals, fee_bps=0.0, slippage_bps=0.0, base_metrics=metrics)
    assert attacker["drop_top_5_trades"]["passed"] is True
    assert attacker["drop_top_5_trades"]["total_return"] > 0
    assert attacker["drop_top_5_trades"]["remaining_trades"] == metrics["trades"] - 5


def test_delayed_entry_1bar_kills_one_bar_spike_strategy():
    # Each spike is one bar long. Next-bar entry catches it; t+2 entry buys the top.
    closes = [100.0]
    signals = [0]
    px = 100.0
    for _ in range(12):
        closes.extend([px, px * 1.08, px, px])
        signals.extend([1, 0, 0, 0])
        px = px  # spike fully reverts
    bars = _bars_from_closes(closes)
    base = ok.run_backtest(bars, signals, fee_bps=0.0, slippage_bps=0.0)
    delayed = ok.run_backtest(bars, signals, fee_bps=0.0, slippage_bps=0.0, delay_bars=1)
    assert base["total_return"] > 0
    attacker = ok.run_attacker_tests(ok.normalize_bars(bars), signals, fee_bps=0.0, slippage_bps=0.0, base_metrics=base)
    assert delayed["total_return"] <= 0
    assert attacker["delayed_entry_1bar"]["passed"] is False
    assert attacker["delayed_entry_1bar"]["total_return"] <= 0

    record = ok.evaluate_strategy(
        bars,
        signals,
        strategy_id="spike",
        version="v1",
        persist=False,
        fee_bps=0.0,
        slippage_bps=0.0,
        min_trades=1,
    )
    assert "delayed_entry_1bar" in record["failed_gates"]
    assert record["gates"]["delayed_entry_1bar"]["passed"] is False


def test_delayed_entry_1bar_passes_slow_trend_strategy():
    bars = ok.synthetic_trend_bars(240, drift=0.004)
    signals = [1] * len(bars)
    base = ok.run_backtest(bars, signals, fee_bps=0.0, slippage_bps=0.0)
    attacker = ok.run_attacker_tests(ok.normalize_bars(bars), signals, fee_bps=0.0, slippage_bps=0.0, base_metrics=base)
    assert base["total_return"] > 0
    assert attacker["delayed_entry_1bar"]["passed"] is True
    assert attacker["delayed_entry_1bar"]["total_return"] > 0


def _regime_shift_bars(n=200, up_frac=0.20, up=0.01, down=-0.012):
    closes = [100.0]
    px = 100.0
    cut = int(n * up_frac)
    for i in range(1, n):
        px *= 1.0 + (up if i <= cut else down)
        closes.append(px)
    return _bars_from_closes(closes)


def test_shifted_start_date_kills_lucky_window_strategy():
    bars = _regime_shift_bars()
    signals = [1] * len(bars)
    attacker = ok.run_attacker_tests(ok.normalize_bars(bars), signals, fee_bps=0.0, slippage_bps=0.0)
    windows = attacker["shifted_start_date"]["windows"]
    assert [row["drop_fraction"] for row in windows] == [0.10, 0.20]
    assert any(row["total_return"] <= 0 for row in windows)
    assert attacker["shifted_start_date"]["passed"] is False

    record = ok.evaluate_strategy(
        bars,
        signals,
        strategy_id="lucky_start",
        version="v1",
        persist=False,
        fee_bps=0.0,
        slippage_bps=0.0,
        min_trades=1,
    )
    assert "shifted_start_date" in record["failed_gates"]
    assert record["attacker"]["shifted_start_date"]["passed"] is False


def test_shifted_start_date_passes_when_edge_survives_later_starts():
    bars = ok.synthetic_trend_bars(240, drift=0.004)
    signals = [1] * len(bars)
    attacker = ok.run_attacker_tests(ok.normalize_bars(bars), signals, fee_bps=0.0, slippage_bps=0.0)
    assert attacker["shifted_start_date"]["passed"] is True
    assert all(row["total_return"] > 0 for row in attacker["shifted_start_date"]["windows"])


def test_ledger_records_all_three_attacker_gates():
    bars = ok.synthetic_trend_bars(160)
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Path(tmp) / "backtest_ledger.json"
        record = ok.evaluate_strategy(
            bars,
            ok.always_long_signal,
            strategy_id="ledger_attacker",
            version="v1",
            min_trades=1,
            ledger_path=ledger,
        )
        saved = json.loads(ledger.read_text(encoding="utf-8"))
        entry = saved["entries"][0]
        assert set(entry["attacker"]) == {"drop_top_5_trades", "delayed_entry_1bar", "shifted_start_date"}
        assert "drop_top_5_trades" in entry["gates"]
        assert "delayed_entry_1bar" in entry["gates"]
        assert "shifted_start_date" in entry["gates"]
        assert entry["zero_token"] is True
        assert record["attacker"]["drop_top_5_trades"]["drop_k"] == 5


def test_delay_signals_turns_next_bar_into_t_plus_two():
    assert ok.delay_signals([0, 1, 1, 0, 0], 1) == [0, 0, 1, 1, 0]


def test_stress_triples_costs_and_flags_3x_gate():
    bars = ok.synthetic_trend_bars(120, drift=0.00005)
    record = ok.evaluate_strategy(
        bars,
        ok.momentum_signal(3),
        strategy_id="thin_edge_3x",
        version="v1",
        persist=False,
        fee_bps=20.0,
        slippage_bps=20.0,
        min_trades=1,
    )
    assert "stress_3x" in record
    assert record["stress_3x"]["total_return"] <= record["stress_2x"]["total_return"] + 1e-12
    assert "stress_3x_costs" in record["gates"]
    if record["stress_3x"]["total_return"] <= 0:
        assert "3x_cost_stress" in record["failed_gates"]
        assert record["verdict"] == "KILL"


def test_hlz_hurdle_rises_with_trial_count_and_floors_at_three():
    assert ok.adjusted_t_stat_hurdle(1) == 3.0
    assert ok.hlz_hurdle(1) < 3.0
    assert ok.adjusted_t_stat_hurdle(80) > ok.adjusted_t_stat_hurdle(5)
    assert ok.adjusted_t_stat_hurdle(80) >= 3.0


def test_ledger_counts_killed_trials_and_raises_hurdle_without_wiping(tmp_path):
    ledger = tmp_path / "backtest_ledger.json"
    first = ok.evaluate_strategy(
        ok.synthetic_trend_bars(80),
        ok.momentum_signal(),
        strategy_id="killed_one",
        version="v0",
        min_trades=100,
        ledger_path=ledger,
    )
    assert first["verdict"] == "KILL"
    second = ok.evaluate_strategy(
        ok.synthetic_trend_bars(80),
        ok.always_long_signal,
        strategy_id="killed_two",
        version="v0",
        min_trades=100,
        ledger_path=ledger,
    )
    saved = json.loads(ledger.read_text(encoding="utf-8"))
    assert saved["totalTrials"] == 2
    assert len(saved["entries"]) == 2
    assert saved["adjustedTStatHurdle"] >= 3.0
    assert saved["summary"]["totalTrials"] == 2
    assert {row["strategy_id"] for row in saved["entries"]} == {"killed_one", "killed_two"}
    assert second["num_trials"] == 2
    # Same strategy/version updates in place and still counts as another trial.
    ok.evaluate_strategy(
        ok.synthetic_trend_bars(80),
        ok.momentum_signal(),
        strategy_id="killed_one",
        version="v0",
        min_trades=100,
        ledger_path=ledger,
    )
    updated = json.loads(ledger.read_text(encoding="utf-8"))
    assert updated["totalTrials"] == 3
    assert len(updated["entries"]) == 2
