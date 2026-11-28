"""Spreads (Asya handikapi) VERI AKIMI (2026-08-31, Hakan karari).

fetch_odds bulk cekimi artik uc market tasir (BULK_MARKETS): piyasanin
gol-farki dagilimi arastirma defteri olarak birikir. Buradaki testler uc
seyi kilitler: (1) parse dali dogru sonuc adiyla yazar, (2) point'siz /
taraf cozulemeyen outcome SESSIZCE duser ama h2h/totals bozulmaz,
(3) karar akisina yapisal kapalilik — value._canonical_outcomes spreads'i
TANIMAZ, yani konsensus kurulamaz ve deger/kupon yolu acilamaz.
Resmi mock noktasi http_client.get (I-06).
"""

import json
from datetime import datetime, timedelta, timezone

from odds_sim import odds_api, value

NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)


class _Resp:
    def __init__(self, payload, status=200, kalan="19700"):
        self.status_code = status
        self.content = json.dumps(payload).encode("utf-8")
        self.headers = {"x-requests-remaining": kalan,
                        "x-requests-used": "300", "date": "d"}


def _bulk_olay():
    ko = (NOW + timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [{
        "id": "ev-sp-1", "commence_time": ko,
        "home_team": "Ev Takimi", "away_team": "Dep Takimi",
        "bookmakers": [
            {"key": "pinnacle", "markets": [
                {"key": "h2h", "outcomes": [
                    {"name": "Ev Takimi", "price": 2.10},
                    {"name": "Draw", "price": 3.40},
                    {"name": "Dep Takimi", "price": 3.60}]},
                {"key": "totals", "outcomes": [
                    {"name": "Over", "point": 2.5, "price": 1.90},
                    {"name": "Under", "point": 2.5, "price": 1.95}]},
                {"key": "spreads", "outcomes": [
                    {"name": "Ev Takimi", "point": -1.25, "price": 2.15},
                    {"name": "Dep Takimi", "point": 1.25, "price": 1.81}]}]},
            {"key": "onexbet", "markets": [
                {"key": "spreads", "outcomes": [
                    # point'siz outcome: cizgisiz handikap yazilamaz -> duser
                    {"name": "Ev Takimi", "price": 2.49},
                    # taraf cozulemeyen ad (saglayici bozuklugu) -> duser
                    {"name": "Bilinmeyen FC", "point": -1.5, "price": 1.63},
                    {"name": "Dep Takimi", "point": 1.5, "price": 1.63}]}]},
        ]}]


def _cek(conn, monkeypatch):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")
    params_kaydi = []

    def sahte_get(url, **kw):
        params_kaydi.append(kw.get("params", {}))
        return _Resp(_bulk_olay())

    monkeypatch.setattr(odds_api.http_client, "get", sahte_get)
    odds_api.fetch_odds(conn, ["soccer_italy_serie_a"])
    return params_kaydi


def test_fetch_odds_spreads_yazar_ve_bulk_markets_gonderir(conn, monkeypatch):
    params = _cek(conn, monkeypatch)
    assert params[0].get("markets") == odds_api.BULK_MARKETS
    assert "spreads" in odds_api.BULK_MARKETS, \
        "spreads akimi bulk'tan dusurulurse veri defteri sessizce kurur"
    rows = conn.execute(
        """SELECT bookmaker, outcome, price FROM odds
           WHERE market = 'spreads' ORDER BY bookmaker, outcome""").fetchall()
    assert [(r[0], r[1]) for r in rows] == [
        ("onexbet", "away1.5"),
        ("pinnacle", "away1.25"), ("pinnacle", "home-1.25")], \
        "cizgi sonuc adina gomulur (totals kalibi); bozuk outcome'lar dusmeli"


def test_fetch_odds_spreads_h2h_ve_totalsi_bozmaz(conn, monkeypatch):
    """Regresyon: ucuncu market eklemek mevcut iki marketin yazimini
    degistirmemeli (Draw dahil)."""
    _cek(conn, monkeypatch)
    rows = conn.execute(
        """SELECT market, outcome FROM odds
           WHERE market != 'spreads' ORDER BY market, outcome""").fetchall()
    assert rows == [("1x2", "A"), ("1x2", "D"), ("1x2", "H"),
                    ("totals", "over2.5"), ("totals", "under2.5")]


def test_spreads_karar_akisina_yapisal_kapali():
    """DATA-01 kapisi spreads'i TANIMAZ: konsensus hic kurulamaz, dolayisiyla
    deger analizi/kupon yolu bu marketten aday uretemez. Birisi
    _canonical_outcomes'a spreads eklerse bu test kirilir ve karar BILINCLI
    olmak zorunda kalir (on-kayitli sinav ilkesi)."""
    assert value._canonical_outcomes("spreads", "") is None
    assert value._canonical_outcomes("spreads", "-1.25") is None
