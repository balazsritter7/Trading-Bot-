"""Drift check OK / Kevés minta / WATCH / RETIRE classifications."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import drift_check as dc  # noqa: E402

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)


def test_small_sample_is_ok_and_labeled_keves_minta():
    judged = dc.classify_strategy(
        closed_trades=4,
        drawdown_pct=-1.2,
        profit_factor_value=0.2,
        expectancy_value=-12.0,
    )
    assert judged["status"] == "OK"
    assert judged["sampleLabel"] == "Kevés minta"
    assert "Kevés minta" in judged["reasonHu"]
    assert judged["status"] != "RETIRE"


def test_watch_on_drawdown_or_weak_profit_factor():
    dd = dc.classify_strategy(closed_trades=12, drawdown_pct=-4.0, profit_factor_value=1.4, expectancy_value=3.0)
    assert dd["status"] == "WATCH"
    pf = dc.classify_strategy(closed_trades=10, drawdown_pct=-1.0, profit_factor_value=0.92, expectancy_value=-1.0)
    assert pf["status"] == "WATCH"


def test_retire_on_static_dd_near_hyro_limit():
    judged = dc.classify_strategy(
        closed_trades=3,
        drawdown_pct=-8.0,
        profit_factor_value=0.1,
        expectancy_value=-20.0,
    )
    assert judged["status"] == "RETIRE"
    assert "−8%" in judged["reasonHu"] or "-8%" in judged["reasonHu"]


def test_retire_on_long_sample_weak_pf_and_negative_expectancy():
    judged = dc.classify_strategy(
        closed_trades=20,
        drawdown_pct=-2.0,
        profit_factor_value=0.80,
        expectancy_value=-4.5,
    )
    assert judged["status"] == "RETIRE"


def test_ok_when_healthy_and_sample_is_large_enough():
    judged = dc.classify_strategy(
        closed_trades=14,
        drawdown_pct=1.9,
        profit_factor_value=1.25,
        expectancy_value=8.0,
    )
    assert judged["status"] == "OK"
    assert judged["sampleLabel"] is None


def test_build_report_reads_live_shaped_state(tmp_path):
    paper = {
        "starting_equity_usd": 10_000.0,
        "equity_usd": 10_190.0,
        "closed_trades": [{"net_pnl_usd": 10.0}] * 12,
        "open_positions": [],
    }
    hl = {"starting_capital_usd": 10_000.0, "equity_usd": 9_550.0, "positions": {}}
    vm = {
        "starting_equity_usd": 10_000.0,
        "equity_history": [{"date": "2027-01-01", "equity": 10_040.0}],
        "broker_snapshot": {"equity_usd": 10_040.0, "positions": []},
    }
    trades = tmp_path / "trades.csv"
    trades.write_text(
        "timestamp_utc,rebalance_date_utc,coin,side,qty,fill_px,mid_px,spread_bps,slippage_bps,notional_usd,fee_usd,realized_pnl_usd,reason\n",
        encoding="utf-8",
    )
    report = dc.build_report(
        now=NOW,
        paper=paper,
        hl=hl,
        vmaster=vm,
        hl_trades_path=trades,
        vmaster_journal_path=tmp_path / "missing.csv",
    )
    assert report["updatedAtUtc"] == "2027-01-02T12:00:00Z"
    assert report["strategies"]["scanner"]["status"] == "OK"
    assert report["strategies"]["hyperliquid"]["status"] == "WATCH"
    assert report["strategies"]["vmaster"]["sampleLabel"] == "Kevés minta"
    assert report["strategies"]["vmaster"]["status"] == "OK"
    assert report["overallStatus"] == "WATCH"
    assert "HyroTrader" in report["strategies"]["hyperliquid"]["reasonHu"] or "visszaesés" in report["strategies"]["hyperliquid"]["reasonHu"]
