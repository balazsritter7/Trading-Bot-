"""V-Master paper-account continuity, order states, and defensive overlay helpers."""
from __future__ import annotations

import hashlib
import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ORDER_STATES = (
    "submitted",
    "pending",
    "partially_filled",
    "filled",
    "canceled",
    "rejected",
)

FILL_STATES = {"filled", "partially_filled"}
DEFENSIVE_GROSS_CAP = 1.0
BREAK_EQUITY_RATIO = 0.5


def client_order_id(strategy: str, rebalance_date: str, symbol: str, side: str, qty: float) -> str:
    raw = f"{strategy}|{rebalance_date}|{symbol}|{side}|{qty:.6f}"
    return "vm-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def apply_defensive_bil_target(weights: Dict[str, float]) -> Dict[str, float]:
    """Cap active risk, then set BIL once to the remainder. Cash is not BIL."""
    out = {sym: float(wt) for sym, wt in weights.items() if abs(float(wt)) > 1e-15}
    non_bil = sum(value for sym, value in out.items() if sym != "BIL")
    if non_bil > DEFENSIVE_GROSS_CAP:
        scale = DEFENSIVE_GROSS_CAP / non_bil
        for sym in list(out):
            if sym != "BIL":
                out[sym] *= scale
        non_bil = DEFENSIVE_GROSS_CAP
    remainder = max(0.0, DEFENSIVE_GROSS_CAP - non_bil)
    if remainder > 1e-15:
        out["BIL"] = remainder
    else:
        out.pop("BIL", None)
    return out


def defensive_gross(weights: Dict[str, float]) -> float:
    return float(sum(abs(v) for v in weights.values()))


def risk_reducing_only(
    current_gross: float,
    proposed_gross: float,
    cap: float = DEFENSIVE_GROSS_CAP,
) -> bool:
    if current_gross <= cap + 1e-12:
        return proposed_gross <= cap + 1e-9
    return proposed_gross <= current_gross + 1e-12


def reconstruct_filled_positions(orders: Sequence[dict]) -> Dict[str, float]:
    """Only verified fills change inventory. Submitted/estimated rows are ignored."""
    qty: Dict[str, float] = {}
    for order in orders:
        status = str(order.get("status") or "").lower()
        if status not in FILL_STATES:
            continue
        filled_qty = order.get("filled_qty")
        if filled_qty is None:
            filled_qty = order.get("qty") if status == "filled" else 0.0
        amount = abs(float(filled_qty or 0.0))
        if amount <= 0:
            continue
        signed = -amount if str(order.get("side") or "").lower() == "sell" else amount
        symbol = str(order.get("symbol") or "")
        qty[symbol] = qty.get(symbol, 0.0) + signed
        if abs(qty[symbol]) <= 1e-12:
            qty.pop(symbol, None)
    return qty


def detect_equity_breaks(
    history: Sequence[dict],
    *,
    cashflows: Optional[Sequence[dict]] = None,
    account_ids: Optional[Sequence[str]] = None,
) -> List[dict]:
    """Flag unexplained breakpoints. A confirmed large loss is not a break."""
    cashflows = list(cashflows or [])
    breaks: List[dict] = []
    prev = None
    for index, row in enumerate(history):
        equity = float(row.get("equity"))
        date = str(row.get("date") or row.get("timestamp_utc") or "")
        account_id = None
        if account_ids and index < len(account_ids):
            account_id = account_ids[index]
        if prev is not None:
            prev_eq = float(prev.get("equity"))
            flow = 0.0
            for item in cashflows:
                if str(item.get("date") or "") == date:
                    flow += float(item.get("amount") or 0.0)
            confirmed_loss = bool(row.get("broker_confirmed_loss"))
            account_changed = bool(
                account_id and prev.get("account_id") and account_id != prev.get("account_id")
            )
            ratio = equity / prev_eq if prev_eq else math.nan
            unexplained = (
                prev_eq > 0
                and math.isfinite(ratio)
                and (ratio < BREAK_EQUITY_RATIO or ratio > 1.0 / BREAK_EQUITY_RATIO)
                and abs(flow) < 1e-9
                and not confirmed_loss
            )
            if account_changed or unexplained:
                breaks.append(
                    {
                        "date": date,
                        "from_equity": prev_eq,
                        "to_equity": equity,
                        "reason": "account_change" if account_changed else "unexplained_breakpoint",
                        "exclude_from_performance": True,
                    }
                )
        prev = {**row, "account_id": account_id}
    return breaks


def cashflow_adjusted_return(start_equity: float, end_equity: float, net_cashflow: float) -> Optional[float]:
    base = start_equity + max(net_cashflow, 0.0)
    if base <= 0:
        return None
    return (end_equity - net_cashflow) / start_equity - 1.0 if start_equity else None


def reconcile_account(
    *,
    broker_equity: Optional[float],
    cash: Optional[float],
    positions_value: Optional[float],
    pending_value: Optional[float],
    cashflows: Optional[float],
) -> dict:
    if broker_equity is None or cash is None or positions_value is None:
        return {
            "ok": False,
            "status": "Egyeztetés szükséges",
            "equity_usd": None,
        }
    reconstructed = cash + positions_value + (pending_value or 0.0) + (cashflows or 0.0)
    delta = reconstructed - broker_equity
    ok = abs(delta) <= 1.0  # $1 tolerance; 40% proximity is not reconciliation
    return {
        "ok": ok,
        "status": "Egyeztetve" if ok else "Egyeztetés szükséges",
        "equity_usd": broker_equity if ok else None,
        "delta_usd": delta,
        "reconstructed_usd": reconstructed,
    }
