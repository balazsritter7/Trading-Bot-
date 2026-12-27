#!/usr/bin/env python3
"""Transparent 4-quadrant macro regime model from free daily market proxies.

Growth / risk axis:
  SPY/TLT trend and 63-day momentum, HYG/IEF credit, CPER/GLD (fallback XLI/XLU),
  inverse VIX.
Inflation axis:
  TIP/IEF breakeven proxy, DBC (fallback GSG/USO) commodities, GLD/TLT, 10Y yield
  (^TNX) 63-day momentum.

Each proxy is smoothed, then scored with a recency-weighted EWMA z-score so the
near past carries more weight. The 2D (growth_z, inflation_z) point is turned
into four probabilities that sum to 100% with a temperature-calibrated softmax
over the quadrant prototypes.

A failed ticker never raises: the remaining proxies are used, and a full data
outage returns a neutral 25/25/25/25 fallback so a daily GitHub Actions run
cannot crash on this overlay.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
STOOQ_CSV = "https://stooq.com/q/d/l/?s={symbol}&i=d"
USER_AGENT = "Mozilla/5.0 (compatible; MioMacroRegime/1.0)"
FETCH_TIMEOUT = 20
HISTORY_RANGE = "5y"
SMOOTH_SPAN = 10
Z_SPAN = 126
Z_MIN_PERIODS = 60
SOFTMAX_TEMPERATURE = 1.15
Z_CLIP = 4.0
MOMENTUM_DAYS = 63

REGIME_KEYS = (
    "risk_on_inflation",
    "risk_on_disinflation",
    "risk_off_inflation",
    "risk_off_disinflation",
)
REGIME_LABELS = {
    "risk_on_inflation": "Risk-On Inflation",
    "risk_on_disinflation": "Risk-On Disinflation",
    "risk_off_inflation": "Risk-Off Inflation",
    "risk_off_disinflation": "Risk-Off Disinflation",
}
REGIME_LABELS_HU = {
    "risk_on_inflation": "Kockázatvállaló infláció",
    "risk_on_disinflation": "Kockázatvállaló dezinfláció",
    "risk_off_inflation": "Kockázatkerülő infláció",
    "risk_off_disinflation": "Kockázatkerülő dezinfláció",
}
PROTOTYPES = {
    "risk_on_inflation": (1.0, 1.0),
    "risk_on_disinflation": (1.0, -1.0),
    "risk_off_inflation": (-1.0, 1.0),
    "risk_off_disinflation": (-1.0, -1.0),
}

YAHOO_TICKERS = [
    "SPY",
    "TLT",
    "HYG",
    "IEF",
    "CPER",
    "GLD",
    "^VIX",
    "TIP",
    "DBC",
    "^TNX",
    "XLI",
    "XLU",
    "GSG",
    "USO",
]
STOOQ_SYMBOLS = {
    "SPY": "spy.us",
    "TLT": "tlt.us",
    "HYG": "hyg.us",
    "IEF": "ief.us",
    "CPER": "cper.us",
    "GLD": "gld.us",
    "^VIX": "^vix",
    "TIP": "tip.us",
    "DBC": "dbc.us",
    "^TNX": "^tnx",
    "XLI": "xli.us",
    "XLU": "xlu.us",
    "GSG": "gsg.us",
    "USO": "uso.us",
}


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json,text/csv,*/*"})
    return session


def _series_from_yahoo(session: requests.Session, ticker: str) -> Optional[pd.Series]:
    url = YAHOO_CHART.format(symbol=quote(ticker, safe=""))
    response = session.get(
        url,
        params={"interval": "1d", "range": HISTORY_RANGE, "events": "div,split"},
        timeout=FETCH_TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    result = ((payload.get("chart") or {}).get("result") or [None])[0]
    if not result:
        return None
    timestamps = result.get("timestamp") or []
    indicators = result.get("indicators") or {}
    adj = ((indicators.get("adjclose") or [{}])[0] or {}).get("adjclose")
    quote_close = ((indicators.get("quote") or [{}])[0] or {}).get("close")
    closes = adj or quote_close or []
    rows = []
    for ts, close in zip(timestamps, closes):
        if close is None or not math.isfinite(float(close)) or float(close) <= 0:
            continue
        day = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
        rows.append((day, float(close)))
    if len(rows) < 80:
        return None
    series = pd.Series({day: px for day, px in rows}, dtype="float64")
    series.index = pd.to_datetime(series.index)
    return series[~series.index.duplicated(keep="last")].sort_index()


def _series_from_stooq(session: requests.Session, ticker: str) -> Optional[pd.Series]:
    symbol = STOOQ_SYMBOLS.get(ticker)
    if not symbol:
        return None
    response = session.get(STOOQ_CSV.format(symbol=quote(symbol, safe="^")), timeout=FETCH_TIMEOUT)
    response.raise_for_status()
    text = response.text.strip()
    if not text or text.lower().startswith("<html") or "Date" not in text.splitlines()[0]:
        return None
    from io import StringIO

    frame = pd.read_csv(StringIO(text))
    if "Date" not in frame.columns or "Close" not in frame.columns:
        return None
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    frame["Close"] = pd.to_numeric(frame["Close"], errors="coerce")
    frame = frame.dropna(subset=["Date", "Close"])
    frame = frame[frame["Close"] > 0].drop_duplicates("Date").sort_values("Date")
    cutoff = pd.Timestamp.utcnow().tz_localize(None) - pd.Timedelta(days=365 * 5 + 20)
    frame = frame[frame["Date"] >= cutoff]
    if len(frame) < 80:
        return None
    series = pd.Series(frame["Close"].to_numpy(dtype="float64"), index=frame["Date"])
    return series


def fetch_close_history() -> Tuple[pd.DataFrame, List[str]]:
    """Download daily closes. Missing tickers are skipped and reported."""
    session = _session()
    warnings: List[str] = []
    columns: Dict[str, pd.Series] = {}
    for ticker in YAHOO_TICKERS:
        series = None
        try:
            series = _series_from_yahoo(session, ticker)
        except Exception as exc:  # noqa: BLE001 — overlay must never crash a bot run
            warnings.append(f"Yahoo {ticker}: {exc}")
        if series is None:
            try:
                series = _series_from_stooq(session, ticker)
                if series is not None:
                    warnings.append(f"{ticker}: Yahoo hiányzott, Stooq tartalékot használtam")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Stooq {ticker}: {exc}")
        if series is None:
            warnings.append(f"{ticker}: nincs használható napi árfolyam")
            continue
        columns[ticker] = series
    if not columns:
        return pd.DataFrame(), warnings
    frame = pd.DataFrame(columns).sort_index().ffill()
    return frame, warnings


def _safe_log_ratio(numer: pd.Series, denom: pd.Series) -> pd.Series:
    ratio = numer / denom.replace(0, np.nan)
    return np.log(ratio.where(ratio > 0))


def _ewma_z(series: pd.Series) -> pd.Series:
    smooth = series.ewm(span=SMOOTH_SPAN, adjust=False, min_periods=5).mean()
    mu = smooth.ewm(span=Z_SPAN, adjust=False, min_periods=Z_MIN_PERIODS).mean()
    sd = smooth.ewm(span=Z_SPAN, adjust=False, min_periods=Z_MIN_PERIODS).std()
    z = (smooth - mu) / sd.replace(0, np.nan)
    return z.clip(-Z_CLIP, Z_CLIP)


def _mean_available(parts: Iterable[pd.Series]) -> pd.Series:
    stacked = pd.concat(list(parts), axis=1)
    return stacked.mean(axis=1, skipna=True)


def _softmax_quadrants(growth_z: float, inflation_z: float, round_display: bool = True) -> Dict[str, float]:
    logits = []
    for key in REGIME_KEYS:
        proto_g, proto_i = PROTOTYPES[key]
        logits.append((growth_z * proto_g + inflation_z * proto_i) / SOFTMAX_TEMPERATURE)
    peak = max(logits)
    exps = [math.exp(value - peak) for value in logits]
    total = sum(exps) or 1.0
    raw = {key: (value / total) * 100.0 for key, value in zip(REGIME_KEYS, exps)}
    if not round_display:
        return raw
    rounded = {key: round(raw[key], 1) for key in REGIME_KEYS}
    drift = round(100.0 - sum(rounded.values()), 1)
    if abs(drift) >= 0.1:
        top = max(REGIME_KEYS, key=lambda key: raw[key])
        rounded[top] = round(rounded[top] + drift, 1)
    return rounded


def _dominant_key(probabilities: Dict[str, float]) -> str:
    return max(REGIME_KEYS, key=lambda key: probabilities[key])


def _neutral_fallback(error: str, warnings: Optional[List[str]] = None) -> dict:
    probabilities = {key: 25.0 for key in REGIME_KEYS}
    notes = list(warnings or [])
    notes.append(error)
    return {
        "ok": False,
        "as_of": None,
        "growth_z": 0.0,
        "inflation_z": 0.0,
        "probabilities": probabilities,
        "probabilities_raw": dict(probabilities),
        "risk_off_probability": 50.0,
        "risk_off_probability_raw": 50.0,
        "risk_on_probability": 50.0,
        "inflation_probability": 50.0,
        "model_weight_label": "modell szerinti súly",
        "model_version": "macro-ewma-pandas-unbiased-v1",
        "dominant": None,
        "dominant_label": "Nincs értelmezhető rezsim",
        "dominant_label_hu": "Nincs értelmezhető rezsim",
        "history": [],
        "proxies": [],
        "warnings": notes,
        "error": error,
        "model": _model_meta(),
    }


def _model_meta() -> dict:
    return {
        "smooth_span": SMOOTH_SPAN,
        "z_span": Z_SPAN,
        "softmax_temperature": SOFTMAX_TEMPERATURE,
        "momentum_days": MOMENTUM_DAYS,
        "history_range": HISTORY_RANGE,
    }


def _build_feature_frame(closes: pd.DataFrame) -> Tuple[pd.DataFrame, List[dict], List[str]]:
    warnings: List[str] = []
    features = pd.DataFrame(index=closes.index)
    proxies: List[dict] = []

    def add_proxy(name: str, axis: str, series: Optional[pd.Series], note: str) -> None:
        if series is None or series.dropna().empty:
            warnings.append(f"{name}: kihagyva, mert nincs elég adat")
            return
        z = _ewma_z(series)
        features[name] = z
        last = series.dropna()
        last_z = z.dropna()
        proxies.append(
            {
                "name": name,
                "axis": axis,
                "last": round(float(last.iloc[-1]), 4) if len(last) else None,
                "z": round(float(last_z.iloc[-1]), 3) if len(last_z) else None,
                "note": note,
            }
        )

    if {"SPY", "TLT"}.issubset(closes.columns):
        spy_tlt = _safe_log_ratio(closes["SPY"], closes["TLT"])
        add_proxy("SPY/TLT trend", "growth", spy_tlt, "Részvény/hosszú kötvény arány")
        add_proxy(
            "SPY/TLT momentum",
            "growth",
            (closes["SPY"] / closes["TLT"]).pct_change(MOMENTUM_DAYS),
            "63 napos SPY/TLT momentum",
        )
    if {"HYG", "IEF"}.issubset(closes.columns):
        add_proxy("HYG/IEF", "growth", _safe_log_ratio(closes["HYG"], closes["IEF"]), "Hitelkockázati étvágy")
    if {"CPER", "GLD"}.issubset(closes.columns):
        add_proxy("CPER/GLD", "growth", _safe_log_ratio(closes["CPER"], closes["GLD"]), "Ciklikus réz / arany")
    elif {"XLI", "XLU"}.issubset(closes.columns):
        add_proxy("XLI/XLU", "growth", _safe_log_ratio(closes["XLI"], closes["XLU"]), "Ciklikus / defenzív részvény")
        warnings.append("CPER/GLD hiányzott, XLI/XLU tartalékot használtam")
    if "^VIX" in closes.columns:
        add_proxy("inverz VIX", "growth", -np.log(closes["^VIX"].where(closes["^VIX"] > 0)), "Alacsonyabb VIX = risk-on")

    if {"TIP", "IEF"}.issubset(closes.columns):
        add_proxy("TIP/IEF", "inflation", _safe_log_ratio(closes["TIP"], closes["IEF"]), "Piaci inflációs várakozás")
    commodity = None
    commodity_name = None
    for ticker in ("DBC", "GSG", "USO"):
        if ticker in closes.columns:
            commodity = np.log(closes[ticker].where(closes[ticker] > 0))
            commodity_name = ticker
            break
    if commodity is not None and commodity_name is not None:
        add_proxy(f"{commodity_name} trend", "inflation", commodity, "Nyersanyagár-trend")
        if commodity_name != "DBC":
            warnings.append(f"DBC hiányzott, {commodity_name} tartalékot használtam")
    if {"GLD", "TLT"}.issubset(closes.columns):
        add_proxy("GLD/TLT", "inflation", _safe_log_ratio(closes["GLD"], closes["TLT"]), "Arany a hosszú kötvényhez képest")
    if "^TNX" in closes.columns:
        add_proxy("^TNX momentum", "inflation", closes["^TNX"].diff(MOMENTUM_DAYS), "10 éves hozam 63 napos változása")

    return features, proxies, warnings


def compute_macro_regime(include_history: bool = True) -> dict:
    """Return the latest 4-quadrant probabilities. Never raises."""
    try:
        closes, fetch_warnings = fetch_close_history()
        if closes.empty or len(closes) < Z_MIN_PERIODS + 10:
            return _neutral_fallback("Nincs elég piaci előzmény a makró rezsimhez", fetch_warnings)

        features, proxies, feature_warnings = _build_feature_frame(closes)
        growth_cols = [col for col, meta in zip(features.columns, proxies) if meta["axis"] == "growth"]
        infl_cols = [col for col, meta in zip(features.columns, proxies) if meta["axis"] == "inflation"]
        if len(growth_cols) < 2 or len(infl_cols) < 2:
            return _neutral_fallback(
                "Túl kevés növekedési vagy inflációs proxy maradt",
                fetch_warnings + feature_warnings,
            )

        growth = _mean_available(features[col] for col in growth_cols)
        inflation = _mean_available(features[col] for col in infl_cols)
        scored = pd.DataFrame({"growth_z": growth, "inflation_z": inflation}).dropna()
        if scored.empty:
            return _neutral_fallback("A z-score számítás nem adott érvényes napot", fetch_warnings + feature_warnings)

        history = []
        if include_history:
            for idx, row in scored.iterrows():
                probs = _softmax_quadrants(float(row["growth_z"]), float(row["inflation_z"]))
                history.append(
                    {
                        "date": idx.strftime("%Y-%m-%d"),
                        "growth_z": round(float(row["growth_z"]), 3),
                        "inflation_z": round(float(row["inflation_z"]), 3),
                        **probs,
                    }
                )

        last = scored.iloc[-1]
        raw_probabilities = _softmax_quadrants(float(last["growth_z"]), float(last["inflation_z"]), round_display=False)
        probabilities = _softmax_quadrants(float(last["growth_z"]), float(last["inflation_z"]), round_display=True)
        dominant = _dominant_key(raw_probabilities)
        risk_off_raw = float(raw_probabilities["risk_off_inflation"] + raw_probabilities["risk_off_disinflation"])
        risk_off = round(risk_off_raw, 1)
        risk_on = round(probabilities["risk_on_inflation"] + probabilities["risk_on_disinflation"], 1)
        infl = round(probabilities["risk_on_inflation"] + probabilities["risk_off_inflation"], 1)
        as_of = scored.index[-1].strftime("%Y-%m-%d")
        warnings = fetch_warnings + feature_warnings
        return {
            "ok": True,
            "as_of": as_of,
            "growth_z": round(float(last["growth_z"]), 3),
            "inflation_z": round(float(last["inflation_z"]), 3),
            "dominant": dominant,
            "dominant_label": REGIME_LABELS[dominant],
            "dominant_label_hu": REGIME_LABELS_HU[dominant],
            "probabilities": probabilities,
            "probabilities_raw": raw_probabilities,
            "risk_off_probability": risk_off,
            "risk_off_probability_raw": risk_off_raw,
            "risk_on_probability": risk_on,
            "inflation_probability": infl,
            "model_weight_label": "modell szerinti súly",
            "model_version": "macro-ewma-pandas-unbiased-v1",
            "history": history,
            "proxies": proxies,
            "warnings": warnings,
            "model": _model_meta(),
        }
    except Exception as exc:  # noqa: BLE001
        return _neutral_fallback(f"Makró rezsim számítás sikertelen: {exc}")


def snapshot_for_state(result: Optional[dict] = None) -> dict:
    """Compact payload stored in bot state files."""
    data = result if result is not None else compute_macro_regime(include_history=False)
    return {
        "ok": bool(data.get("ok")),
        "as_of": data.get("as_of"),
        "dominant": data.get("dominant"),
        "dominant_label": data.get("dominant_label"),
        "growth_z": data.get("growth_z"),
        "inflation_z": data.get("inflation_z"),
        "probabilities": data.get("probabilities"),
        "risk_off_probability": data.get("risk_off_probability_raw", data.get("risk_off_probability")),
        "risk_off_probability_display": data.get("risk_off_probability"),
        "model_version": data.get("model_version"),
        "warnings": data.get("warnings") or [],
        "error": data.get("error"),
    }


def main() -> int:
    result = compute_macro_regime(include_history=True)
    printable = dict(result)
    history = printable.get("history") or []
    printable["history_points"] = len(history)
    printable["history_tail"] = history[-3:]
    printable.pop("history", None)
    print(json.dumps(printable, indent=2, ensure_ascii=False))
    if result.get("ok"):
        total = sum(float(result["probabilities"][key]) for key in REGIME_KEYS)
        print(f"probability_sum={total:.1f} history={len(history)} as_of={result.get('as_of')}")
        return 0
    print("macro regime fallback:", result.get("error"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
