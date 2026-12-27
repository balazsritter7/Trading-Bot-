"""Shared macro helpers. Business rules use full precision; rounding is display-only."""
from __future__ import annotations

from typing import Dict, Iterable, List, Sequence

MODEL_VERSION = "macro-ewma-pandas-unbiased-v1"
# Documented tolerance between Python pandas and the TypeScript port on the
# audit sine sample after both use unbiased EWMA std.
Z_ABS_TOLERANCE = 1e-9
RISK_OFF_THRESHOLD = 60.0


def risk_off_from_raw(probabilities: Dict[str, float]) -> float:
    return float(probabilities["risk_off_inflation"] + probabilities["risk_off_disinflation"])


def decision_risk_off(risk_off_full_precision: float, ok: bool) -> bool:
    if not ok:
        return False
    return float(risk_off_full_precision) >= RISK_OFF_THRESHOLD


def display_pct(value: float, digits: int = 1) -> float:
    factor = 10 ** digits
    return round(float(value) * factor) / factor
