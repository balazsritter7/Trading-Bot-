"""Unit tests for the 0-token news + volume trade setup engine."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scanner"))
sys.path.insert(0, str(ROOT))

import trade_setups as ts  # noqa: E402

NOW = datetime(2026, 12, 28, 15, 30, tzinfo=timezone.utc)


def _news(*items):
    return {"updated_at": ts.iso(NOW), "items": list(items)}


def _item(**kwargs):
    base = {
        "id": kwargs.get("id", "n1"),
        "timestamp_utc": kwargs.get("timestamp_utc", "2026-12-28T10:00:00Z"),
        "source_handle": kwargs.get("source_handle", "@desk"),
        "category": kwargs.get("category", "macro"),
        "severity": kwargs.get("severity", "high"),
        "title_hu": kwargs.get("title_hu", ""),
        "summary_hu": kwargs.get("summary_hu", ""),
        "raw_text": kwargs.get("raw_text", ""),
        "tickers": kwargs.get("tickers", []),
        "url": kwargs.get("url", "https://example.com/news"),
    }
    base.update(kwargs)
    return base


def _spike(symbol, **kwargs):
    row = {
        "symbol": symbol,
        "asset_class": kwargs.get("asset_class", "stock"),
        "direction": kwargs.get("direction", "UP"),
        "price": kwargs.get("price", 100.0),
        "atr": kwargs.get("atr", 2.0),
        "atr_pct": kwargs.get("atr_pct", 2.0),
        "bar_return_pct": kwargs.get("bar_return_pct", 1.8),
        "vol_ratio": kwargs.get("vol_ratio", 3.0),
        "bar_time_utc": kwargs.get("bar_time_utc", "2026-12-28T14:30:00Z"),
        "pullback_entry": kwargs.get("pullback_entry"),
        "stop_loss": kwargs.get("stop_loss"),
    }
    row.update({k: v for k, v in kwargs.items() if k not in row or v is not None})
    return row


def test_long_rr_math():
    levels = ts.compute_levels(close=100.0, atr=2.0, direction="LONG")
    assert levels["entry"] == 100.0  # immediate close entry
    assert levels["stop_loss"] == 97.0  # 100 - 1.5*2
    assert levels["tp1"] == 106.0  # 100 + 3.0*2  -> 1:2 RR
    assert levels["tp2"] == 109.0  # 100 + 4.5*2  -> 1:3 RR
    risk = levels["entry"] - levels["stop_loss"]
    assert pytest.approx((levels["tp1"] - levels["entry"]) / risk) == 2.0
    assert pytest.approx((levels["tp2"] - levels["entry"]) / risk) == 3.0
    assert levels["risk_pct"] > 0
    assert "stop" in levels["invalidation_note_hu"]
    assert "azonnal aktív" in levels["invalidation_note_hu"]


def test_short_rr_math():
    levels = ts.compute_levels(close=100.0, atr=2.0, direction="SHORT")
    assert levels["entry"] == 100.0
    assert levels["stop_loss"] == 103.0
    assert levels["tp1"] == 94.0
    assert levels["tp2"] == 91.0
    risk = levels["stop_loss"] - levels["entry"]
    assert pytest.approx((levels["entry"] - levels["tp1"]) / risk) == 2.0
    assert pytest.approx((levels["entry"] - levels["tp2"]) / risk) == 3.0


def test_infer_atr_from_scanner_levels():
    atr = ts.infer_atr({"entry": 100.0, "stop_loss": 97.0, "price": 100.0})
    assert atr == pytest.approx(2.0)
    legacy = ts.infer_atr({"pullback_entry": 99.0, "stop_loss": 96.0, "price": 100.0})
    assert legacy == pytest.approx(2.0)


def test_oil_theme_matches_uso():
    news = ts.recent_news(
        _news(
            _item(
                title_hu="Irán újranyitja a Hormuzi-szorost",
                raw_text="STRAIT OF HORMUZ WILL BE REOPENED",
                tickers=["OIL", "BTC"],
            )
        ),
        NOW,
    )
    match = ts.match_catalyst("USO", "stock", news)
    assert match is not None
    assert match["match"] in {"alias:oil", "theme:oil"}
    assert ts.match_catalyst("XOM", "stock", news) is not None
    assert ts.match_catalyst("AAPL", "stock", news) is None


def test_gold_silver_safe_haven_matching():
    news = ts.recent_news(
        _news(
            _item(
                title_hu="Háborús kockázat miatt menedéket keresnek az aranyban és az ezüstben",
                raw_text="War fears lift gold and silver as safe-haven demand jumps",
                tickers=[],
            )
        ),
        NOW,
    )
    assert ts.match_catalyst("GLD", "stock", news)["match"] == "theme:gold"
    assert ts.match_catalyst("PAXG", "crypto", news)["match"] == "theme:gold"
    assert ts.match_catalyst("SLV", "stock", news)["match"] == "theme:silver"
    assert ts.match_catalyst("GDX", "stock", news) is not None


def test_crypto_ticker_and_hack_matching():
    news = ts.recent_news(
        _news(
            _item(
                title_hu="Hack: Coinbase confirms exploit",
                raw_text="Coinbase confirms $80 million hack",
                tickers=["BTC", "COIN"],
                category="hack",
            )
        ),
        NOW,
    )
    assert ts.match_catalyst("BTC", "crypto", news) is not None
    assert ts.match_catalyst("ETH", "crypto", news)["match"] == "theme:crypto"
    assert ts.match_catalyst("USO", "stock", news) is None


def test_stale_news_is_ignored():
    news = ts.recent_news(
        _news(
            _item(
                timestamp_utc="2026-12-27T20:00:00Z",
                title_hu="Old oil headline",
                raw_text="OPEC cuts oil output",
                tickers=["OIL"],
            )
        ),
        NOW,
    )
    assert news == []
    assert ts.match_catalyst("USO", "stock", news) is None


def test_catalyst_setup_from_spike_and_news():
    state = {
        "last_scan": {
            "spikes": [
                _spike("USO", direction="DOWN", price=134.55, atr=1.3, bar_return_pct=-1.45, asset_class="stock")
            ]
        },
        "alerts": {},
    }
    news = _news(
        _item(
            title_hu="Hormuzi-szoros és olaj",
            raw_text="Iran Hormuz oil talks",
            tickers=["OIL"],
        )
    )
    book = ts.run_engine(state=state, news=news, previous={}, now=NOW, fetch_prices=False)
    assert book["setups"]
    setup = book["setups"][0]
    assert setup["symbol"] == "USO"
    assert setup["kind"] == "catalyst"
    assert setup["direction"] == "SHORT"
    assert setup["asset_badge"] == "oil"
    assert setup["tp2"] < setup["tp1"] < setup["entry"] < setup["stop_loss"]
    assert book["summary"]["catalyst_count"] == 1
    assert book["paper_trading_only"] is True


def test_setup_copies_regime_grade_fields():
    spike = _spike("NVDA", price=100.0, atr=2.0, direction="UP")
    spike.update(
        {
            "grade": "PASS",
            "daily_trend": "UP",
            "h4_trend": "UP",
            "in_mid_range": False,
            "grade_reasons": ["Daily: UP", "4H: UP"],
            "regime": "ALIGNED",
        }
    )
    setup = ts.build_setup(spike, [], NOW)
    assert setup["grade"] == "PASS"
    assert setup["daily_trend"] == "UP"
    assert setup["h4_trend"] == "UP"
    assert setup["in_mid_range"] is False
    assert setup["regime"] == "ALIGNED"


def test_volume_only_when_no_headline():
    state = {"last_scan": {"spikes": [_spike("AAPL", price=200.0, atr=2.0)]}, "alerts": {}}
    book = ts.run_engine(state=state, news=_news(), previous={}, now=NOW, fetch_prices=False)
    assert book["setups"][0]["kind"] == "volume_only"
    assert book["setups"][0]["catalyst"] is None


def test_new_setup_enters_immediately_at_signal_close():
    setup = ts.build_setup(_spike("NVDA", price=100.0, atr=2.0, direction="UP"), [], NOW)
    assert setup["status"] == "ACTIVE"
    assert setup["entry"] == 100.0
    assert setup["fill_price"] == 100.0
    assert setup["entered_at_utc"] == ts.iso(NOW)
    assert setup["filled_at_utc"] == ts.iso(NOW)
    assert setup["stop_loss"] == 97.0
    assert setup["tp1"] == 106.0
    assert setup["tp2"] == 109.0
    still = ts.update_setup_lifecycle(setup, 100.0, NOW + timedelta(minutes=15))
    assert still["status"] == "ACTIVE"


def test_legacy_waiting_entry_still_fills_on_pullback():
    setup = {
        "symbol": "NVDA",
        "direction": "LONG",
        "status": "WAITING_ENTRY",
        "created_at_utc": ts.iso(NOW),
        "expires_at_utc": ts.iso(NOW + timedelta(hours=48)),
        "entry": 99.0,
        "stop_loss": 96.0,
        "tp1": 105.0,
        "tp2": 108.0,
        "current_price": 100.0,
    }
    still = ts.update_setup_lifecycle(setup, 100.0, NOW + timedelta(minutes=15))
    assert still["status"] == "WAITING_ENTRY"
    filled = ts.update_setup_lifecycle(still, 98.9, NOW + timedelta(minutes=30))
    assert filled["status"] == "ACTIVE"
    assert filled["fill_price"] == 99.0


def test_short_setup_enters_immediately():
    setup = ts.build_setup(_spike("TSLA", price=100.0, atr=2.0, direction="DOWN", bar_return_pct=-2.0), [], NOW)
    assert setup["direction"] == "SHORT"
    assert setup["status"] == "ACTIVE"
    assert setup["entry"] == 100.0
    assert setup["entered_at_utc"] == ts.iso(NOW)


def test_active_hits_tp1_tp2_and_stop():
    active = ts.build_setup(_spike("AMD", price=100.0, atr=2.0), [], NOW)
    assert active["status"] == "ACTIVE"

    tp1 = ts.update_setup_lifecycle(dict(active), 106.0, NOW + timedelta(hours=1))
    assert tp1["status"] == "TP1_HIT"
    assert tp1["realized_r"] == 2.0

    tp2 = ts.update_setup_lifecycle(dict(active), 109.0, NOW + timedelta(hours=1))
    assert tp2["status"] == "TP2_HIT"
    assert tp2["realized_r"] == 3.0

    stopped = ts.update_setup_lifecycle(dict(active), 97.0, NOW + timedelta(hours=1))
    assert stopped["status"] == "STOPPED"
    assert stopped["realized_r"] == -1.0

    short_active = ts.build_setup(_spike("USO", price=100.0, atr=2.0, direction="DOWN", bar_return_pct=-2), [], NOW)
    short_tp2 = ts.update_setup_lifecycle(short_active, 91.0, NOW + timedelta(hours=2))
    assert short_tp2["status"] == "TP2_HIT"
    short_stop = ts.update_setup_lifecycle(short_active, 103.0, NOW + timedelta(hours=2))
    assert short_stop["status"] == "STOPPED"


def test_legacy_waiting_entry_expires_after_48h():
    setup = {
        "symbol": "MSFT",
        "direction": "LONG",
        "status": "WAITING_ENTRY",
        "created_at_utc": ts.iso(NOW),
        "expires_at_utc": ts.iso(NOW + timedelta(hours=48)),
        "entry": 99.0,
        "stop_loss": 96.0,
        "tp1": 105.0,
        "tp2": 108.0,
        "current_price": 100.5,
    }
    later = NOW + timedelta(hours=48, minutes=1)
    expired = ts.update_setup_lifecycle(setup, 100.5, later)
    assert expired["status"] == "EXPIRED"
    assert expired["realized_r"] == 0.0


def test_existing_open_setup_is_preserved_across_engine_runs():
    previous = {
        "setups": [
            {
                "id": "UNG-legacy",
                "symbol": "UNG",
                "asset_class": "stock",
                "direction": "SHORT",
                "kind": "volume_only",
                "status": "WAITING_ENTRY",
                "created_at_utc": ts.iso(NOW),
                "expires_at_utc": ts.iso(NOW + timedelta(hours=48)),
                "entry": 9.09934,
                "stop_loss": 9.38236,
                "tp1": 8.5333,
                "tp2": 8.25028,
                "current_price": 9.01,
            }
        ]
    }
    book = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("UNG", price=9.01, atr=0.19, direction="DOWN", bar_return_pct=-1.3)]}, "alerts": {}},
        news=_news(),
        previous=previous,
        now=NOW + timedelta(minutes=15),
        fetch_prices=False,
        live_prices={"UNG": 9.01},
    )
    ung = [row for row in book["setups"] if row["symbol"] == "UNG"]
    assert len(ung) == 1
    assert ung[0]["id"] == "UNG-legacy"
    assert ung[0]["status"] == "WAITING_ENTRY"
    assert ung[0]["entry"] == 9.09934


def test_active_setup_note_drops_legacy_wait_for_entry_copy():
    previous = {
        "setups": [
            {
                "id": "USO-legacy-active",
                "symbol": "USO",
                "asset_class": "stock",
                "direction": "SHORT",
                "kind": "catalyst",
                "status": "ACTIVE",
                "created_at_utc": ts.iso(NOW),
                "expires_at_utc": ts.iso(NOW + timedelta(hours=48)),
                "entry": 135.063,
                "fill_price": 135.063,
                "stop_loss": 137.036,
                "tp1": 131.117,
                "tp2": 129.144,
                "current_price": 135.42,
                "invalidation_note_hu": "A papírsetup érvénytelen, ha az ár a stop (137.036) fölé megy, vagy 48 órán belül nem éri el a belépőt (135.063).",
            }
        ]
    }
    book = ts.run_engine(
        state={"last_scan": {"spikes": []}, "alerts": {}},
        news=_news(),
        previous=previous,
        now=NOW + timedelta(minutes=15),
        fetch_prices=False,
        live_prices={"USO": 135.42},
    )
    note = book["setups"][0]["invalidation_note_hu"]
    assert "nem éri el a belépőt" not in note
    assert "aktív" in note
    assert book["setups"][0]["entry"] == 135.063
    assert book["setups"][0]["status"] == "ACTIVE"


def test_dedup_while_setup_open():
    first = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("USO", price=100.0, atr=2.0, direction="DOWN", bar_return_pct=-2)]}, "alerts": {}},
        news=_news(_item(title_hu="Oil spike", raw_text="crude oil OPEC", tickers=["OIL"])),
        previous={},
        now=NOW,
        fetch_prices=False,
    )
    second = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("USO", price=99.0, atr=2.1, direction="DOWN", bar_return_pct=-1.7, bar_time_utc="2026-12-28T15:30:00Z")]}, "alerts": {}},
        news=_news(_item(title_hu="Oil spike", raw_text="crude oil OPEC", tickers=["OIL"])),
        previous=first,
        now=NOW + timedelta(minutes=15),
        fetch_prices=False,
        live_prices={"USO": 99.0},
    )
    uso = [row for row in second["setups"] if row["symbol"] == "USO" and row["status"] in ts.OPEN_STATUSES]
    assert len(uso) == 1
    assert uso[0]["id"] == first["setups"][0]["id"]


def test_lifecycle_updates_from_live_prices_and_summary():
    previous = ts.run_engine(
        state={"last_scan": {"spikes": [_spike("AAPL", price=100.0, atr=2.0)]}, "alerts": {}},
        news=_news(),
        previous={},
        now=NOW,
        fetch_prices=False,
    )
    assert previous["setups"][0]["status"] == "ACTIVE"
    assert previous["setups"][0]["entry"] == 100.0
    filled = ts.run_engine(
        state={"last_scan": {"spikes": []}, "alerts": {}},
        news=_news(),
        previous=previous,
        now=NOW + timedelta(minutes=15),
        fetch_prices=False,
        live_prices={"AAPL": 101.0},
    )
    assert filled["setups"][0]["status"] == "ACTIVE"
    won = ts.run_engine(
        state={"last_scan": {"spikes": []}, "alerts": {}},
        news=_news(),
        previous=filled,
        now=NOW + timedelta(hours=2),
        fetch_prices=False,
        live_prices={"AAPL": 109.0},
    )
    assert won["setups"][0]["status"] == "TP2_HIT"
    assert won["summary"]["wins_3r"] == 1
    assert won["summary"]["net_r"] == 3.0
    assert won["summary"]["active_count"] == 0


def test_missing_and_corrupt_inputs_do_not_crash(tmp_path):
    missing = tmp_path / "missing.json"
    assert ts.load_json(missing, {"ok": True}) == {"ok": True}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert ts.load_json(bad, []) == []
    book = ts.run_engine(state=None, news=None, previous=None, now=NOW, fetch_prices=False)
    assert book["setups"] == []
    assert book["summary"]["active_count"] == 0


def test_main_writes_output_and_soft_fails(tmp_path, monkeypatch):
    state_path = tmp_path / "state.json"
    news_path = tmp_path / "news.json"
    out_path = tmp_path / "trade_setups.json"
    now = ts.utc_now()
    state_path.write_text(
        json.dumps({"last_scan": {"spikes": [_spike("GLD", price=180.0, atr=1.5)]}, "alerts": {}}),
        encoding="utf-8",
    )
    news_path.write_text(
        json.dumps(
            {
                "updated_at": ts.iso(now),
                "items": [
                    _item(
                        timestamp_utc=ts.iso(now),
                        title_hu="Arany menedékkeresés",
                        raw_text="gold safe-haven rally",
                        tickers=["GOLD"],
                    )
                ],
            }
        ),
        encoding="utf-8",
    )
    code = ts.main(
        [
            "--state",
            str(state_path),
            "--news",
            str(news_path),
            "--out",
            str(out_path),
            "--no-live-prices",
        ]
    )
    assert code == 0
    payload = json.loads(out_path.read_text(encoding="utf-8"))
    assert payload["setups"][0]["symbol"] == "GLD"
    assert payload["setups"][0]["kind"] == "catalyst"

    def boom(*_a, **_k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(ts, "run_engine", boom)
    assert ts.main(["--state", str(state_path), "--news", str(news_path), "--out", str(out_path)]) == 0


def test_catalyst_ranked_ahead_of_volume_only():
    state = {
        "last_scan": {
            "spikes": [
                _spike("AAPL", price=200.0, atr=2.0, vol_ratio=5.0),
                _spike("USO", price=100.0, atr=2.0, direction="DOWN", bar_return_pct=-2.0, vol_ratio=2.4),
            ]
        },
        "alerts": {},
    }
    news = _news(_item(title_hu="OPEC olaj", raw_text="OPEC crude oil meeting", tickers=["OIL"]))
    book = ts.run_engine(state=state, news=news, previous={}, now=NOW, fetch_prices=False)
    assert book["setups"][0]["symbol"] == "USO"
    assert book["setups"][0]["kind"] == "catalyst"
