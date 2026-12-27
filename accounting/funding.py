"""Hyperliquid paper funding: qty × oracle price × funding rate.

Historical aggregate funding in the saved paper ledger has no per-position
split, so reconstructed net results that need that split stay incomplete.
New accruals write a replayable per-instrument ledger and never apply the
same (coin, timestamp) twice. A missed hour is retried; it is not skipped
forever. If oracle price is missing, the row is marked as an estimate.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

FEE_PROFILE = {
    "id": "hl-taker-v1",
    "taker_fee_bps": 3.5,
    "assumption": "Dokumentált feltételezés: 3,5 bp taker díj. A korábbi papírnaplót nem árazzák át.",
    "source": "https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees",
}


def funding_payment(qty: float, oracle_px: Optional[float], funding_rate: float, mark_px: Optional[float] = None) -> dict:
    estimated = oracle_px is None or oracle_px <= 0
    px = float(oracle_px) if not estimated else float(mark_px or 0.0)
    payment = -float(qty) * px * float(funding_rate)
    return {
        "payment_usd": payment,
        "price_used": px,
        "estimated": estimated or px <= 0,
        "label": "becslés" if estimated or px <= 0 else "oracle",
    }


def accrue_from_history(
    *,
    coin: str,
    qty: float,
    rows: Iterable[dict],
    processed: Dict[str, List[int]],
    mark_px: Optional[float] = None,
) -> Tuple[float, List[dict], Dict[str, List[int]]]:
    seen = set(processed.get(coin) or [])
    ledger: List[dict] = []
    total = 0.0
    for row in rows:
        ts = int(row["time"])
        if ts in seen:
            continue
        oracle = row.get("oraclePx", row.get("oracle_px"))
        rate = float(row["fundingRate"])
        item = funding_payment(qty, None if oracle is None else float(oracle), rate, mark_px=mark_px)
        item.update({"coin": coin, "time_ms": ts, "funding_rate": rate, "qty": qty})
        ledger.append(item)
        total += item["payment_usd"]
        seen.add(ts)
    processed = dict(processed)
    processed[coin] = sorted(seen)
    return total, ledger, processed
