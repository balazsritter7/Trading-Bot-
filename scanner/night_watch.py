#!/usr/bin/env python3
"""0-token Night Watch watchdog.

Read-only monitoring: daily drawdown warning, adverse gaps, missing scanner
stops, feed health, and KILL switch state. Never opens a position. Pings
N8N_ERROR_WEBHOOK_URL only on CRITICAL, and never crashes the workflow.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parent
OUT_PATH = BASE_DIR / "night_watch.json"
PAPER_PATH = BASE_DIR / "paper_portfolio.json"
STATE_PATH = BASE_DIR / "state.json"
HL_PATH = REPO_ROOT / "hyperliquid_bot" / "state" / "portfolio.json"
VMASTER_PATH = REPO_ROOT / "vmaster" / "state.json"

DAILY_WARN_PCT = -1.5
DAILY_STOP_PCT = -2.0
ADVERSE_GAP_PCT = 3.0
SCAN_STALE_MINUTES = 45
FETCH_TIMEOUT_SEC = 8
HL_INFO = "https://api.hyperliquid.xyz/info"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/SPY?interval=1d&range=1d"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: Optional[str]) -> Optional[datetime]:
    text = (value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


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


def kill_switch_active(
    *,
    repo_root: Optional[Path] = None,
    scanner_dir: Optional[Path] = None,
    env: Optional[dict] = None,
) -> bool:
    env = env if env is not None else os.environ
    raw = str(env.get("TRADING_BOT_KILL") or "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    root = repo_root or REPO_ROOT
    scan = scanner_dir or BASE_DIR
    return (root / "KILL").is_file() or (scan / "KILL").is_file()


def _alert(code: str, severity: str, message: str, message_hu: str, **extra) -> dict:
    row = {"code": code, "severity": severity, "message": message, "message_hu": message_hu}
    row.update(extra)
    return row


def check_daily_drawdown(paper: dict) -> List[dict]:
    risk = paper.get("daily_risk") or {}
    try:
        pnl = float(risk.get("daily_pnl_pct"))
    except (TypeError, ValueError):
        return []
    alerts = []
    if pnl <= DAILY_STOP_PCT or risk.get("daily_stop_triggered"):
        alerts.append(
            _alert(
                "DAILY_STOP",
                "CRITICAL",
                f"Daily PnL {pnl:.3f}% reached the {DAILY_STOP_PCT:.1f}% hard stop.",
                f"A napi PnL {pnl:.2f}% elérte a {DAILY_STOP_PCT:.1f}% kemény napi stopot.",
                daily_pnl_pct=pnl,
            )
        )
    elif pnl <= DAILY_WARN_PCT:
        alerts.append(
            _alert(
                "DAILY_DD_WARN",
                "WARNING",
                f"Daily PnL {pnl:.3f}% reached the {DAILY_WARN_PCT:.1f}% warning (hard stop {DAILY_STOP_PCT:.1f}%).",
                f"A napi veszteség {pnl:.2f}% elérte a {DAILY_WARN_PCT:.1f}% figyelmeztetést a {DAILY_STOP_PCT:.1f}% stop előtt.",
                daily_pnl_pct=pnl,
            )
        )
    return alerts


def _finite_px(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def collect_marks(paper: dict, hyperliquid: dict, vmaster: dict) -> Dict[str, dict]:
    marks: Dict[str, dict] = {}
    for pos in paper.get("open_positions") or []:
        symbol = str(pos.get("symbol") or "").upper()
        if not symbol:
            continue
        marks[f"scanner:{symbol}"] = {
            "book": "scanner",
            "symbol": symbol,
            "side": str(pos.get("side") or "LONG").upper(),
            "mark_px": _finite_px(pos.get("mark_px") or pos.get("entry")),
            "stop": pos.get("stop"),
        }
    for symbol, pos in (hyperliquid.get("positions") or {}).items():
        if not isinstance(pos, dict):
            continue
        try:
            qty = float(pos.get("qty") or 0.0)
        except (TypeError, ValueError):
            continue
        if qty == 0:
            continue
        marks[f"hyperliquid:{str(symbol).upper()}"] = {
            "book": "hyperliquid",
            "symbol": str(symbol).upper(),
            "side": "LONG" if qty > 0 else "SHORT",
            "mark_px": _finite_px(pos.get("mark_px")),
            "stop": None,
        }
    snapshot = vmaster.get("broker_snapshot") or {}
    for pos in snapshot.get("positions") or []:
        symbol = str(pos.get("symbol") or "").upper()
        if not symbol:
            continue
        qty = pos.get("qty")
        mark = None
        try:
            mv = float(pos.get("market_value_usd"))
            q = float(qty)
            if q:
                mark = abs(mv / q)
        except (TypeError, ValueError):
            mark = None
        marks[f"vmaster:{symbol}"] = {
            "book": "vmaster",
            "symbol": symbol,
            "side": "SHORT" if str(pos.get("side") or "").lower() == "short" else "LONG",
            "mark_px": mark,
            "stop": None,
        }
    return marks


def check_positions(marks: Dict[str, dict], previous_marks: Optional[dict] = None) -> List[dict]:
    alerts: List[dict] = []
    previous_marks = previous_marks or {}
    for key, row in marks.items():
        if row["book"] == "scanner":
            stop = _finite_px(row.get("stop"))
            if stop is None:
                alerts.append(
                    _alert(
                        "MISSING_STOP",
                        "CRITICAL",
                        f"Scanner position {row['symbol']} has no stop-loss.",
                        f"A szkenner {row['symbol']} pozíciójának nincs stop-loss szintje.",
                        symbol=row["symbol"],
                        book=row["book"],
                    )
                )
        prev = previous_marks.get(key) or {}
        prev_px = _finite_px(prev.get("mark_px") if isinstance(prev, dict) else prev)
        now_px = _finite_px(row.get("mark_px"))
        if prev_px and now_px:
            if row["side"] == "SHORT":
                adverse = (now_px - prev_px) / prev_px * 100.0
            else:
                adverse = (prev_px - now_px) / prev_px * 100.0
            if adverse >= ADVERSE_GAP_PCT:
                alerts.append(
                    _alert(
                        "ADVERSE_GAP",
                        "CRITICAL",
                        f"{row['book']} {row['symbol']} adverse gap {adverse:.2f}% (>= {ADVERSE_GAP_PCT:.1f}%).",
                        f"{row['symbol']} hirtelen {adverse:.2f}% ellenirányú rést mutatott.",
                        symbol=row["symbol"],
                        book=row["book"],
                        adverse_gap_pct=round(adverse, 4),
                    )
                )
    return alerts


def check_feeds(
    *,
    scanner_state: Optional[dict] = None,
    now: Optional[datetime] = None,
    feed_probe=None,
) -> tuple:
    now = now or utc_now()
    alerts: List[dict] = []
    health = {"hyperliquid": "unknown", "yahoo": "unknown", "scanner_state": "unknown"}
    probe = feed_probe or probe_public_feeds
    try:
        probed = probe()
    except Exception as exc:
        probed = {"hyperliquid": False, "yahoo": False, "error": str(exc)}
    hl_ok = bool(probed.get("hyperliquid"))
    y_ok = bool(probed.get("yahoo"))
    health["hyperliquid"] = "ok" if hl_ok else "degraded"
    health["yahoo"] = "ok" if y_ok else "degraded"
    if not hl_ok and not y_ok:
        alerts.append(
            _alert(
                "FEEDS_DOWN",
                "CRITICAL",
                "Hyperliquid and Yahoo market-data feeds are unreachable.",
                "A Hyperliquid és a Yahoo piaci adatfolyam sem elérhető.",
            )
        )
    elif not hl_ok or not y_ok:
        which = "Hyperliquid" if not hl_ok else "Yahoo"
        alerts.append(
            _alert(
                "FEED_DEGRADED",
                "WARNING",
                f"{which} market-data feed is degraded or unreachable.",
                f"A {which} piaci adatfolyam gyenge vagy nem elérhető.",
            )
        )
    last_scan = parse_iso((scanner_state or {}).get("last_scan_utc"))
    if last_scan is None:
        health["scanner_state"] = "missing"
        alerts.append(
            _alert(
                "SCANNER_STATE_MISSING",
                "WARNING",
                "Scanner last_scan_utc is missing.",
                "A szkenner utolsó futási ideje hiányzik.",
            )
        )
    else:
        age_min = (now - last_scan).total_seconds() / 60.0
        health["scanner_age_minutes"] = round(age_min, 2)
        if age_min > SCAN_STALE_MINUTES:
            health["scanner_state"] = "stale"
            alerts.append(
                _alert(
                    "SCANNER_STALE",
                    "WARNING",
                    f"Last scanner run is {age_min:.0f} minutes old.",
                    f"Az utolsó szkennerfutás {age_min:.0f} perce volt.",
                )
            )
        else:
            health["scanner_state"] = "ok"
    return alerts, health


def probe_public_feeds() -> dict:
    result = {"hyperliquid": False, "yahoo": False}
    try:
        import requests
    except ImportError:
        result["error"] = "requests unavailable"
        return result
    headers = {"User-Agent": "mio-night-watch/1.0 (0-token)"}
    try:
        response = requests.post(
            HL_INFO,
            json={"type": "allMids"},
            timeout=FETCH_TIMEOUT_SEC,
            headers=headers,
        )
        result["hyperliquid"] = response.ok and isinstance(response.json(), dict)
    except Exception as exc:
        result["hyperliquid_error"] = str(exc)
    try:
        response = requests.get(YAHOO_CHART, timeout=FETCH_TIMEOUT_SEC, headers=headers)
        result["yahoo"] = response.ok
    except Exception as exc:
        result["yahoo_error"] = str(exc)
    return result


def overall_status(alerts: Sequence[dict], kill_active: bool) -> str:
    if kill_active or any(row.get("severity") == "CRITICAL" for row in alerts):
        return "CRITICAL"
    if any(row.get("severity") == "WARNING" for row in alerts):
        return "WARNING"
    return "OK"


def ping_critical_webhook(payload: dict, url: Optional[str] = None) -> dict:
    target = (url if url is not None else os.environ.get("N8N_ERROR_WEBHOOK_URL") or "").strip()
    if not target:
        return {"attempted": False, "ok": False, "reason": "unset"}
    try:
        import requests

        response = requests.post(target, json=payload, timeout=FETCH_TIMEOUT_SEC)
        return {"attempted": True, "ok": bool(response.ok), "status_code": response.status_code}
    except Exception as exc:
        return {"attempted": True, "ok": False, "error": str(exc)}


def build_watch(
    *,
    now: Optional[datetime] = None,
    paper: Optional[dict] = None,
    hyperliquid: Optional[dict] = None,
    vmaster: Optional[dict] = None,
    scanner_state: Optional[dict] = None,
    previous: Optional[dict] = None,
    kill_active: Optional[bool] = None,
    feed_probe=None,
    ping_webhook: bool = False,
    webhook_url: Optional[str] = None,
) -> dict:
    now = now or utc_now()
    paper = paper or {}
    hyperliquid = hyperliquid or {}
    vmaster = vmaster or {}
    previous = previous or {}
    kill = kill_switch_active() if kill_active is None else bool(kill_active)
    alerts: List[dict] = []
    if kill:
        alerts.append(
            _alert(
                "KILL_SWITCH",
                "CRITICAL",
                "KILL switch is active. New paper entries are blocked.",
                "A KILL kapcsoló aktív. Új papírbelépés nincs, a stop/cél kezelés fut tovább.",
            )
        )
    alerts.extend(check_daily_drawdown(paper))
    marks = collect_marks(paper, hyperliquid, vmaster)
    alerts.extend(check_positions(marks, previous.get("last_marks") or {}))
    feed_alerts, health = check_feeds(scanner_state=scanner_state, now=now, feed_probe=feed_probe)
    alerts.extend(feed_alerts)
    status = overall_status(alerts, kill)
    report = {
        "updated_at_utc": iso(now),
        "paper_trading_only": True,
        "source": "0-token Night Watch",
        "status": status,
        "kill_switch_active": kill,
        "alerts": alerts,
        "alert_count": len(alerts),
        "feed_health": health,
        "daily_pnl_pct": (paper.get("daily_risk") or {}).get("daily_pnl_pct"),
        "open_positions": len(marks),
        "last_marks": marks,
        "read_only": True,
        "opens_positions": False,
        "webhook": {"attempted": False, "ok": False, "reason": "not_critical_or_disabled"},
    }
    if ping_webhook and status == "CRITICAL":
        report["webhook"] = ping_critical_webhook(
            {
                "event": "night_watch_critical",
                "status": status,
                "kill_switch_active": kill,
                "alerts": alerts,
                "updated_at_utc": report["updated_at_utc"],
            },
            url=webhook_url,
        )
    return report


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="0-token Night Watch watchdog")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-probe", action="store_true")
    parser.add_argument("--out", default=str(OUT_PATH))
    parser.add_argument("--paper", default=str(PAPER_PATH))
    parser.add_argument("--hyperliquid", default=str(HL_PATH))
    parser.add_argument("--vmaster", default=str(VMASTER_PATH))
    parser.add_argument("--state", default=str(STATE_PATH))
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    now = utc_now()
    try:
        previous = load_json(Path(args.out), {})
        report = build_watch(
            now=now,
            paper=load_json(Path(args.paper), {}),
            hyperliquid=load_json(Path(args.hyperliquid), {}),
            vmaster=load_json(Path(args.vmaster), {}),
            scanner_state=load_json(Path(args.state), {}),
            previous=previous if isinstance(previous, dict) else {},
            feed_probe=(lambda: {"hyperliquid": True, "yahoo": True}) if args.no_probe else None,
            ping_webhook=not args.dry_run,
        )
        print(
            f"Night Watch: status={report['status']} alerts={report['alert_count']} "
            f"kill={report['kill_switch_active']}"
        )
        if args.dry_run:
            return 0
        dump_json(Path(args.out), report)
        return 0
    except Exception as exc:
        print(f"Night Watch failed softly: {exc}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
