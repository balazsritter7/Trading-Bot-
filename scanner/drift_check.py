#!/usr/bin/env python3
"""Zero-token live strategy drift check for the three paper books.

Reads scanner paper, Hyperliquid RS, and V-Master state. Classifies each
strategy as OK / WATCH / RETIRE against HyroTrader Two-Step limits.
Insufficient samples stay OK and are labeled Kevés minta. No AI tokens.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
OUT_PATH = BASE_DIR / "drift_check.json"
PAPER_PATH = BASE_DIR / "paper_portfolio.json"
HL_PATH = REPO_ROOT / "hyperliquid_bot" / "state" / "portfolio.json"
HL_TRADES_PATH = REPO_ROOT / "hyperliquid_bot" / "state" / "trades.csv"
VMASTER_PATH = REPO_ROOT / "vmaster" / "state.json"
VMASTER_JOURNAL_PATH = REPO_ROOT / "vmaster" / "paper_journal.csv"

MIN_SAMPLE = 10
RETIRE_SAMPLE = 20
WATCH_DD_PCT = -4.0
RETIRE_DD_PCT = -8.0
WATCH_PF = 1.0
RETIRE_PF = 0.85
ROLLING_WINDOW = 20
HYRO_DAILY_DD_PCT = 5.0
HYRO_STATIC_DD_PCT = 10.0

STRATEGY_LABELS = {
    "scanner": "Volume Spike Scanner papírkönyv",
    "hyperliquid": "Hyperliquid RS Long/Short",
    "vmaster": "V-Master Turbo",
}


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


def finite(value: object) -> Optional[float]:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def static_drawdown_pct(equity: Optional[float], start: Optional[float]) -> Optional[float]:
    if equity is None or start is None or start <= 0:
        return None
    return (equity - start) / start * 100.0


def profit_factor(pnls: Sequence[float]) -> Optional[float]:
    wins = sum(x for x in pnls if x > 0)
    losses = abs(sum(x for x in pnls if x < 0))
    if not pnls:
        return None
    if losses <= 1e-12:
        return None if wins <= 1e-12 else float("inf")
    return wins / losses


def expectancy(pnls: Sequence[float]) -> Optional[float]:
    if not pnls:
        return None
    return sum(pnls) / len(pnls)


def rolling_pnls(pnls: Sequence[float], window: int = ROLLING_WINDOW) -> List[float]:
    rows = [float(x) for x in pnls]
    if window > 0 and len(rows) > window:
        return rows[-window:]
    return rows


def classify_strategy(
    *,
    closed_trades: int,
    drawdown_pct: Optional[float],
    profit_factor_value: Optional[float],
    expectancy_value: Optional[float],
) -> dict:
    """Return status, sample label, and a Hungarian reason. Never RETIRE on PF with n < 10."""
    n = max(int(closed_trades), 0)
    dd = drawdown_pct
    pf = profit_factor_value
    exp = expectancy_value
    sample_label = "Kevés minta" if n < MIN_SAMPLE else None
    reasons: List[str] = []
    status = "OK"

    retire_dd = dd is not None and dd <= RETIRE_DD_PCT
    retire_edge = (
        n >= RETIRE_SAMPLE
        and pf is not None
        and math.isfinite(pf)
        and pf < RETIRE_PF
        and exp is not None
        and exp < 0
    )
    watch_dd = dd is not None and dd <= WATCH_DD_PCT
    watch_pf = n >= MIN_SAMPLE and pf is not None and math.isfinite(pf) and pf < WATCH_PF

    if retire_dd or retire_edge:
        status = "RETIRE"
        if retire_dd:
            reasons.append(
                f"A statikus visszaesés {dd:.2f}% a HyroTrader −{HYRO_STATIC_DD_PCT:.0f}% max loss közelében van (−8% RETIRE küszöb)."
            )
        if retire_edge:
            reasons.append(
                f"{n} lezárt ügylet után a profitfaktor {pf:.2f} 0,85 alatt van, és a várható érték negatív."
            )
    elif watch_dd or watch_pf:
        status = "WATCH"
        if watch_dd:
            reasons.append(f"A statikus visszaesés {dd:.2f}% elérte a −4% figyelmeztető szintet.")
        if watch_pf:
            reasons.append(f"A gördülő profitfaktor {pf:.2f} 1,0 alatt van {n} lezárt ügylet után.")
    elif n < MIN_SAMPLE:
        status = "OK"
        reasons.append(
            f"Kevés minta: csak {n} lezárt ügylet van (minimum {MIN_SAMPLE}). "
            "A stratégia nem kerül RETIRE ítéletre a kis minta miatt."
        )
    else:
        reasons.append("A stratégia a HyroTrader limiteken belül van.")

    if n < MIN_SAMPLE and status != "OK" and sample_label:
        reasons.append("A PF/várható érték ítélet kis mintán nem RETIRE, a tőkekeret viszont számít.")

    return {
        "status": status,
        "sampleLabel": sample_label,
        "sample_label": sample_label,
        "reasonHu": " ".join(reasons),
        "reason_hu": " ".join(reasons),
        "closedTrades": n,
        "closed_trades": n,
    }


def _scanner_metrics(paper: dict) -> dict:
    start = finite(paper.get("starting_equity_usd")) or 10_000.0
    equity = finite(paper.get("equity_usd"))
    closed = [row for row in (paper.get("closed_trades") or []) if isinstance(row, dict)]
    pnls = [finite(row.get("net_pnl_usd")) for row in closed]
    pnls = [x for x in pnls if x is not None]
    rolled = rolling_pnls(pnls)
    return {
        "equityUsd": equity,
        "startingEquityUsd": start,
        "drawdownPct": static_drawdown_pct(equity, start),
        "closedTrades": len(closed),
        "profitFactor": profit_factor(rolled),
        "expectancyUsd": expectancy(rolled),
        "rollingWindow": min(len(pnls), ROLLING_WINDOW),
        "openPositions": len(paper.get("open_positions") or []),
        "source": "scanner/paper_portfolio.json",
    }


def _hl_closed_pnls(trades_path: Path) -> List[float]:
    if not trades_path.exists():
        return []
    try:
        from accounting.hl_ledger import load_fills_csv, reconstruct_ledger
    except ImportError:
        sys.path.insert(0, str(REPO_ROOT))
        from accounting.hl_ledger import load_fills_csv, reconstruct_ledger
    try:
        fills = load_fills_csv(trades_path)
        ledger = reconstruct_ledger(fills)
    except Exception:
        pnls: List[float] = []
        try:
            with trades_path.open(encoding="utf-8") as handle:
                for row in csv.DictReader(handle):
                    value = finite(row.get("realized_pnl_usd"))
                    if value is not None and abs(value) > 1e-12:
                        pnls.append(value)
        except OSError:
            return []
        return pnls
    out: List[float] = []
    for trade in ledger.closed_trades:
        value = trade.net_pnl_usd if trade.net_pnl_usd is not None else trade.gross_pnl_usd
        number = finite(value)
        if number is not None:
            out.append(number)
    return out


def _hl_metrics(portfolio: dict, trades_path: Path) -> dict:
    start = finite(portfolio.get("starting_capital_usd")) or 10_000.0
    equity = finite(portfolio.get("equity_usd"))
    pnls = _hl_closed_pnls(trades_path)
    rolled = rolling_pnls(pnls)
    positions = portfolio.get("positions") or {}
    open_n = 0
    if isinstance(positions, dict):
        open_n = sum(1 for pos in positions.values() if isinstance(pos, dict) and abs(finite(pos.get("qty")) or 0.0) > 1e-12)
    return {
        "equityUsd": equity,
        "startingEquityUsd": start,
        "drawdownPct": static_drawdown_pct(equity, start),
        "closedTrades": len(pnls),
        "profitFactor": profit_factor(rolled),
        "expectancyUsd": expectancy(rolled),
        "rollingWindow": min(len(pnls), ROLLING_WINDOW),
        "openPositions": open_n,
        "source": "hyperliquid_bot/state/portfolio.json",
    }


def _vmaster_metrics(state: dict, journal_path: Path) -> dict:
    start = finite(state.get("starting_equity_usd")) or 10_000.0
    snapshot = state.get("broker_snapshot") if isinstance(state.get("broker_snapshot"), dict) else {}
    equity = finite(snapshot.get("equity_usd"))
    if equity is None:
        history = [row for row in (state.get("equity_history") or []) if isinstance(row, dict)]
        if history:
            equity = finite(history[-1].get("equity"))
    journal_rows = 0
    if journal_path.exists():
        try:
            with journal_path.open(encoding="utf-8") as handle:
                journal_rows = sum(1 for _ in csv.DictReader(handle))
        except OSError:
            journal_rows = 0
    # V-Master journal rows are submitted orders, not verified closed round-trips.
    closed = 0
    pnls: List[float] = []
    return {
        "equityUsd": equity,
        "startingEquityUsd": start,
        "drawdownPct": static_drawdown_pct(equity, start),
        "closedTrades": closed,
        "profitFactor": profit_factor(pnls),
        "expectancyUsd": expectancy(pnls),
        "rollingWindow": 0,
        "openPositions": len(snapshot.get("positions") or []) if isinstance(snapshot.get("positions"), list) else 0,
        "journalRows": journal_rows,
        "source": "vmaster/state.json",
    }


def _pack(strategy_id: str, metrics: dict, missing: bool = False) -> dict:
    if missing:
        judged = {
            "status": "OK",
            "sampleLabel": "Kevés minta",
            "sample_label": "Kevés minta",
            "reasonHu": "Az állapotfájl hiányzik vagy üres, ezért nincs elég minta az ítélethez.",
            "reason_hu": "Az állapotfájl hiányzik vagy üres, ezért nincs elég minta az ítélethez.",
            "closedTrades": 0,
            "closed_trades": 0,
        }
    else:
        judged = classify_strategy(
            closed_trades=int(metrics.get("closedTrades") or 0),
            drawdown_pct=metrics.get("drawdownPct"),
            profit_factor_value=metrics.get("profitFactor") if metrics.get("profitFactor") != float("inf") else 99.0,
            expectancy_value=metrics.get("expectancyUsd"),
        )
    pf = metrics.get("profitFactor")
    packed_metrics = {
        "equityUsd": None if metrics.get("equityUsd") is None else round(float(metrics["equityUsd"]), 6),
        "startingEquityUsd": None if metrics.get("startingEquityUsd") is None else round(float(metrics["startingEquityUsd"]), 6),
        "drawdownPct": None if metrics.get("drawdownPct") is None else round(float(metrics["drawdownPct"]), 4),
        "closedTrades": int(metrics.get("closedTrades") or 0),
        "profitFactor": None if pf is None or pf == float("inf") else round(float(pf), 4),
        "expectancyUsd": None if metrics.get("expectancyUsd") is None else round(float(metrics["expectancyUsd"]), 6),
        "rollingWindow": int(metrics.get("rollingWindow") or 0),
        "openPositions": int(metrics.get("openPositions") or 0),
        "source": metrics.get("source"),
        "hyroDailyDdLimitPct": HYRO_DAILY_DD_PCT,
        "hyroStaticDdLimitPct": HYRO_STATIC_DD_PCT,
    }
    if "journalRows" in metrics:
        packed_metrics["journalRows"] = int(metrics.get("journalRows") or 0)
    return {
        "id": strategy_id,
        "name": STRATEGY_LABELS[strategy_id],
        "status": judged["status"],
        "sampleLabel": judged["sampleLabel"],
        "sample_label": judged["sample_label"],
        "reasonHu": judged["reasonHu"],
        "reason_hu": judged["reason_hu"],
        "metrics": packed_metrics,
    }


def overall_status(rows: Sequence[dict]) -> str:
    statuses = {row.get("status") for row in rows}
    if "RETIRE" in statuses:
        return "RETIRE"
    if "WATCH" in statuses:
        return "WATCH"
    return "OK"


def build_report(
    *,
    now: Optional[datetime] = None,
    paper: Optional[dict] = None,
    hl: Optional[dict] = None,
    vmaster: Optional[dict] = None,
    paper_path: Optional[Path] = None,
    hl_path: Optional[Path] = None,
    hl_trades_path: Optional[Path] = None,
    vmaster_path: Optional[Path] = None,
    vmaster_journal_path: Optional[Path] = None,
) -> dict:
    now = now or utc_now()
    paper_file = paper_path or PAPER_PATH
    hl_file = hl_path or HL_PATH
    trades_file = hl_trades_path or HL_TRADES_PATH
    vm_file = vmaster_path or VMASTER_PATH
    vm_journal = vmaster_journal_path or VMASTER_JOURNAL_PATH

    paper_missing = paper is None and not paper_file.exists()
    hl_missing = hl is None and not hl_file.exists()
    vm_missing = vmaster is None and not vm_file.exists()
    paper_book = paper if isinstance(paper, dict) else load_json(paper_file, {})
    hl_book = hl if isinstance(hl, dict) else load_json(hl_file, {})
    vm_book = vmaster if isinstance(vmaster, dict) else load_json(vm_file, {})
    if not isinstance(paper_book, dict):
        paper_book = {}
        paper_missing = True
    if not isinstance(hl_book, dict):
        hl_book = {}
        hl_missing = True
    if not isinstance(vm_book, dict):
        vm_book = {}
        vm_missing = True

    rows = [
        _pack("scanner", _scanner_metrics(paper_book), missing=paper_missing or not paper_book),
        _pack("hyperliquid", _hl_metrics(hl_book, trades_file), missing=hl_missing or not hl_book),
        _pack("vmaster", _vmaster_metrics(vm_book, vm_journal), missing=vm_missing or not vm_book),
    ]
    stamp = iso(now)
    return {
        "updatedAtUtc": stamp,
        "updated_at_utc": stamp,
        "paper_trading_only": True,
        "zero_token": True,
        "source": "0-token Strategy Drift Check",
        "overallStatus": overall_status(rows),
        "overall_status": overall_status(rows),
        "strategies": {row["id"]: row for row in rows},
        "strategyList": rows,
    }


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="0-token strategy drift check")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--out", default=str(OUT_PATH))
    parser.add_argument("--paper", default=str(PAPER_PATH))
    parser.add_argument("--hl", default=str(HL_PATH))
    parser.add_argument("--hl-trades", default=str(HL_TRADES_PATH))
    parser.add_argument("--vmaster", default=str(VMASTER_PATH))
    parser.add_argument("--vmaster-journal", default=str(VMASTER_JOURNAL_PATH))
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    try:
        report = build_report(
            paper_path=Path(args.paper),
            hl_path=Path(args.hl),
            hl_trades_path=Path(args.hl_trades),
            vmaster_path=Path(args.vmaster),
            vmaster_journal_path=Path(args.vmaster_journal),
        )
        print(
            f"Drift check: {report['overallStatus']} | "
            + ", ".join(
                f"{row['id']}={row['status']}"
                + (f"/{row['sampleLabel']}" if row.get("sampleLabel") else "")
                for row in report["strategyList"]
            )
        )
        if args.dry_run:
            return 0
        dump_json(Path(args.out), report)
        return 0
    except Exception as exc:
        print(f"Drift check failed softly: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
