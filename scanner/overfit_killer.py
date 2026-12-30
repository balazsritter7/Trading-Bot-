#!/usr/bin/env python3
"""Strictly causal 0-token backtester and Overfit Killer harness.

Signal on bar t executes on bar t+1 (open by default). The newest 30% of bars
stay locked as out-of-sample. Default verdict is KILL; a strategy must earn
PASS through six luck gates. Every evaluated version is persisted, including
KILL. No LLM / AI API calls.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import NormalDist
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

BASE_DIR = Path(__file__).resolve().parent
LEDGER_PATH = BASE_DIR / "backtest_ledger.json"

DEFAULT_MIN_TRADES = 100
DEFAULT_T_STAT = 3.0
DEFAULT_REPRO_DRIFT = 0.01
DEFAULT_FEE_BPS = 5.5
DEFAULT_SLIPPAGE_BPS = 5.0
IS_FRACTION = 0.70
EULER_MASCHERONI = 0.5772156649015329

SignalFn = Callable[[Sequence[dict], int], int]
SignalLike = Union[Sequence[int], SignalFn]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: Path, default):
    try:
        if not path.exists():
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def dump_json(path: Path, payload: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def _finite(value: object) -> Optional[float]:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def normalize_bars(bars: Sequence[dict]) -> List[dict]:
    out: List[dict] = []
    for raw in bars:
        close = _finite(raw.get("c") if raw.get("c") is not None else raw.get("close"))
        if close is None or close <= 0:
            continue
        open_px = _finite(raw.get("o") if raw.get("o") is not None else raw.get("open"))
        high = _finite(raw.get("h") if raw.get("h") is not None else raw.get("high"))
        low = _finite(raw.get("l") if raw.get("l") is not None else raw.get("low"))
        out.append(
            {
                "t": raw.get("t") or raw.get("timestamp_utc"),
                "o": open_px if open_px and open_px > 0 else close,
                "h": high if high and high > 0 else close,
                "l": low if low and low > 0 else close,
                "c": close,
            }
        )
    return out


def split_locked_oos(bars: Sequence[dict], is_fraction: float = IS_FRACTION) -> Tuple[List[dict], List[dict]]:
    n = len(bars)
    cut = int(math.floor(n * is_fraction))
    cut = min(max(cut, 1), max(n - 1, 1))
    return list(bars[:cut]), list(bars[cut:])


def resolve_signals(bars: Sequence[dict], signals: SignalLike) -> List[int]:
    n = len(bars)
    if callable(signals):
        out = []
        for i in range(n):
            # Causal: the callable may only see bars through t.
            value = int(signals(bars[: i + 1], i))
            out.append(1 if value > 0 else -1 if value < 0 else 0)
        return out
    seq = [int(x) for x in list(signals)]
    if len(seq) != n:
        raise ValueError(f"signals length {len(seq)} != bars length {n}")
    return [1 if x > 0 else -1 if x < 0 else 0 for x in seq]


def _fill_price(bar: dict, fill: str) -> float:
    if fill == "close":
        return float(bar["c"])
    return float(bar["o"])


def simulate(
    bars: Sequence[dict],
    signals: Sequence[int],
    *,
    fee_bps: float = DEFAULT_FEE_BPS,
    slippage_bps: float = DEFAULT_SLIPPAGE_BPS,
    fill: str = "open",
    cost_mult: float = 1.0,
) -> dict:
    """Next-bar execution: signal on bar t fills on bar t+1. No same-bar lookahead."""
    bars = normalize_bars(bars)
    n = len(bars)
    if n < 3:
        return empty_metrics()
    if len(signals) != n:
        raise ValueError("signals must align with bars")

    fee = (fee_bps / 10_000.0) * cost_mult
    slip = (slippage_bps / 10_000.0) * cost_mult
    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    position = 0
    entry_fill = 0.0
    last_mark = 0.0
    trade_returns: List[float] = []
    bar_returns: List[float] = []
    trades = 0

    def slipped(px: float, side: int, is_entry: bool) -> float:
        buying = (side > 0 and is_entry) or (side < 0 and not is_entry)
        return px * (1.0 + slip) if buying else px * (1.0 - slip)

    def signed_return(side: int, start: float, end: float) -> float:
        if start <= 0:
            return 0.0
        raw = (end - start) / start
        return raw if side > 0 else -raw

    def mark_equity(mark_px: float) -> None:
        nonlocal equity, last_mark, peak, max_dd
        if position != 0 and last_mark > 0 and mark_px > 0:
            step = signed_return(position, last_mark, mark_px)
            equity *= 1.0 + step
            bar_returns.append(step)
            last_mark = mark_px
        else:
            bar_returns.append(0.0)
        peak = max(peak, equity)
        max_dd = min(max_dd, (equity - peak) / peak if peak else 0.0)

    def close_position(raw_px: float) -> None:
        nonlocal equity, position, entry_fill, last_mark, trades, peak, max_dd
        if position == 0 or entry_fill <= 0:
            return
        exit_fill = slipped(raw_px, position, False)
        net = signed_return(position, entry_fill, exit_fill) - fee
        trade_returns.append(net)
        trades += 1
        # Align equity with the realized exit fill versus the last mark.
        if last_mark > 0:
            equity *= 1.0 + signed_return(position, last_mark, exit_fill)
        equity *= 1.0 - fee
        position = 0
        entry_fill = 0.0
        last_mark = 0.0
        peak = max(peak, equity)
        max_dd = min(max_dd, (equity - peak) / peak if peak else 0.0)

    def open_position(side: int, raw_px: float) -> None:
        nonlocal equity, position, entry_fill, last_mark, peak, max_dd
        entry_fill = slipped(raw_px, side, True)
        equity *= 1.0 - fee
        position = side
        last_mark = entry_fill
        peak = max(peak, equity)
        max_dd = min(max_dd, (equity - peak) / peak if peak else 0.0)

    for t in range(n - 1):
        target = int(signals[t])
        raw_fill = _fill_price(bars[t + 1], fill)
        # Carry the open position to this next-bar fill price, then rebalance.
        if position != 0:
            mark_equity(raw_fill)
        else:
            bar_returns.append(0.0)
        if target != position:
            if position != 0:
                close_position(raw_fill)
            if target != 0:
                open_position(target, raw_fill)

    if position != 0:
        close_position(float(bars[-1]["c"]))

    return metrics_from_returns(trade_returns, bar_returns, equity - 1.0, max_dd, trades)


def empty_metrics() -> dict:
    return {
        "trades": 0,
        "total_return": 0.0,
        "total_return_pct": 0.0,
        "sharpe": 0.0,
        "t_stat": 0.0,
        "max_drawdown_pct": 0.0,
        "win_rate_pct": None,
        "mean_trade_return": 0.0,
        "std_trade_return": 0.0,
    }


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _std(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    mu = _mean(values)
    var = sum((x - mu) ** 2 for x in values) / (len(values) - 1)
    return math.sqrt(var) if var > 0 else 0.0


def _skew_kurt(values: Sequence[float]) -> Tuple[float, float]:
    n = len(values)
    if n < 3:
        return 0.0, 3.0
    mu = _mean(values)
    std = _std(values)
    if std <= 0:
        return 0.0, 3.0
    m3 = sum((x - mu) ** 3 for x in values) / n
    m4 = sum((x - mu) ** 4 for x in values) / n
    skew = m3 / (std ** 3)
    kurt = m4 / (std ** 4)
    return skew, kurt


def metrics_from_returns(
    trade_returns: Sequence[float],
    bar_returns: Sequence[float],
    total_return: float,
    max_dd: float,
    trades: int,
) -> dict:
    wins = [r for r in trade_returns if r > 0]
    mu = _mean(trade_returns)
    sd = _std(trade_returns)
    t_stat = (mu / (sd / math.sqrt(len(trade_returns)))) if sd > 0 and trade_returns else 0.0
    bar_mu = _mean(bar_returns)
    bar_sd = _std(bar_returns)
    sharpe = (bar_mu / bar_sd) if bar_sd > 0 else 0.0
    return {
        "trades": int(trades),
        "total_return": round(total_return, 8),
        "total_return_pct": round(total_return * 100.0, 6),
        "sharpe": round(sharpe, 6),
        "t_stat": round(t_stat, 6),
        "max_drawdown_pct": round(max_dd * 100.0, 6),
        "win_rate_pct": None if not trade_returns else round(len(wins) / len(trade_returns) * 100.0, 4),
        "mean_trade_return": round(mu, 8),
        "std_trade_return": round(sd, 8),
        "n_bar_returns": len(bar_returns),
        "n_trade_returns": len(trade_returns),
    }


def deflated_sharpe(sharpe: float, n_obs: int, num_trials: int, returns: Optional[Sequence[float]] = None) -> dict:
    """Bailey & López de Prado deflated Sharpe penalty for multiple trials."""
    trials = max(int(num_trials), 1)
    n = max(int(n_obs), 2)
    skew, kurt = _skew_kurt(returns or [])
    sr_var = (1.0 - skew * sharpe + ((kurt - 1.0) / 4.0) * (sharpe ** 2)) / (n - 1)
    sr_std = math.sqrt(sr_var) if sr_var > 0 else 0.0
    nd = NormalDist()
    # Expected maximum Sharpe under the null of zero skill.
    z1 = nd.inv_cdf(1.0 - 1.0 / trials) if trials > 1 else 0.0
    z2 = nd.inv_cdf(1.0 - 1.0 / (trials * math.e)) if trials > 1 else 0.0
    max_z = (1.0 - EULER_MASCHERONI) * z1 + EULER_MASCHERONI * z2
    sr_star = sr_std * max_z
    deflated = ((sharpe - sr_star) / sr_std) if sr_std > 0 else (sharpe - sr_star)
    return {
        "sharpe": round(sharpe, 6),
        "sr_star": round(sr_star, 6),
        "sr_std": round(sr_std, 6),
        "deflated_sharpe": round(deflated, 6),
        "num_trials": trials,
        "n_obs": n,
        "skew": round(skew, 6),
        "kurtosis": round(kurt, 6),
        "passed": bool(sharpe > sr_star and deflated > 0),
    }


def relative_drift(a: float, b: float) -> float:
    scale = max(abs(a), abs(b), 1e-12)
    return abs(a - b) / scale


def evaluate_gates(
    full: dict,
    locked_oos: dict,
    stress: dict,
    repro: dict,
    dsr: dict,
    *,
    min_trades: int = DEFAULT_MIN_TRADES,
    t_stat_min: float = DEFAULT_T_STAT,
    repro_drift_max: float = DEFAULT_REPRO_DRIFT,
) -> dict:
    failed: List[str] = []
    gates = {
        "reproducibility": {
            "passed": repro["drift"] <= repro_drift_max,
            "drift": repro["drift"],
            "threshold": repro_drift_max,
        },
        "min_sample_size": {
            "passed": int(full.get("trades") or 0) >= int(min_trades),
            "trades": int(full.get("trades") or 0),
            "threshold": int(min_trades),
        },
        "statistical_significance": {
            "passed": float(full.get("t_stat") or 0.0) >= float(t_stat_min),
            "t_stat": float(full.get("t_stat") or 0.0),
            "threshold": float(t_stat_min),
        },
        "deflated_sharpe": {
            "passed": bool(dsr.get("passed")),
            "deflated_sharpe": dsr.get("deflated_sharpe"),
            "sr_star": dsr.get("sr_star"),
            "num_trials": dsr.get("num_trials"),
        },
        "locked_oos_positive": {
            "passed": float(locked_oos.get("sharpe") or 0.0) > 0 and float(locked_oos.get("total_return") or 0.0) > 0,
            "sharpe": locked_oos.get("sharpe"),
            "total_return": locked_oos.get("total_return"),
        },
        "stress_2x_costs": {
            "passed": float(stress.get("total_return") or 0.0) > 0,
            "total_return": stress.get("total_return"),
            "sharpe": stress.get("sharpe"),
        },
    }
    labels = {
        "reproducibility": "reproducibility_drift",
        "min_sample_size": "min_sample_size",
        "statistical_significance": "t_stat",
        "deflated_sharpe": "deflated_sharpe",
        "locked_oos_positive": "locked_oos",
        "stress_2x_costs": "stress_2x_costs",
    }
    for key, row in gates.items():
        if not row["passed"]:
            failed.append(labels[key])
    verdict = "PASS" if not failed else "KILL"
    return {"verdict": verdict, "failed_gates": failed, "gates": gates}


def run_backtest(
    bars: Sequence[dict],
    signals: SignalLike,
    *,
    fee_bps: float = DEFAULT_FEE_BPS,
    slippage_bps: float = DEFAULT_SLIPPAGE_BPS,
    fill: str = "open",
    cost_mult: float = 1.0,
) -> dict:
    clean = normalize_bars(bars)
    resolved = resolve_signals(clean, signals)
    return simulate(clean, resolved, fee_bps=fee_bps, slippage_bps=slippage_bps, fill=fill, cost_mult=cost_mult)


def evaluate_strategy(
    bars: Sequence[dict],
    signals: SignalLike,
    *,
    strategy_id: str,
    version: str,
    num_trials: int = 1,
    min_trades: int = DEFAULT_MIN_TRADES,
    fee_bps: float = DEFAULT_FEE_BPS,
    slippage_bps: float = DEFAULT_SLIPPAGE_BPS,
    fill: str = "open",
    t_stat_min: float = DEFAULT_T_STAT,
    ledger_path: Optional[Path] = None,
    persist: bool = True,
    now: Optional[datetime] = None,
) -> dict:
    now = now or utc_now()
    clean = normalize_bars(bars)
    resolved = resolve_signals(clean, signals)
    is_bars, oos_bars = split_locked_oos(clean)
    is_signals = resolved[: len(is_bars)]
    oos_signals = resolved[len(is_bars) :]

    def _run() -> dict:
        full = simulate(clean, resolved, fee_bps=fee_bps, slippage_bps=slippage_bps, fill=fill, cost_mult=1.0)
        in_sample = simulate(is_bars, is_signals, fee_bps=fee_bps, slippage_bps=slippage_bps, fill=fill, cost_mult=1.0)
        locked = simulate(oos_bars, oos_signals, fee_bps=fee_bps, slippage_bps=slippage_bps, fill=fill, cost_mult=1.0)
        stress = simulate(oos_bars, oos_signals, fee_bps=fee_bps, slippage_bps=slippage_bps, fill=fill, cost_mult=2.0)
        return {"full": full, "in_sample": in_sample, "locked_oos": locked, "stress_2x": stress}

    first = _run()
    second = _run()
    drift = max(
        relative_drift(first["full"]["total_return"], second["full"]["total_return"]),
        relative_drift(first["full"]["sharpe"], second["full"]["sharpe"]),
        relative_drift(first["locked_oos"]["total_return"], second["locked_oos"]["total_return"]),
    )
    repro = {"drift": round(drift, 8), "rerun_total_return": second["full"]["total_return"]}
    dsr = deflated_sharpe(
        float(first["full"]["sharpe"]),
        int(first["full"].get("n_bar_returns") or 0),
        num_trials,
        None,
    )
    judged = evaluate_gates(
        first["full"],
        first["locked_oos"],
        first["stress_2x"],
        repro,
        dsr,
        min_trades=min_trades,
        t_stat_min=t_stat_min,
    )
    record = {
        "evaluated_at_utc": iso(now),
        "strategy_id": strategy_id,
        "version": version,
        "verdict": judged["verdict"],
        "failed_gates": judged["failed_gates"],
        "gates": judged["gates"],
        "num_trials": int(num_trials),
        "min_trades": int(min_trades),
        "fee_bps": float(fee_bps),
        "slippage_bps": float(slippage_bps),
        "fill": fill,
        "execution": "next_bar",
        "split": {"in_sample_fraction": IS_FRACTION, "locked_oos_fraction": 1.0 - IS_FRACTION},
        "bars": len(clean),
        "in_sample_bars": len(is_bars),
        "locked_oos_bars": len(oos_bars),
        "metrics": first["full"],
        "in_sample": first["in_sample"],
        "locked_oos": first["locked_oos"],
        "stress_2x": first["stress_2x"],
        "reproducibility": repro,
        "deflated_sharpe": dsr,
        "paper_trading_only": True,
        "zero_token": True,
    }
    if persist:
        append_ledger(record, ledger_path or LEDGER_PATH, now=now)
    return record


def empty_ledger(now: Optional[datetime] = None) -> dict:
    now = now or utc_now()
    return {
        "updated_at_utc": iso(now),
        "paper_trading_only": True,
        "source": "0-token Overfit Killer harness",
        "entries": [],
    }


def append_ledger(record: dict, path: Path, now: Optional[datetime] = None) -> dict:
    now = now or utc_now()
    ledger = load_json(path, empty_ledger(now))
    if not isinstance(ledger, dict):
        ledger = empty_ledger(now)
    entries = [row for row in (ledger.get("entries") or []) if isinstance(row, dict)]
    entries.append(record)
    ledger["entries"] = entries[-200:]
    ledger["updated_at_utc"] = iso(now)
    ledger["paper_trading_only"] = True
    ledger["source"] = "0-token Overfit Killer harness"
    dump_json(path, ledger)
    return ledger


def synthetic_trend_bars(n: int = 800, start: float = 100.0, drift: float = 0.004) -> List[dict]:
    """Deterministic rising series with small oscillations. For CLI demo / tests."""
    bars = []
    px = start
    for i in range(n):
        shock = 0.0015 if i % 7 else -0.0004
        open_px = px
        close = px * (1.0 + drift + shock)
        high = max(open_px, close) * 1.001
        low = min(open_px, close) * 0.999
        bars.append({"t": i, "o": open_px, "h": high, "l": low, "c": close})
        px = close
    return bars


def always_long_signal(bars: Sequence[dict], index: int) -> int:
    return 1


def momentum_signal(lookback: int = 5) -> SignalFn:
    def _fn(window: Sequence[dict], index: int) -> int:
        if index < lookback:
            return 0
        prev = float(window[index - lookback]["c"])
        last = float(window[index]["c"])
        if prev <= 0:
            return 0
        return 1 if last > prev else -1

    return _fn


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="0-token Overfit Killer harness")
    parser.add_argument("--demo", action="store_true", help="Evaluate a deterministic synthetic strategy")
    parser.add_argument("--strategy-id", default="demo_momentum")
    parser.add_argument("--version", default="v1")
    parser.add_argument("--num-trials", type=int, default=1)
    parser.add_argument("--min-trades", type=int, default=DEFAULT_MIN_TRADES)
    parser.add_argument("--fee-bps", type=float, default=DEFAULT_FEE_BPS)
    parser.add_argument("--slippage-bps", type=float, default=DEFAULT_SLIPPAGE_BPS)
    parser.add_argument("--fill", choices=("open", "close"), default="open")
    parser.add_argument("--bars", help="JSON file with a list of OHLC bars")
    parser.add_argument("--signals", help="JSON file with a list of -1/0/1 signals")
    parser.add_argument("--ledger", default=str(LEDGER_PATH))
    parser.add_argument("--no-persist", action="store_true")
    parser.add_argument("--print-ledger", action="store_true")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    ledger_path = Path(args.ledger)
    if args.print_ledger and not args.demo and not args.bars:
        ledger = load_json(ledger_path, empty_ledger())
        print(json.dumps(ledger, indent=2))
        return 0
    try:
        if args.bars:
            bars = json.loads(Path(args.bars).read_text(encoding="utf-8"))
            if args.signals:
                signals: SignalLike = json.loads(Path(args.signals).read_text(encoding="utf-8"))
            else:
                signals = momentum_signal()
        elif args.demo:
            bars = synthetic_trend_bars()
            signals = momentum_signal()
        else:
            print("Overfit Killer: pass --demo or --bars. Default verdict is KILL until gates pass.")
            ledger = load_json(ledger_path, empty_ledger())
            print(f"Ledger entries: {len(ledger.get('entries') or [])}")
            return 0
        record = evaluate_strategy(
            bars,
            signals,
            strategy_id=args.strategy_id,
            version=args.version,
            num_trials=args.num_trials,
            min_trades=args.min_trades,
            fee_bps=args.fee_bps,
            slippage_bps=args.slippage_bps,
            fill=args.fill,
            ledger_path=ledger_path,
            persist=not args.no_persist,
        )
        print(
            f"Overfit Killer {record['strategy_id']}@{record['version']}: "
            f"{record['verdict']} failed={record['failed_gates']} "
            f"trades={record['metrics']['trades']} t={record['metrics']['t_stat']} "
            f"oos_sharpe={record['locked_oos']['sharpe']}"
        )
        return 0
    except Exception as exc:
        print(f"Overfit Killer failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
