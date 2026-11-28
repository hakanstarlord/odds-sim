"""fetch-closing hedefleme mantiginin testleri."""

from datetime import datetime, timedelta, timezone

from conftest import stamp_odds

from odds_sim import db
from odds_sim.coupon import save_coupon
from odds_sim.odds_api import closing_targets

NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)


def _match(conn, league, hours_ahead):
    md = (NOW + timedelta(hours=hours_ahead)).strftime("%Y-%m-%dT%H:%MZ")
    return db.upsert_match(conn, league=league, match_date=md,
                           home_team=f"H-{league}-{hours_ahead}",
                           away_team=f"A-{league}-{hours_ahead}",
                           status="scheduled", source="test")


def _leg(mid):
    return [{"match_id": mid, "market": "1x2", "outcome": "H",
             "price": 1.80, "p_est": 0.60}]


def test_closing_targets_selects_only_imminent_uncovered(conn):
    """Pencere + tazelik suzgecleri: yakin ve taze-cekimsiz mac hedeflenir.

    KUPON SARTI YOK (2026-08-31): kuponsuz T1 maci da hedeftir — kuponsuz
    macin kapanisi eskiden deftere hic girmiyordu ve fiyat efemer oldugu
    icin her gun kalici kayipti. Mutasyon kilidi: kupon JOIN'i geri
    konursa T1 listeden duser ve bu test kirilir."""
    m_soon = _match(conn, "E0", 2)       # acik kupon + 2 saat sonra -> hedef
    m_far = _match(conn, "SP1", 10)      # 10 saat sonra: pencere disi
    m_fresh = _match(conn, "I1", 2)      # yakin ama 30 dk once cekim var
    _match(conn, "T1", 2)                # kuponu yok — YINE DE hedef

    for mid in (m_soon, m_far, m_fresh):
        legs = _leg(mid)
        stamp_odds(conn, legs)  # damga su anin cekimi: 2099'lu NOW'a gore
        save_coupon(conn, "single", legs, 1.80, 0.60, 0.08, source="test")
        # bayattir, closing_targets hedeflemesini degistirmez
    db.insert_odds(conn, m_fresh, "b1", "1x2", "H", 1.85,
                   (NOW - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    conn.commit()

    assert sorted(closing_targets(conn, window_hours=3, min_gap_minutes=90,
                                  now=NOW)) == ["E0", "T1"]


def test_closing_targets_stale_fetch_retriggers(conn):
    # eski (3 saat onceki) cekim taze sayilmaz -> lig yeniden hedeflenir
    mid = _match(conn, "E0", 1)
    legs = _leg(mid)
    stamp_odds(conn, legs)
    save_coupon(conn, "single", legs, 1.80, 0.60, 0.08, source="test")
    db.insert_odds(conn, mid, "b1", "1x2", "H", 1.85,
                   (NOW - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    conn.commit()
    assert closing_targets(conn, now=NOW) == ["E0"]


def test_closing_targets_kuponsuz_yakin_mac_hedeflenir(conn):
    """Yeni sozlesmenin dar kaniti: hic kupon yokken yakin mac hedeftir."""
    _match(conn, "E0", 1)
    assert closing_targets(conn, now=NOW) == ["E0"]


def test_ARASTIRMA_MARKETI_kapanis_cekimini_BASTIRMAZ(conn):
    """>>> 2026-09-01 adversaryel turunda bulunan GERCEK hata.

    closing_targets'in tazelik sorgusu MARKET SUZGECSIZDI: bir maca yazilan
    HERHANGI bir satir (korner, alt_totals, spreads-disi arastirma akimlari)
    "yeterince taze cekim var" sayiliyor ve o ligin KAPANIS cekimi min_gap
    boyunca bastiriliyordu. Kapanis fiyati EFEMERDIR ve CLV kapisini besler.

    SILAHLI HALDEYDI: `korner_gunici_kesif` 2026-08-31'de fetch-closing'in
    ICINE girdi; T aninda yazdigi korner satiri T+30 ve T+60 kosumlarini
    bastiriyordu. Ayni kosum guvenliydi (closing_targets ONCE hesaplanir),
    sonrakiler DEGIL.

    Mutasyon: market suzgecini kaldir -> bu test kirilir."""
    for market in ("corners", "alt_totals"):
        conn.execute("DELETE FROM odds")
        mid = _match(conn, "E0", 2)
        # 4 saat once BULK cekim -> kapanis GEREKLI
        db.insert_odds(conn, mid, "b1", "1x2", "H", 1.85,
                       (NOW - timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        # 10 dk once ARASTIRMA satiri -> bastirmamali
        db.insert_odds(conn, mid, "b2", market, "over9.5", 1.90,
                       (NOW - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        conn.commit()
        assert closing_targets(conn, window_hours=3, min_gap_minutes=90,
                               now=NOW) == ["E0"], \
            f"'{market}' satiri kapanis cekimini BASTIRMAMALI"


def test_closing_targets_BULK_cekimi_taze_sayar(conn):
    """Capa: bulk marketlerden biri taze ise kapanis GERCEKTEN atlanir.

    Yukaridaki testin bos yere gecmedigini gosterir — suzgec 'her seyi
    gecir'e donuserse bu test kirilir."""
    for market in odds_api.BULK_DB_MARKETS:
        conn.execute("DELETE FROM odds")
        mid = _match(conn, "E0", 2)
        db.insert_odds(conn, mid, "b1", market, "H" if market == "1x2" else "over2.5",
                       1.85, (NOW - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        conn.commit()
        assert closing_targets(conn, window_hours=3, min_gap_minutes=90,
                               now=NOW) == [], f"taze '{market}' kapanisi atlatmali"


def test_BULK_DB_MARKETS_fetch_odds_ile_AYRISMAZ(conn, monkeypatch):
    """API market listesi (BULK_MARKETS) ile DB adlari (BULK_DB_MARKETS)
    AYRI uzaylardir ama AYRISAMAZ: fetch_odds'a dorduncu bir market
    eklenip BULK_DB_MARKETS guncellenmezse closing_targets o marketi
    'bulk degil' sayar ve tazelik olcusu sessizce eksilir."""
    import json

    class _R:
        def __init__(self, p):
            self.status_code = 200
            self.content = json.dumps(p).encode()
            self.headers = {"x-requests-remaining": "9", "x-requests-used": "1",
                            "date": "d"}

    monkeypatch.setenv("ODDS_API_KEY", "k")
    ev = [{"id": "x", "commence_time": (NOW + timedelta(hours=6)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"), "home_team": "Ev", "away_team": "Dep",
        "bookmakers": [{"key": "b", "markets": [
            {"key": "h2h", "outcomes": [{"name": "Ev", "price": 2.0},
                                        {"name": "Draw", "price": 3.0},
                                        {"name": "Dep", "price": 3.5}]},
            {"key": "totals", "outcomes": [{"name": "Over", "point": 2.5, "price": 1.9},
                                           {"name": "Under", "point": 2.5, "price": 1.9}]},
            {"key": "spreads", "outcomes": [{"name": "Ev", "point": -1.0, "price": 2.2},
                                            {"name": "Dep", "point": 1.0, "price": 1.7}]}]}]}]
    monkeypatch.setattr(odds_api.http_client, "get", lambda url, **kw: _R(ev))
    odds_api.fetch_odds(conn, ["soccer_italy_serie_a"])
    yazilan = {r[0] for r in conn.execute("SELECT DISTINCT market FROM odds")}
    assert yazilan == set(odds_api.BULK_DB_MARKETS), (
        f"fetch_odds {yazilan} yaziyor ama BULK_DB_MARKETS "
        f"{set(odds_api.BULK_DB_MARKETS)} — closing_targets tazelik olcusu ayrisir")


def test_closing_targets_penceresiz_bos(conn):
    """Bos donusun tek mesru sebebi artik pencere/tazelik'tir, kupon degil.

    Uzak mac (pencere disi) + taze cekimli yakin mac -> hedef yok, istek
    harcanmaz."""
    _match(conn, "SP1", 10)
    m_fresh = _match(conn, "I1", 1)
    db.insert_odds(conn, m_fresh, "b1", "1x2", "H", 1.85,
                   (NOW - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    conn.commit()
    assert closing_targets(conn, now=NOW) == []
from odds_sim import odds_api  # noqa: E402 (ust blok closing_targets'i ayri kurar)


def test_record_quota_yazar(conn):
    ok = odds_api.record_quota(conn, {"x-requests-remaining": "386",
                                      "x-requests-used": "114"})
    assert ok
    assert db.get_meta(conn, "odds_api_remaining") == "386"
    assert db.get_meta(conn, "odds_api_used") == "114"
    assert db.get_meta(conn, "odds_api_quota_at")


def test_record_quota_baslik_yoksa_yazmaz(conn):
    assert odds_api.record_quota(conn, {}) is False
    assert db.get_meta(conn, "odds_api_remaining") is None
    assert db.get_meta(conn, "odds_api_quota_at") is None


def test_record_quota_bozuk_deger_yutulur(conn):
    assert odds_api.record_quota(conn, {"x-requests-remaining": "yok"}) is False
    assert db.get_meta(conn, "odds_api_remaining") is None
    # kalan sayi dogru ama kullanilan bozuksa: kalan YAZILIR, kullanilan atlanir
    assert odds_api.record_quota(conn, {"x-requests-remaining": "12",
                                        "x-requests-used": "?"}) is True
    assert db.get_meta(conn, "odds_api_remaining") == "12"
    assert db.get_meta(conn, "odds_api_used") is None
