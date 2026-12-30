#!/usr/bin/env python3
"""Deterministic 0-token macro catalyst radar.

Tracks scheduled high-impact events (FOMC, US CPI, US NFP) relevant to crypto,
gold/metals, oil, and indices. Matches events in the next 7 days against open
paper positions and writes a read-only HOLD / TRIM / PAUSE_NEW_ENTRIES plan.
Never invents dates or prices. Never closes a position.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
OUT_PATH = BASE_DIR / "event_radar.json"
PAPER_PATH = BASE_DIR / "paper_portfolio.json"
HL_PATH = REPO_ROOT / "hyperliquid_bot" / "state" / "portfolio.json"
VMASTER_PATH = REPO_ROOT / "vmaster" / "state.json"

NY = ZoneInfo("America/New_York")
HORIZON_DAYS = 7
WITHIN_HOURS = 24
FETCH_TIMEOUT_SEC = 8

# Official Fed 2027 schedule: decision on the second day at 14:00 America/New_York.
# Source: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
# Fed note: each meeting date is tentative until confirmed at the preceding meeting.
FOMC_2027_DECISION_DAYS = (
    "2027-01-27",
    "2027-03-17",
    "2027-04-28",
    "2027-06-09",
    "2027-07-28",
    "2027-09-15",
    "2027-10-27",
    "2027-11-17",
)

# Official BLS CPI releases, 08:30 America/New_York.
# Source: https://www.bls.gov/schedule/news_release/cpi.htm
CPI_RELEASES = (
    ("2026-11-10", False),
    ("2026-12-10", False),
    ("2027-01-13", False),
    ("2027-02-11", False),
    ("2027-03-10", False),
    ("2027-04-13", False),
    ("2027-05-12", False),
    ("2027-06-10", False),
    ("2027-07-14", False),
    ("2027-08-11", False),
    ("2027-09-14", False),
    ("2027-10-14", False),
    ("2027-11-10", False),
    ("2027-12-10", False),
)

# Official BLS Employment Situation (NFP) releases, 08:30 America/New_York.
# Source: https://www.bls.gov/schedule/news_release/empsit.htm
NFP_RELEASES = (
    ("2026-11-06", False),
    ("2026-12-04", False),
    ("2027-01-08", False),
    ("2027-02-05", False),
    ("2027-03-05", False),
    ("2027-04-02", False),
    ("2027-05-07", False),
    ("2027-06-04", False),
    ("2027-07-02", False),
    ("2027-08-06", False),
    ("2027-09-03", False),
    ("2027-10-08", False),
    ("2027-11-05", False),
    ("2027-12-03", False),
)

TITLES = {
    "FOMC": "Fed kamatdöntés",
    "CPI": "US CPI infláció",
    "NFP": "US NFP munkaerőpiac",
}

METALS = {
    "GLD", "IAU", "SLV", "PPLT", "PALL", "GDX", "GDXJ", "NEM", "GOLD", "XAU",
    "XAG", "PAXG", "XAUT", "SILVER", "PLATINUM", "COPPER", "HG",
}
OIL = {"USO", "BNO", "UCO", "SCO", "XLE", "CL", "BZ", "WTI", "BRENT", "OIL", "USOIL"}
INDICES = {
    "SPY", "QQQ", "IWM", "DIA", "VOO", "IVV", "SPX", "NDX", "DJI", "ES", "NQ",
    "YM", "RTY", "VTI", "MDY",
}
CRYPTO_HINTS = {
    "BTC", "ETH", "SOL", "XRP", "AVAX", "LINK", "SUI", "TAO", "VVV", "HYPE",
    "DOGE", "ADA", "BNB",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ny_to_utc(date_str: str, hour: int, minute: int) -> datetime:
    year, month, day = (int(part) for part in date_str.split("-"))
    local = datetime(year, month, day, hour, minute, tzinfo=NY)
    return local.astimezone(timezone.utc)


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


def builtin_events() -> List[dict]:
    events: List[dict] = []
    for day in FOMC_2027_DECISION_DAYS:
        events.append(
            _event(
                kind="FOMC",
                date=day,
                hour=14,
                minute=0,
                unconfirmed=True,
                source="federalreserve.gov FOMC calendar (tentative until prior meeting)",
            )
        )
    for day, unconfirmed in CPI_RELEASES:
        events.append(
            _event(
                kind="CPI",
                date=day,
                hour=8,
                minute=30,
                unconfirmed=unconfirmed,
                source="bls.gov CPI release schedule",
            )
        )
    for day, unconfirmed in NFP_RELEASES:
        events.append(
            _event(
                kind="NFP",
                date=day,
                hour=8,
                minute=30,
                unconfirmed=unconfirmed,
                source="bls.gov Employment Situation schedule",
            )
        )
    events.sort(key=lambda row: row["release_at_utc"])
    return events


def _event(*, kind: str, date: str, hour: int, minute: int, unconfirmed: bool, source: str) -> dict:
    release = ny_to_utc(date, hour, minute)
    return {
        "id": f"{kind}-{date}",
        "kind": kind,
        "title": TITLES[kind],
        "date": date,
        "release_at_utc": iso(release),
        "timezone": "America/New_York",
        "unconfirmed": bool(unconfirmed),
        "source": source,
        "impact": "HIGH",
        "relevant_books": ["crypto", "gold", "oil", "indices"],
    }


def _parse_bls_dates(html: str, year: int) -> List[str]:
    months = {
        "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
        "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
        "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
        "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
    }
    found: List[str] = []
    pattern = re.compile(
        r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
        r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
        r"Dec(?:ember)?)\.?\s+(\d{1,2}),\s+(20\d{2})",
        re.IGNORECASE,
    )
    for match in pattern.finditer(html or ""):
        month = months.get(match.group(1).lower().rstrip("."))
        day = int(match.group(2))
        yr = int(match.group(3))
        if month and yr == year:
            found.append(f"{yr:04d}-{month:02d}-{day:02d}")
    # Preserve order, drop duplicates.
    out: List[str] = []
    seen = set()
    for item in found:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def fetch_public_calendar(now: Optional[datetime] = None) -> Tuple[Optional[List[dict]], List[str]]:
    """Best-effort fetch of free public calendars. Failures return None + notes."""
    now = now or utc_now()
    notes: List[str] = []
    try:
        import requests
    except ImportError:
        return None, ["requests unavailable; using built-in verified schedule"]

    headers = {"User-Agent": "mio-event-radar/1.0 (0-token; research)"}
    fetched: Dict[str, List[str]] = {}
    urls = {
        "CPI": "https://www.bls.gov/schedule/news_release/cpi.htm",
        "NFP": "https://www.bls.gov/schedule/news_release/empsit.htm",
    }
    for kind, url in urls.items():
        try:
            response = requests.get(url, timeout=FETCH_TIMEOUT_SEC, headers=headers)
            response.raise_for_status()
            dates = []
            for year in (now.year, now.year + 1):
                dates.extend(_parse_bls_dates(response.text, year))
            if dates:
                fetched[kind] = dates
            else:
                notes.append(f"{kind} public calendar parse returned no dates")
        except Exception as exc:
            notes.append(f"{kind} public calendar fetch failed: {exc}")

    if not fetched:
        return None, notes or ["public calendar fetch failed"]

    events = builtin_events()
    by_id = {row["id"]: row for row in events}
    for kind, dates in fetched.items():
        builtin_dates = {row["date"] for row in events if row["kind"] == kind}
        for date in dates:
            event_id = f"{kind}-{date}"
            if event_id in by_id:
                by_id[event_id]["source"] = f"public {kind} calendar + built-in fallback"
                continue
            # A live date that is not on the verified fallback is kept, marked unconfirmed.
            if date not in builtin_dates:
                extra = _event(
                    kind=kind,
                    date=date,
                    hour=8,
                    minute=30,
                    unconfirmed=True,
                    source=f"public {kind} calendar (not on verified fallback)",
                )
                events.append(extra)
                by_id[event_id] = extra
    events.sort(key=lambda row: row["release_at_utc"])
    return events, notes


def classify_symbol(symbol: str, asset_class: Optional[str] = None) -> str:
    raw = str(symbol or "").upper().replace("-USD", "").replace("/USD", "")
    klass = str(asset_class or "").lower()
    if raw in METALS or "GOLD" in raw or raw.endswith("XAU"):
        return "gold"
    if raw in OIL or "OIL" in raw:
        return "oil"
    if raw in INDICES:
        return "indices"
    if klass == "crypto" or raw in CRYPTO_HINTS:
        return "crypto"
    if klass in {"stock", "equity", "etf"}:
        if raw in {"UUP", "BIL", "IEF", "TLT", "SHY"}:
            return "indices"
        return "indices"
    return "crypto" if klass == "" else "indices"


def collect_open_positions(
    paper: Optional[dict] = None,
    hyperliquid: Optional[dict] = None,
    vmaster: Optional[dict] = None,
) -> List[dict]:
    rows: List[dict] = []
    for pos in (paper or {}).get("open_positions") or []:
        symbol = str(pos.get("symbol") or "").upper()
        if not symbol:
            continue
        rows.append(
            {
                "book": "scanner",
                "symbol": symbol,
                "side": str(pos.get("side") or "LONG").upper(),
                "asset_class": pos.get("asset_class") or "crypto",
                "bucket": classify_symbol(symbol, pos.get("asset_class")),
                "qty": pos.get("qty"),
                "mark_px": pos.get("mark_px") or pos.get("entry"),
            }
        )
    for symbol, pos in ((hyperliquid or {}).get("positions") or {}).items():
        qty = pos.get("qty") if isinstance(pos, dict) else None
        try:
            qty_f = float(qty)
        except (TypeError, ValueError):
            continue
        if qty_f == 0:
            continue
        rows.append(
            {
                "book": "hyperliquid",
                "symbol": str(symbol).upper(),
                "side": "LONG" if qty_f > 0 else "SHORT",
                "asset_class": "crypto",
                "bucket": classify_symbol(str(symbol), "crypto"),
                "qty": qty_f,
                "mark_px": pos.get("mark_px") if isinstance(pos, dict) else None,
            }
        )
    snapshot = (vmaster or {}).get("broker_snapshot") or {}
    for pos in snapshot.get("positions") or []:
        symbol = str(pos.get("symbol") or "").upper()
        if not symbol:
            continue
        rows.append(
            {
                "book": "vmaster",
                "symbol": symbol,
                "side": "SHORT" if str(pos.get("side") or "").lower() == "short" else "LONG",
                "asset_class": "stock",
                "bucket": classify_symbol(symbol, "stock"),
                "qty": pos.get("qty"),
                "mark_px": None,
            }
        )
    for symbol in ((vmaster or {}).get("crypto_positions") or {}):
        rows.append(
            {
                "book": "vmaster",
                "symbol": str(symbol).upper().replace("/USD", "").replace("-USD", ""),
                "side": "LONG",
                "asset_class": "crypto",
                "bucket": "crypto",
                "qty": None,
                "mark_px": None,
            }
        )
    return rows


def _parse_release(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def rate_exposure(upcoming: Sequence[dict], positions: Sequence[dict], now: datetime) -> dict:
    relevant = [pos for pos in positions if pos.get("bucket") in {"crypto", "gold", "oil", "indices"}]
    within_24h = False
    hours_to_next = None
    next_event = upcoming[0] if upcoming else None
    if next_event:
        delta = _parse_release(next_event["release_at_utc"]) - now
        hours_to_next = delta.total_seconds() / 3600.0
        within_24h = 0 <= hours_to_next <= WITHIN_HOURS

    if not upcoming or not relevant:
        exposure = "LOW"
    elif within_24h:
        exposure = "HIGH"
    elif len(relevant) >= 3 or any(pos.get("bucket") in {"gold", "oil"} for pos in relevant):
        exposure = "HIGH" if within_24h else "MEDIUM"
        if len(relevant) >= 6:
            exposure = "HIGH"
    else:
        exposure = "MEDIUM"

    if exposure == "HIGH" and within_24h:
        plan = "PAUSE_NEW_ENTRIES"
        note = "Magas kitettség: 24 órán belül magas hatású makróesemény van nyitott pozíciók mellett. Új belépés szünetel; a radar nem zár pozíciót."
    elif exposure == "HIGH":
        plan = "TRIM"
        note = "Magas kitettség a következő 7 nap makróeseményeihez. Csökkentési terv, automatikus zárás nélkül."
    elif exposure == "MEDIUM":
        plan = "HOLD"
        note = "Közepes kitettség: van nyitott, érintett pozíció a 7 napos ablakban. Tartás, csak olvasási terv."
    else:
        plan = "HOLD"
        note = "Alacsony kitettség: nincs közeli magas hatású esemény, vagy nincs érintett nyitott pozíció."

    return {
        "exposure": exposure,
        "plan": plan,
        "plan_note_hu": note,
        "within_24h": within_24h,
        "hours_to_next": None if hours_to_next is None else round(hours_to_next, 2),
        "relevant_position_count": len(relevant),
        "open_position_count": len(positions),
    }


def build_radar(
    *,
    now: Optional[datetime] = None,
    events: Optional[Sequence[dict]] = None,
    paper: Optional[dict] = None,
    hyperliquid: Optional[dict] = None,
    vmaster: Optional[dict] = None,
    fetch_public: bool = False,
) -> dict:
    now = now or utc_now()
    errors: List[str] = []
    calendar_source = "builtin_verified"
    catalog = list(events) if events is not None else builtin_events()
    if fetch_public and events is None:
        fetched, notes = fetch_public_calendar(now)
        errors.extend(notes)
        if fetched:
            catalog = fetched
            calendar_source = "public_fetch_with_builtin_fallback"
        else:
            calendar_source = "builtin_verified_fallback"
            errors.append("public calendar unavailable; using built-in verified schedule")

    horizon_end = now + timedelta(days=HORIZON_DAYS)
    upcoming = []
    next_events = []
    for event in catalog:
        try:
            release = _parse_release(event["release_at_utc"])
        except Exception:
            continue
        if release < now:
            continue
        row = dict(event)
        hours = (release - now).total_seconds() / 3600.0
        row["hours_until"] = round(hours, 2)
        row["within_24h"] = 0 <= hours <= WITHIN_HOURS
        row["within_7d"] = release <= horizon_end
        next_events.append(row)
        if row["within_7d"]:
            upcoming.append(row)
    next_events = next_events[:8]
    positions = collect_open_positions(paper, hyperliquid, vmaster)
    rating = rate_exposure(upcoming, positions, now)
    matched = []
    for event in upcoming:
        matched.append(
            {
                **event,
                "matched_positions": [
                    {"book": pos["book"], "symbol": pos["symbol"], "bucket": pos["bucket"], "side": pos["side"]}
                    for pos in positions
                    if pos.get("bucket") in set(event.get("relevant_books") or [])
                ],
            }
        )
    return {
        "updated_at_utc": iso(now),
        "paper_trading_only": True,
        "source": "0-token Event Radar",
        "calendar_source": calendar_source,
        "horizon_days": HORIZON_DAYS,
        "within_24h": bool(next_events[0]["within_24h"]) if next_events else False,
        "hours_to_next": next_events[0]["hours_until"] if next_events else None,
        "exposure": rating["exposure"],
        "plan": rating["plan"],
        "plan_note_hu": rating["plan_note_hu"],
        "relevant_position_count": rating["relevant_position_count"],
        "open_position_count": rating["open_position_count"],
        "upcoming_events": matched,
        "next_events": next_events,
        "open_positions": positions,
        "errors": errors[:20],
        "read_only": True,
        "auto_close": False,
    }


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="0-token Event Radar")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-fetch", action="store_true")
    parser.add_argument("--out", default=str(OUT_PATH))
    parser.add_argument("--paper", default=str(PAPER_PATH))
    parser.add_argument("--hyperliquid", default=str(HL_PATH))
    parser.add_argument("--vmaster", default=str(VMASTER_PATH))
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    now = utc_now()
    try:
        radar = build_radar(
            now=now,
            paper=load_json(Path(args.paper), {}),
            hyperliquid=load_json(Path(args.hyperliquid), {}),
            vmaster=load_json(Path(args.vmaster), {}),
            fetch_public=not args.no_fetch,
        )
        print(
            f"Event radar: exposure={radar['exposure']} plan={radar['plan']} "
            f"upcoming_7d={len(radar['upcoming_events'])} next={len(radar['next_events'])}"
        )
        if args.dry_run:
            return 0
        dump_json(Path(args.out), radar)
        return 0
    except Exception as exc:
        print(f"Event radar failed softly: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
