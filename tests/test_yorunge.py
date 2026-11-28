"""Oran yorungesi (2026-09-04, Hakan karari: "2'yi uygula, konsensus
yorungesini kur").

Kilitlenenler: (1) her bulk cekim oran_yorungesi'ne KONSENSUS fotografi
birakir (buro sayisi, ortalama, pinnacle); (2) yorunge turu ham buro satiri
YAZMAZ; (3) kadans damgasi `now`dan ve istekten ONCE yazilir, 24h ufku ve
kota tabani hedefi keser; (4) UNIQUE ayni fotografi iki kez yazdirmaz;
(5) yapisal kapalilik: tabloyu odds_api/db disinda hicbir modul okumaz.
Resmi mock noktasi http_client.get (I-06).
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from odds_sim import db, odds_api

NOW = datetime(2099, 1, 1, 12, 0, tzinfo=timezone.utc)
_SPORT = {v: k for k, v in odds_api.SPORT_KEYS.items()}


class _Resp:
    def __init__(self, payload, status=200, kalan="19700"):
        self.status_code = status
        self.content = json.dumps(payload).encode("utf-8")
        self.headers = {"x-requests-remaining": kalan,
                        "x-requests-used": "300", "date": "d"}


def _olay(ev_id="yo-1", saat=6):
    ko = (NOW + timedelta(hours=saat)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return [{
        "id": ev_id, "commence_time": ko,
        "home_team": "Ev Takimi", "away_team": "Dep Takimi",
        "bookmakers": [
            {"key": "pinnacle", "markets": [
                {"key": "h2h", "outcomes": [
                    {"name": "Ev Takimi", "price": 2.10},
                    {"name": "Draw", "price": 3.40},
                    {"name": "Dep Takimi", "price": 3.60}]},
                {"key": "totals", "outcomes": [
                    {"name": "Over", "point": 2.5, "price": 1.90},
                    {"name": "Under", "point": 2.5, "price": 1.95}]}]},
            {"key": "onexbet", "markets": [
                {"key": "h2h", "outcomes": [
                    {"name": "Ev Takimi", "price": 2.20},
                    {"name": "Draw", "price": 3.30},
                    {"name": "Dep Takimi", "price": 3.50}]}]},
        ]}]


def _sahte(monkeypatch, istekler=None):
    monkeypatch.setenv("ODDS_API_KEY", "test-anahtar")

    def sahte_get(url, **kw):
        if istekler is not None:
            istekler.append(url)
        return _Resp(_olay())

    monkeypatch.setattr(odds_api.http_client, "get", sahte_get)


def _mac(conn, league, saat, ext):
    ko = (NOW + timedelta(hours=saat)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO matches (league, match_date, home_team, away_team, status, "
        "source, external_id) VALUES (?,?,?,?,?,?,?)",
        (league, ko, "Ev Takimi", "Dep Takimi", "scheduled", "the-odds-api", ext))
    conn.commit()


def _foto(conn):
    return conn.execute(
        "SELECT market, outcome, kaynak, n_buro, ort_fiyat, pin_fiyat "
        "FROM oran_yorungesi ORDER BY market, outcome").fetchall()


def test_fetch_odds_konsensus_fotografi_birakir(conn, monkeypatch):
    _sahte(monkeypatch)
    n = odds_api.fetch_odds(conn, [_SPORT["I1"]])
    foto = _foto(conn)
    assert n == 5 and len(foto) == 5
    h = next(f for f in foto if f[0] == "1x2" and f[1] == "H")
    # iki buro: (2.10 + 2.20) / 2, pinnacle 2.10, kaynak varsayilan 'bulk'
    assert h[2] == "bulk" and h[3] == 2 and h[4] == 2.15 and h[5] == 2.10
    over = next(f for f in foto if f[0] == "totals" and f[1] == "over2.5")
    assert over[3] == 1 and over[4] == 1.90 and over[5] == 1.90
    # ham satirlar da yazildi (varsayilan davranis DEGISMEDI)
    assert conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0] == 8


def test_yorunge_ham_yazmaz_yalniz_konsensus(conn, monkeypatch):
    _sahte(monkeypatch)
    n = odds_api.fetch_odds(conn, [_SPORT["I1"]], ham_yaz=False, kaynak="yorunge")
    assert n == 5
    assert conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0] == 0
    assert {f[2] for f in _foto(conn)} == {"yorunge"}


def test_yorunge_turu_kadans_ufuk_ve_damga(conn, monkeypatch):
    istekler = []
    _sahte(monkeypatch, istekler)
    _mac(conn, "I1", 6, "yo-1")       # 24h icinde -> hedef
    _mac(conn, "SP1", 30, "yo-2")     # ufuk disi -> hedef degil
    _mac(conn, "T1", 6, "yo-3")       # lig listede degil -> hedef degil
    n = odds_api.yorunge_turu(conn, ["I1", "SP1"], now=NOW)
    assert len(istekler) == 1 and "soccer_italy_serie_a" in istekler[0]
    assert n == 5
    assert db.get_meta(conn, "yorunge_son") == "2099-01-01T12:00:00Z", \
        "damga now'DAN yazilmali (duvar saatinden degil)"
    assert conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0] == 0, \
        "yorunge turu ham buro satiri yazmaz"
    # kadans: 30 dk sonra sessiz 0, 2 saat sonra yeniden ceker
    assert odds_api.yorunge_turu(conn, ["I1", "SP1"],
                                 now=NOW + timedelta(minutes=30)) == 0
    assert len(istekler) == 1
    odds_api.yorunge_turu(conn, ["I1", "SP1"], now=NOW + timedelta(hours=2, minutes=1))
    assert len(istekler) == 2


def test_yorunge_turu_kota_tabani_ve_hedefsiz_tur(conn, monkeypatch):
    istekler = []
    _sahte(monkeypatch, istekler)
    _mac(conn, "I1", 6, "yo-1")
    db.set_meta(conn, "odds_api_remaining", str(odds_api.KORNER_KOTA_TABANI - 1))
    conn.commit()
    assert odds_api.yorunge_turu(conn, ["I1"], now=NOW) == 0
    assert istekler == [] and db.get_meta(conn, "yorunge_son") is None, \
        "kota tabaninin altinda istek de damga da yok"
    db.set_meta(conn, "odds_api_remaining", "5000")
    conn.commit()
    # hedefsiz tur damga yazar (log supurulmesin) ama istek atmaz
    assert odds_api.yorunge_turu(conn, ["SP1"], now=NOW) == 0
    assert istekler == [] and db.get_meta(conn, "yorunge_son") == "2099-01-01T12:00:00Z"


def test_yorunge_tablosu_semada_ve_ayni_an_iki_kez_yazilmaz(conn, monkeypatch):
    sekil = db.expected_shape()
    assert {"match_id", "market", "outcome", "snapshot_at", "kaynak",
            "n_buro", "ort_fiyat", "pin_fiyat"} <= sekil["oran_yorungesi"]
    _sahte(monkeypatch)
    odds_api.fetch_odds(conn, [_SPORT["I1"]])
    mid = conn.execute("SELECT match_id FROM oran_yorungesi LIMIT 1").fetchone()[0]
    an = conn.execute("SELECT snapshot_at FROM oran_yorungesi LIMIT 1").fetchone()[0]
    n = odds_api._konsensus_yaz(conn, mid, {("1x2", "H"): {"pinnacle": 2.0}}, an, "bulk")
    assert n == 0 and conn.execute(
        "SELECT COUNT(*) FROM oran_yorungesi").fetchone()[0] == 5


def test_yorunge_karar_akisina_kapali():
    """Tabloyu odds_api (yazar) ve db (sema) disinda KARAR AKISININ hicbir
    modulu okumaz — deger/kupon/settle/monitor/panel yolu yapisal olarak
    kapali. TEK OKUYUCU (2026-09-06, Hakan "acilis/kapanis arsivi"):
    benzer_oran — Oran Arama'nin 'ilk gorus' / 'kapanis' GOSTERIM havuzu;
    kendi docstring'i kupon akisina giris yolunun olmadigini soyler ve
    kopyalama simulasyonu 5/5 negatiftir (deger iddiasi yok). Izin listesi
    BILINCLI olarak tek isimdir; yeni bir okuyucu bu testi ve gerekcesini
    degistirmek zorunda."""
    kok = Path(__file__).parents[1] / "odds_sim"
    metin = {p.name: p.read_text(encoding="utf-8") for p in kok.glob("*.py")}
    anan = sorted(ad for ad, t in metin.items() if "oran_yorungesi" in t)
    # cli yalniz turu TETIKLER (yorunge_turu), tabloya dokunmaz
    assert anan == ["benzer_oran.py", "cli.py", "db.py", "odds_api.py"], anan
    okuyan = sorted(ad for ad, t in metin.items() if "FROM oran_yorungesi" in t)
    assert okuyan == ["benzer_oran.py"], okuyan
    # Karar akisi kapali kalir: bu moduller adi bile anmaz.
    for karar in ("value.py", "coupon.py", "settle.py", "monitor.py", "panel.py",
                  "butce.py", "predict.py", "roi.py", "model.py", "backtest.py"):
        assert "oran_yorungesi" not in metin.get(karar, ""), karar
