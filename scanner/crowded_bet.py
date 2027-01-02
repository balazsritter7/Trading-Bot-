#!/usr/bin/env python3
"""Cross-strategy crowded-bet and same-direction crypto concentration guard.

Zero-token checks used before a Scanner paper fill or an ACTIVE setup.
Hyperliquid RS positions are read from portfolio.json and skipped when the
file is missing, empty, or unreadable.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
HL_PORTFOLIO_PATH = REPO_ROOT / "hyperliquid_bot" / "state" / "portfolio.json"
PAPER_PORTFOLIO_PATH = BASE_DIR / "paper_portfolio.json"

DEFAULT_MAX_SAME_DIR_CRYPTO = 3
REASON_SAME_SYMBOL = "crowded_bet_same_symbol"
REASON_DIRECTION_CAP = "crowded_bet_direction_cap"


def max_same_dir_crypto() -> int:
    raw = os.environ.get("SCANNER_MAX_SAME_DIR_CRYPTO")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_MAX_SAME_DIR_CRYPTO
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        return DEFAULT_MAX_SAME_DIR_CRYPTO
    return value if value > 0 else DEFAULT_MAX_SAME_DIR_CRYPTO


def normalize_symbol(value: object) -> str:
    return str(value or "").strip().upper()


def normalize_side(value: object) -> str:
    raw = str(value or "").strip().upper()
    if raw in {"DOWN", "SHORT", "SELL"}:
        return "SHORT"
    return "LONG"


def is_crypto(asset_class: object, symbol: object = None) -> bool:
    raw = str(asset_class or "").strip().lower()
    if raw == "crypto":
        return True
    if raw in {"stock", "equity", "etf"}:
        return False
    # Missing asset class defaults to crypto: HL coins and scanner perps.
    return True


def load_json_object(path: Path) -> dict:
    try:
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return {}


def _bet(symbol: object, side: object, asset_class: object, book: str) -> Optional[dict]:
    key = normalize_symbol(symbol)
    if not key:
        return None
    return {
        "symbol": key,
        "side": normalize_side(side),
        "asset_class": "crypto" if is_crypto(asset_class, key) else "stock",
        "book": book,
    }


def scanner_open_bets(portfolio: Optional[dict] = None, path: Optional[Path] = None) -> List[dict]:
    book = portfolio if isinstance(portfolio, dict) else load_json_object(path or PAPER_PORTFOLIO_PATH)
    out: List[dict] = []
    for pos in book.get("open_positions") or []:
        if not isinstance(pos, dict):
            continue
        row = _bet(pos.get("symbol"), pos.get("side") or pos.get("direction"), pos.get("asset_class"), "scanner")
        if row:
            out.append(row)
    return out


def hl_open_bets(path: Optional[Path] = None, portfolio: Optional[dict] = None) -> List[dict]:
    """Return Hyperliquid RS open bets. Missing/empty/corrupt files yield []."""
    book = portfolio if isinstance(portfolio, dict) else load_json_object(path or HL_PORTFOLIO_PATH)
    positions = book.get("positions") if isinstance(book, dict) else None
    if not positions:
        return []
    out: List[dict] = []
    if isinstance(positions, dict):
        items = positions.items()
    elif isinstance(positions, list):
        items = []
        for pos in positions:
            if isinstance(pos, dict):
                items.append((pos.get("symbol") or pos.get("coin"), pos))
    else:
        return []
    for symbol, pos in items:
        if not isinstance(pos, dict):
            continue
        try:
            qty = float(pos.get("qty") or 0.0)
        except (TypeError, ValueError):
            continue
        if abs(qty) <= 1e-12:
            continue
        side = pos.get("side") or ("LONG" if qty > 0 else "SHORT")
        row = _bet(symbol or pos.get("symbol") or pos.get("coin"), side, "crypto", "hyperliquid")
        if row:
            out.append(row)
    return out


def setup_open_bets(setups: Optional[Iterable[dict]] = None) -> List[dict]:
    out: List[dict] = []
    for row in setups or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("status") or "") not in {"WAITING_ENTRY", "ACTIVE"}:
            continue
        bet = _bet(row.get("symbol"), row.get("direction") or row.get("side"), row.get("asset_class"), "setup")
        if bet:
            out.append(bet)
    return out


def same_symbol_same_direction(symbol: str, side: str, bets: Sequence[dict]) -> bool:
    key = normalize_symbol(symbol)
    want = normalize_side(side)
    for bet in bets:
        if bet.get("symbol") == key and bet.get("side") == want:
            return True
    return False


def same_dir_crypto_count(side: str, bets: Sequence[dict]) -> int:
    want = normalize_side(side)
    return sum(1 for bet in bets if bet.get("side") == want and bet.get("asset_class") == "crypto")


def crowded_bet_reason(
    symbol: str,
    side: str,
    asset_class: object = "crypto",
    *,
    scanner_bets: Optional[Sequence[dict]] = None,
    hl_bets: Optional[Sequence[dict]] = None,
    extra_bets: Optional[Sequence[dict]] = None,
    max_same_dir: Optional[int] = None,
    count_extra_for_cap: bool = False,
) -> Optional[str]:
    """Return a skip reason, or None when the new bet is allowed."""
    scanner = list(scanner_bets or [])
    hl = list(hl_bets or [])
    extra = list(extra_bets or [])
    combined = scanner + hl + extra
    if same_symbol_same_direction(symbol, side, combined):
        return REASON_SAME_SYMBOL
    if is_crypto(asset_class, symbol):
        cap_pool = scanner + extra if count_extra_for_cap else scanner
        cap = DEFAULT_MAX_SAME_DIR_CRYPTO if max_same_dir is None else int(max_same_dir)
        if cap > 0 and same_dir_crypto_count(side, cap_pool) >= cap:
            return REASON_DIRECTION_CAP
    return None


def load_cross_book_bets(
    *,
    scanner_portfolio: Optional[dict] = None,
    scanner_path: Optional[Path] = None,
    hl_path: Optional[Path] = None,
    hl_portfolio: Optional[dict] = None,
) -> tuple:
    return (
        scanner_open_bets(scanner_portfolio, scanner_path),
        hl_open_bets(hl_path, hl_portfolio),
    )
