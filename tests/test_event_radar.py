"""Event Radar: verified calendar, 7-day window, exposure plan, no invented dates."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import event_radar as er  # noqa: E402

NOW = datetime(2026, 12, 30, 18, 0, tzinfo=timezone.utc)


def test_builtin_fomc_uses_official_2027_decision_days():
    events = [row for row in er.builtin_events() if row["kind"] == "FOMC"]
    dates = [row["date"] for row in events]
    assert dates == list(er.FOMC_2027_DECISION_DAYS)
    assert all(row["unconfirmed"] is True for row in events)
    jan = next(row for row in events if row["date"] == "2027-01-27")
    # 14:00 America/New_York in January is 19:00 UTC.
    assert jan["release_at_utc"] == "2027-01-27T19:00:00Z"


def test_builtin_cpi_and_nfp_match_bls_2027_schedule():
    cpi = [row["date"] for row in er.builtin_events() if row["kind"] == "CPI" and row["date"].startswith("2027")]
    nfp = [row["date"] for row in er.builtin_events() if row["kind"] == "NFP" and row["date"].startswith("2027")]
    assert cpi[0] == "2027-01-13"
    assert "2027-12-10" in cpi
    assert nfp[0] == "2027-01-08"
    assert all(row["unconfirmed"] is False for row in er.builtin_events() if row["kind"] in {"CPI", "NFP"})


def test_next_seven_days_from_year_end_are_empty_until_january_nfp():
    radar = er.build_radar(now=NOW, fetch_public=False, paper={"open_positions": []})
    assert radar["upcoming_events"] == []
    assert radar["next_events"][0]["kind"] == "NFP"
    assert radar["next_events"][0]["date"] == "2027-01-08"
    assert radar["exposure"] == "LOW"
    assert radar["plan"] == "HOLD"
    assert radar["auto_close"] is False


def test_event_within_24h_and_open_positions_is_high_pause():
    now = datetime(2027, 1, 7, 14, 0, tzinfo=timezone.utc)  # NFP 2027-01-08 13:30 UTC
    paper = {
        "open_positions": [
            {"symbol": "HYPE", "side": "SHORT", "asset_class": "crypto", "qty": 1, "mark_px": 10},
            {"symbol": "MSTR", "side": "SHORT", "asset_class": "stock", "qty": 1, "mark_px": 10},
        ]
    }
    radar = er.build_radar(now=now, fetch_public=False, paper=paper)
    assert radar["within_24h"] is True
    assert radar["exposure"] == "HIGH"
    assert radar["plan"] == "PAUSE_NEW_ENTRIES"
    assert radar["upcoming_events"][0]["within_24h"] is True


def test_seven_day_window_with_positions_is_medium_hold():
    now = datetime(2027, 1, 4, 12, 0, tzinfo=timezone.utc)  # NFP in ~4 days
    paper = {"open_positions": [{"symbol": "BTC", "side": "LONG", "asset_class": "crypto", "qty": 1}]}
    radar = er.build_radar(now=now, fetch_public=False, paper=paper)
    assert any(row["kind"] == "NFP" for row in radar["upcoming_events"])
    assert radar["within_24h"] is False
    assert radar["exposure"] in {"MEDIUM", "HIGH"}
    assert radar["plan"] in {"HOLD", "TRIM"}
    assert radar["read_only"] is True


def test_collects_hyperliquid_and_vmaster_positions():
    positions = er.collect_open_positions(
        paper={"open_positions": [{"symbol": "PPLT", "asset_class": "stock", "side": "SHORT"}]},
        hyperliquid={"positions": {"ETH": {"qty": 1.2, "mark_px": 1500}}},
        vmaster={"broker_snapshot": {"positions": [{"symbol": "UUP", "qty": 10, "side": "Long"}]}},
    )
    books = {row["book"] for row in positions}
    assert books == {"scanner", "hyperliquid", "vmaster"}
    gold = next(row for row in positions if row["symbol"] == "PPLT")
    assert gold["bucket"] == "gold"


def test_bls_parser_reads_release_dates_without_inventing():
    html = "December 2026 | Jan. 13, 2027 | 08:30 AM Consumer Price Index"
    assert er._parse_bls_dates(html, 2027) == ["2027-01-13"]
    assert er._parse_bls_dates("no dates here", 2027) == []
