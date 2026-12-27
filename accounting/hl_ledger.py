"""Reconstruct Hyperliquid paper round-trips from the immutable fill log.

A trade is the signed inventory of one instrument and one strategy from the
moment quantity leaves zero until it returns to zero. Partial reductions are
not closed trades. A fill that flips direction is split into a closing leg
and a new opening leg. Fees are allocated pro-rata by quantity. Duplicate
events and identical timestamps are handled deterministically.
"""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

QTY_EPS = 1e-9
STRATEGY_DEFAULT = "hyperliquid_core12_rs"


def _f(value: object, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def fill_event_id(row: dict) -> str:
    explicit = str(row.get("event_id") or row.get("fill_id") or "").strip()
    if explicit:
        return explicit
    payload = "|".join(
        [
            str(row.get("timestamp_utc") or ""),
            str(row.get("coin") or ""),
            str(row.get("side") or ""),
            f"{_f(row.get('qty')):.10f}",
            f"{_f(row.get('fill_px')):.10f}",
            str(row.get("reason") or ""),
            f"{_f(row.get('realized_pnl_usd')):.10f}",
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def signed_qty(side: str, qty: float) -> float:
    side_u = str(side or "").strip().upper()
    qty = abs(float(qty))
    if side_u in {"SELL", "SHORT"}:
        return -qty
    return qty


@dataclass
class Fill:
    timestamp_utc: str
    coin: str
    side: str
    qty: float
    fill_px: float
    fee_usd: float
    realized_pnl_usd: float
    reason: str
    strategy: str
    event_id: str
    mid_px: float = 0.0
    raw: dict = field(default_factory=dict)


@dataclass
class ClosedTrade:
    coin: str
    strategy: str
    opened_at_utc: str
    closed_at_utc: str
    side: str
    qty: float
    gross_pnl_usd: float
    fees_usd: float
    funding_usd: Optional[float]
    net_pnl_usd: Optional[float]
    fill_count: int
    partial_reductions: int
    sample_label: str = ""


@dataclass
class LedgerResult:
    fills: List[Fill]
    closed_trades: List[ClosedTrade]
    open_positions: Dict[str, float]
    execution_count: int
    nonzero_realization_count: int
    partial_reduction_count: int
    winning_closed: int
    losing_closed: int
    flat_closed: int
    gross_closed_pnl_usd: float
    fees_usd: float
    funding_usd: Optional[float]
    funding_complete: bool
    net_closed_pnl_usd: Optional[float]
    win_rate_pct: Optional[float]
    profit_factor: Optional[float]
    avg_win_usd: Optional[float]
    avg_loss_usd: Optional[float]
    sample_note: str
    duplicate_event_ids: List[str]


def load_fills_csv(path: Path, strategy: str = STRATEGY_DEFAULT) -> List[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [{**row, "strategy": row.get("strategy") or strategy} for row in csv.DictReader(handle)]


def _normalize_fills(rows: Sequence[dict], strategy: str) -> Tuple[List[Fill], List[str]]:
    seen: Dict[str, int] = {}
    duplicates: List[str] = []
    fills: List[Fill] = []
    for index, row in enumerate(rows):
        event_id = fill_event_id(row)
        seen[event_id] = seen.get(event_id, 0) + 1
        if seen[event_id] > 1:
            duplicates.append(event_id)
            continue
        fills.append(
            Fill(
                timestamp_utc=str(row.get("timestamp_utc") or ""),
                coin=str(row.get("coin") or ""),
                side=str(row.get("side") or ""),
                qty=abs(_f(row.get("qty"))),
                fill_px=_f(row.get("fill_px")),
                fee_usd=_f(row.get("fee_usd")),
                realized_pnl_usd=_f(row.get("realized_pnl_usd")),
                reason=str(row.get("reason") or ""),
                strategy=str(row.get("strategy") or strategy),
                event_id=event_id,
                mid_px=_f(row.get("mid_px")),
                raw=dict(row),
            )
        )
    fills.sort(key=lambda item: (item.timestamp_utc, item.coin, item.event_id))
    return fills, duplicates


def reconstruct_ledger(
    rows: Sequence[dict],
    *,
    strategy: str = STRATEGY_DEFAULT,
    funding_by_trade: Optional[Dict[Tuple[str, str, str], float]] = None,
    aggregate_funding_usd: Optional[float] = None,
) -> LedgerResult:
    fills, duplicates = _normalize_fills(rows, strategy)
    qty: Dict[Tuple[str, str], float] = {}
    avg_px: Dict[Tuple[str, str], float] = {}
    open_meta: Dict[Tuple[str, str], dict] = {}
    closed: List[ClosedTrade] = []
    nonzero = 0
    partials = 0
    fees_total = 0.0

    def key_of(fill: Fill) -> Tuple[str, str]:
        return (fill.strategy, fill.coin)

    for fill in fills:
        fees_total += fill.fee_usd
        if abs(fill.realized_pnl_usd) > 0:
            nonzero += 1
        k = key_of(fill)
        signed = signed_qty(fill.side, fill.qty)
        prev = qty.get(k, 0.0)
        remaining = signed
        fee_left = fill.fee_usd

        while abs(remaining) > QTY_EPS:
            prev = qty.get(k, 0.0)
            if abs(prev) <= QTY_EPS:
                qty[k] = remaining
                avg_px[k] = fill.fill_px
                open_meta[k] = {
                    "opened_at_utc": fill.timestamp_utc,
                    "side": "Long" if remaining > 0 else "Short",
                    "qty": abs(remaining),
                    "gross": 0.0,
                    "fees": fee_left,
                    "fills": 1,
                    "partials": 0,
                }
                remaining = 0.0
                fee_left = 0.0
                break

            same_direction = prev * remaining > 0
            if same_direction:
                new_qty = prev + remaining
                avg_px[k] = (abs(prev) * avg_px.get(k, fill.fill_px) + abs(remaining) * fill.fill_px) / abs(new_qty)
                qty[k] = new_qty
                meta = open_meta[k]
                meta["qty"] = abs(new_qty)
                meta["fees"] += fee_left
                meta["fills"] += 1
                remaining = 0.0
                fee_left = 0.0
                break

            close_qty = min(abs(prev), abs(remaining))
            portion = close_qty / abs(remaining) if abs(remaining) > QTY_EPS else 1.0
            fee_part = fee_left * portion
            sign = 1.0 if prev > 0 else -1.0
            gross = sign * close_qty * (fill.fill_px - avg_px.get(k, fill.fill_px))
            meta = open_meta[k]
            meta["gross"] += gross
            meta["fees"] += fee_part
            meta["fills"] += 1
            new_qty = prev + (close_qty if remaining > 0 else -close_qty)
            remaining = remaining - (close_qty if remaining > 0 else -close_qty)
            fee_left -= fee_part

            if abs(new_qty) <= QTY_EPS:
                funding = None
                if funding_by_trade is not None:
                    funding = funding_by_trade.get((fill.strategy, fill.coin, meta["opened_at_utc"]))
                net = None if funding is None else meta["gross"] - meta["fees"] + funding
                closed.append(
                    ClosedTrade(
                        coin=fill.coin,
                        strategy=fill.strategy,
                        opened_at_utc=meta["opened_at_utc"],
                        closed_at_utc=fill.timestamp_utc,
                        side=meta["side"],
                        qty=meta["qty"],
                        gross_pnl_usd=meta["gross"],
                        fees_usd=meta["fees"],
                        funding_usd=funding,
                        net_pnl_usd=net,
                        fill_count=meta["fills"],
                        partial_reductions=meta["partials"],
                    )
                )
                qty[k] = 0.0
                avg_px.pop(k, None)
                open_meta.pop(k, None)
            else:
                meta["partials"] += 1
                partials += 1
                qty[k] = new_qty
                meta["qty"] = abs(new_qty)

            if abs(remaining) > QTY_EPS:
                # Direction flip: leftover opens a new trade at this fill price.
                continue

    open_positions = {
        coin: amount
        for (strat, coin), amount in qty.items()
        if abs(amount) > QTY_EPS
    }
    wins = [trade.gross_pnl_usd for trade in closed if trade.gross_pnl_usd > 0]
    losses = [trade.gross_pnl_usd for trade in closed if trade.gross_pnl_usd < 0]
    flats = [trade for trade in closed if abs(trade.gross_pnl_usd) <= 1e-12]
    win_rate = (len(wins) / len(closed) * 100.0) if closed else None
    profit_factor = None
    if len(closed) >= 10 and losses:
        profit_factor = (sum(wins) / abs(sum(losses))) if losses else None
    funding_complete = funding_by_trade is not None
    net_closed = None
    if funding_complete:
        net_closed = sum((trade.net_pnl_usd or 0.0) for trade in closed)
    sample_note = ""
    if 0 < len(closed) < 10:
        sample_note = "kis minta"
    return LedgerResult(
        fills=fills,
        closed_trades=closed,
        open_positions=open_positions,
        execution_count=len(fills),
        nonzero_realization_count=nonzero,
        partial_reduction_count=partials,
        winning_closed=len(wins),
        losing_closed=len(losses),
        flat_closed=len(flats),
        gross_closed_pnl_usd=sum(trade.gross_pnl_usd for trade in closed),
        fees_usd=fees_total,
        funding_usd=aggregate_funding_usd,
        funding_complete=funding_complete,
        net_closed_pnl_usd=net_closed,
        win_rate_pct=win_rate,
        profit_factor=profit_factor,
        avg_win_usd=(sum(wins) / len(wins)) if wins else None,
        avg_loss_usd=(sum(losses) / len(losses)) if losses else None,
        sample_note=sample_note,
        duplicate_event_ids=duplicates,
    )


def equity_identity(
    starting: float,
    realized_gross: float,
    fees: float,
    funding: float,
    unrealized: float,
) -> float:
    """starting + realized gross − fees + signed funding + open PnL = equity."""
    return starting + realized_gross - fees + funding + unrealized
