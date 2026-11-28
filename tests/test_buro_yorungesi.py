"""Bet365 buro yorungesi (2026-09-06, Hakan "Onerilenleri uygula").

Kilitler: AF /odds yanitinin indirgenmesi, gunluk listeleme fotografi
(ilk fotograf = acilis; baslamis mac yazilmaz; butce fikstur listesi dahil),
kapanis turu (pencere + tazelik), arsiv satirina gecikmeli esleme, havuzun
ilk/kapanis fotografi secimi, tablo kolonlari, karar akisina yapisal
kapalilik (tek tuketici benzer_oran) ve daily/fetch-closing baglantisi.
"""
from __future__ import annotations

import inspect
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from odds_sim import api_football, buro_yorungesi as by, cli, db

NOW = datetime(2026, 9, 6, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    db.init_db(c)
    yield c
    c.close()


def _damga(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _odds_oge(fid, kickoff_iso, h, x, a, over=1.85, under=1.95, buro=8,
              update="2026-09-06T07:12:00+00:00"):
    return {
        "fixture": {"id": fid, "timezone": "UTC", "date": kickoff_iso},
        "update": update,
        "bookmakers": [{"id": buro, "name": "Bet365", "bets": [
            {"id": 1, "name": "Match Winner", "values": [
                {"value": "Home", "odd": str(h)}, {"value": "Draw", "odd": str(x)},
                {"value": "Away", "odd": str(a)}]},
            {"id": 5, "name": "Goals Over/Under", "values": [
                {"value": "Over 1.5", "odd": "1.20"}, {"value": "Under 1.5", "odd": "4.00"},
                {"value": "Over 2.5", "odd": str(over)}, {"value": "Under 2.5", "odd": str(under)}]},
            {"id": 8, "name": "Both Teams Score", "values": [
                {"value": "Yes", "odd": "1.70"}, {"value": "No", "odd": "2.05"}]},
        ]}],
    }


def _fikstur_oge(fid, kickoff_iso, ev, dep, durum="NS"):
    return {"fixture": {"id": fid, "date": kickoff_iso, "status": {"short": durum}},
            "teams": {"home": {"id": fid * 10, "name": ev},
                      "away": {"id": fid * 10 + 1, "name": dep}},
            "league": {"id": 39, "season": 2026}}


class SahteAF:
    """api_football._get yerine: /fixtures ve /odds sayfalarini kayittan verir,
    istekleri sayar."""

    def __init__(self, fiksturler, sayfalar, fixture_yanit=None):
        self.fiksturler = fiksturler          # {lig_id: [fikstur ogeleri]}
        self.sayfalar = sayfalar              # {lig_id: [[odds ogeleri], ...]}
        self.fixture_yanit = fixture_yanit or {}   # {fid: [odds ogeleri]}
        self.istekler: list[tuple[str, dict]] = []

    def __call__(self, path, **params):
        self.istekler.append((path, params))
        if path == "/fixtures":
            return {"response": self.fiksturler.get(params["league"], []),
                    "paging": {"current": 1, "total": 1}, "results": 0,
                    "errors": [], "get": "fixtures", "parameters": params}
        if path == "/odds" and "fixture" in params:
            return {"response": self.fixture_yanit.get(params["fixture"], []),
                    "paging": {"current": 1, "total": 1}, "results": 0,
                    "errors": [], "get": "odds", "parameters": params}
        if path == "/odds":
            sayfalar = self.sayfalar.get(params["league"], [[]])
            sayfa = int(params.get("page", 1))
            return {"response": sayfalar[sayfa - 1] if sayfa <= len(sayfalar) else [],
                    "paging": {"current": sayfa, "total": len(sayfalar)},
                    "results": 0, "errors": [], "get": "odds", "parameters": params}
        raise AssertionError(path)


def _kur(monkeypatch, fiksturler, sayfalar, fixture_yanit=None):
    af = SahteAF(fiksturler, sayfalar, fixture_yanit)
    monkeypatch.setattr(api_football, "_get", af)
    monkeypatch.setattr(api_football, "dogrula_fikstur", lambda data, etiket: data)
    monkeypatch.setattr(by.time, "sleep", lambda s: None)
    return af


def _arsiv_mac(conn, lig, gun, ev, dep, fthg, ftag, hthg=None, htag=None):
    ftr = "H" if fthg > ftag else ("A" if ftag > fthg else "D")
    cur = conn.execute(
        "INSERT INTO matches (league, match_date, home_team, away_team, fthg, ftag, "
        "ftr, hthg, htag, status, source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (lig, gun, ev, dep, fthg, ftag, ftr, hthg, htag, "finished", "football-data.co.uk"))
    conn.commit()
    return cur.lastrowid


def _foto(conn, fid, lig, kickoff, ev, dep, snap, h, x, a, match_id=None):
    for out, p in zip(("H", "D", "A"), (h, x, a)):
        conn.execute(
            "INSERT INTO buro_yorungesi (fixture_id, league, kickoff, home_team, "
            "away_team, match_id, bookmaker, market, outcome, snapshot_at, price) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (fid, lig, kickoff, ev, dep, match_id, "bet365", "1x2", out, snap, p))
    conn.commit()


# ---------------------------------------------------------------- yanit

def test_yanit_satirlari_1x2_ve_2_5_cizgisi_baska_buro_ve_bet_atlanir():
    yanit = [
        _odds_oge(11, "2026-09-13T15:00:00+02:00", 2.10, 3.40, 3.50),
        _odds_oge(12, "2026-09-13T20:00:00+00:00", 1.50, 4.20, 6.50, buro=6),  # Bwin
        {"fixture": {"id": "bozuk"}, "bookmakers": []},
        _odds_oge(13, "bozuk-tarih", 1.9, 3.5, 4.0),
    ]
    satirlar = by.yanit_satirlari(yanit)
    assert [s["fixture_id"] for s in satirlar] == [11]
    s = satirlar[0]
    assert s["kickoff"] == "2026-09-13T13:00:00Z"          # +02:00 -> UTC
    assert s["guncelleme"] == "2026-09-06T07:12:00+00:00"
    assert s["fiyatlar"] == {("1x2", "H"): 2.10, ("1x2", "D"): 3.40, ("1x2", "A"): 3.50,
                             ("totals", "over2.5"): 1.85, ("totals", "under2.5"): 1.95}


def test_yanit_bir_fiyati_eksik_olsa_da_satir_gelir_yalniz_1_altini_atar():
    oge = _odds_oge(21, "2026-09-13T15:00:00+00:00", 2.0, 3.3, 3.6)
    oge["bookmakers"][0]["bets"][0]["values"][1]["odd"] = "0.98"   # Draw < 1.0
    (s,) = by.yanit_satirlari([oge])
    assert ("1x2", "D") not in s["fiyatlar"] and ("1x2", "H") in s["fiyatlar"]


# ---------------------------------------------------------------- cek

def test_cek_gunluk_fotograf_yazar_ilk_fotograf_acilis_kalir(conn, monkeypatch):
    ko = "2026-09-13T14:00:00+00:00"
    fiks = {39: [_fikstur_oge(11, ko, "Arsenal", "Chelsea"),
                 _fikstur_oge(12, ko, "Everton", "Fulham")]}
    sayfalar = {39: [[_odds_oge(11, ko, 2.10, 3.40, 3.50)],
                     [_odds_oge(12, ko, 1.80, 3.60, 4.40)]]}
    af = _kur(monkeypatch, fiks, sayfalar)
    b = by.cek(conn, api_limit=20, now=NOW, ligler=("E0",))
    # 1 fikstur listesi + 2 odds sayfasi
    assert b["istek"] == 3 and b["fikstur"] == 2 and b["yeni_fikstur"] == 2
    assert b["satir"] == 10 and b["kesildi"] is None
    assert [p for p, _ in af.istekler] == ["/fixtures", "/odds", "/odds"]
    assert af.istekler[1][1]["bookmaker"] == by.AF_BOOKMAKER_ID
    assert af.istekler[1][1]["season"] == 2026 and af.istekler[2][1]["page"] == 2
    satir = conn.execute(
        "SELECT league, kickoff, home_team, away_team, match_id, guncelleme, price "
        "FROM buro_yorungesi WHERE fixture_id=11 AND outcome='H'").fetchone()
    assert satir == ("E0", "2026-09-13T14:00:00Z", "Arsenal", "Chelsea", None,
                     "2026-09-06T07:12:00+00:00", 2.10)
    # ertesi gun fiyat degisti: ikinci fotograf eklenir, ilk fotograf KORUNUR
    sayfalar[39][0] = [_odds_oge(11, ko, 1.95, 3.50, 3.90)]
    b2 = by.cek(conn, api_limit=20, now=NOW + timedelta(days=1), ligler=("E0",))
    assert b2["yeni_fikstur"] == 0 and b2["fikstur"] == 2
    fotolar = conn.execute(
        "SELECT snapshot_at, price FROM buro_yorungesi WHERE fixture_id=11 "
        "AND outcome='H' ORDER BY snapshot_at").fetchall()
    assert fotolar == [("2026-09-06T09:00:00Z", 2.10), ("2026-09-07T09:00:00Z", 1.95)]
    # ayni gun ikinci kosum ayni damgayla hicbir sey eklemez (INSERT OR IGNORE)
    b3 = by.cek(conn, api_limit=20, now=NOW + timedelta(days=1), ligler=("E0",))
    assert b3["satir"] == 0


def test_cek_baslamis_mac_ve_fikstur_listesinde_olmayan_yazilmaz(conn, monkeypatch):
    gecmis = "2026-09-06T08:00:00+00:00"      # NOW 09:00'dan once basladi
    ileri = "2026-09-13T14:00:00+00:00"
    fiks = {39: [_fikstur_oge(11, gecmis, "Arsenal", "Chelsea"),
                 _fikstur_oge(12, ileri, "Everton", "Fulham")]}
    sayfalar = {39: [[_odds_oge(11, gecmis, 2.1, 3.4, 3.5),
                      _odds_oge(12, ileri, 1.8, 3.6, 4.4),
                      _odds_oge(99, ileri, 1.5, 4.0, 7.0)]]}   # 99 listede yok
    _kur(monkeypatch, fiks, sayfalar)
    b = by.cek(conn, api_limit=20, now=NOW, ligler=("E0",))
    # 11 pencere ICINDE ama baslamis (gecmis); 99 pencere icinde ve listede
    # YOK => tek gercek ariza sinifi ESLESMEDI (pencere_oncesi/ufuk_otesi degil)
    assert b["gecmis"] == 1 and b["fikstur"] == 1
    assert b["eslesmedi"] == 1
    assert b["pencere_oncesi"] == 0 and b["ufuk_otesi"] == 0
    assert conn.execute("SELECT DISTINCT fixture_id FROM buro_yorungesi").fetchall() == [(12,)]


def test_cek_butce_fikstur_listesi_dahil_sayar_ve_kesilen_ligi_bildirir(conn, monkeypatch):
    ko = "2026-09-13T14:00:00+00:00"
    fiks = {39: [_fikstur_oge(11, ko, "Arsenal", "Chelsea")],
            140: [_fikstur_oge(21, ko, "Real Madrid", "Getafe")]}
    sayfalar = {39: [[_odds_oge(11, ko, 2.1, 3.4, 3.5)]],
                140: [[_odds_oge(21, ko, 1.3, 5.0, 9.0)]]}
    af = _kur(monkeypatch, fiks, sayfalar)
    b = by.cek(conn, api_limit=2, now=NOW, ligler=("E0", "SP1"))
    assert b["istek"] == 2 and b["fikstur"] == 1 and b["kesildi"] == "SP1"
    assert len(af.istekler) == 2
    # butce 0: hic istek yok, sessiz
    af.istekler.clear()
    b0 = by.cek(conn, api_limit=0, now=NOW, ligler=("E0",))
    assert b0["istek"] == 0 and af.istekler == []


def test_cek_lig_hatasi_diger_ligi_dusurmez(conn, monkeypatch):
    ko = "2026-09-13T14:00:00+00:00"
    af = _kur(monkeypatch, {140: [_fikstur_oge(21, ko, "Real Madrid", "Getafe")]},
              {140: [[_odds_oge(21, ko, 1.3, 5.0, 9.0)]]})
    orijinal = af.__call__

    def kirik(path, **params):
        if params.get("league") == 39:
            raise api_football.ApiFootballError("HTTP 500")
        return orijinal(path, **params)
    monkeypatch.setattr(api_football, "_get", kirik)
    b = by.cek(conn, api_limit=20, now=NOW, ligler=("E0", "SP1"))
    assert "hata" in b["ligler"]["E0"] and b["ligler"]["SP1"]["fikstur"] == 1


# ---------------------------------------------------------------- kapanis

def test_kapanis_cek_pencere_icindeki_fiksture_bir_istek_tazelik_ikinciyi_engeller(conn, monkeypatch):
    yakin = _damga(NOW + timedelta(hours=2))      # pencere icinde
    uzak = _damga(NOW + timedelta(hours=5))       # disinda
    eski = _damga(NOW - timedelta(days=3))
    _foto(conn, 11, "E0", yakin, "Arsenal", "Chelsea", eski, 2.10, 3.40, 3.50)
    _foto(conn, 12, "E0", uzak, "Everton", "Fulham", eski, 1.80, 3.60, 4.40)
    af = _kur(monkeypatch, {}, {}, fixture_yanit={
        11: [_odds_oge(11, "2026-09-06T11:00:00+00:00", 2.00, 3.50, 3.70)]})
    assert by.kapanis_hedefleri(conn, NOW) == [(11, "E0")]
    kb = by.kapanis_cek(conn, api_limit=10, now=NOW)
    assert kb == {"istek": 1, "hedef": 1, "yazilan": 1, "satir": 5}
    assert af.istekler == [("/odds", {"fixture": 11, "bookmaker": 8})]
    assert conn.execute(
        "SELECT price FROM buro_yorungesi WHERE fixture_id=11 AND outcome='H' "
        "AND snapshot_at=?", (_damga(NOW),)).fetchone() == (2.00,)
    # 20 dk sonra ayni fikstur: tazelik (55 dk) engeller, istek yok
    kb2 = by.kapanis_cek(conn, api_limit=10, now=NOW + timedelta(minutes=20))
    assert kb2["hedef"] == 0 and len(af.istekler) == 1
    # 60 dk sonra yeniden hedef
    assert by.kapanis_hedefleri(conn, NOW + timedelta(minutes=60)) == [(11, "E0")]
    # baslamis mac hedef degil; 5 saatlik fikstur o an pencereye GIRER
    assert by.kapanis_hedefleri(conn, NOW + timedelta(hours=2, minutes=1)) == [(12, "E0")]


# ---------------------------------------------------------------- cozumle

def test_cozumle_baslamis_fiksturu_arsiv_satirina_esler_eslesmeyen_bekler(conn):
    ko = _damga(NOW - timedelta(days=1, hours=3))
    _foto(conn, 11, "E0", ko, "Arsenal", "Chelsea", _damga(NOW - timedelta(days=5)),
          2.1, 3.4, 3.5)
    _foto(conn, 12, "E0", ko, "Everton", "Fulham", _damga(NOW - timedelta(days=5)),
          1.8, 3.6, 4.4)
    _foto(conn, 13, "E0", _damga(NOW + timedelta(days=2)), "Leeds", "Burnley",
          _damga(NOW - timedelta(days=1)), 2.0, 3.3, 3.8)          # henuz oynanmadi
    mid = _arsiv_mac(conn, "E0", ko[:10], "Arsenal", "Chelsea", 2, 1)
    c = by.cozumle(conn, now=NOW)
    assert c == {"cozuldu": 1, "bekleyen": 1}
    assert conn.execute("SELECT DISTINCT match_id FROM buro_yorungesi WHERE fixture_id=11"
                        ).fetchall() == [(mid,)]
    assert conn.execute("SELECT DISTINCT match_id FROM buro_yorungesi WHERE fixture_id IN (12,13)"
                        ).fetchall() == [(None,)]
    # ikinci kosum idempotent, arsiv gelince bekleyen cozulur
    mid2 = _arsiv_mac(conn, "E0", ko[:10], "Everton", "Fulham", 0, 0)
    assert by.cozumle(conn, now=NOW) == {"cozuldu": 1, "bekleyen": 0}
    assert conn.execute("SELECT DISTINCT match_id FROM buro_yorungesi WHERE fixture_id=12"
                        ).fetchone() == (mid2,)


def test_cozumle_canli_odds_api_satirina_ESLEMEZ(conn):
    """Anahtar arsiv (FD) satiridir — canli odds-api satiri (source
    the-odds-api) ad evreni farkli ve xg._find_match onu bilerek dislar."""
    ko = _damga(NOW - timedelta(days=1))
    _foto(conn, 11, "E0", ko, "Arsenal", "Chelsea", _damga(NOW - timedelta(days=5)),
          2.1, 3.4, 3.5)
    conn.execute(
        "INSERT INTO matches (league, match_date, home_team, away_team, fthg, ftag, "
        "ftr, status, source) VALUES (?,?,?,?,?,?,?,?,?)",
        ("E0", ko, "Arsenal", "Chelsea", 2, 1, "H", "settled", "the-odds-api"))
    conn.commit()
    assert by.cozumle(conn, now=NOW) == {"cozuldu": 0, "bekleyen": 1}


# ---------------------------------------------------------------- havuz

def test_acilis_havuzu_ilk_fotograf_ve_3_saat_icindeki_son_fotograf(conn):
    ko_dt = NOW - timedelta(days=1)
    ko = _damga(ko_dt)
    mid = _arsiv_mac(conn, "E0", ko[:10], "Arsenal", "Chelsea", 2, 1, 1, 0)
    # acilis (T-8g) -> ara (T-4sa, pencere DISI) -> kapanis (T-1sa)
    _foto(conn, 11, "E0", ko, "Arsenal", "Chelsea", _damga(ko_dt - timedelta(days=8)),
          2.30, 3.30, 3.20, match_id=mid)
    _foto(conn, 11, "E0", ko, "Arsenal", "Chelsea", _damga(ko_dt - timedelta(hours=4)),
          2.10, 3.40, 3.50, match_id=mid)
    _foto(conn, 11, "E0", ko, "Arsenal", "Chelsea", _damga(ko_dt - timedelta(hours=1)),
          2.00, 3.50, 3.70, match_id=mid)
    # ikinci fikstur: kapanis penceresinde fotograf YOK -> kh None
    mid2 = _arsiv_mac(conn, "E0", ko[:10], "Everton", "Fulham", 0, 0)
    _foto(conn, 12, "E0", ko, "Everton", "Fulham", _damga(ko_dt - timedelta(days=6)),
          1.80, 3.60, 4.40, match_id=mid2)
    _foto(conn, 12, "E0", ko, "Everton", "Fulham", _damga(ko_dt - timedelta(hours=4)),
          1.85, 3.55, 4.20, match_id=mid2)
    # ucuncu: cozulmemis (match_id NULL) -> havuzda yok
    _foto(conn, 13, "E0", ko, "Leeds", "Burnley", _damga(ko_dt - timedelta(days=6)),
          2.0, 3.3, 3.8)
    havuz = {r[0]: r for r in by.acilis_havuzu(conn)}
    assert set(havuz) == {mid, mid2}
    r = havuz[mid]
    assert r[1:4] == (2.30, 3.30, 3.20)                 # ACILIS = ilk fotograf
    assert r[4:12] == ("E0", ko[:10], "Arsenal", "Chelsea", 2, 1, 1, 0)
    assert r[12:15] == (2.00, 3.50, 3.70)               # kapanis = <=3 sa son fotograf
    assert havuz[mid2][12:15] == (None, None, None)
    k = by.kapsam(conn, now=NOW)
    assert k["havuz"] == 2 and k["havuz_kapanisli"] == 1
    assert k["fikstur"] == 3 and k["cozulmus"] == 2 and k["bekleyen"] == 1


def test_acilis_havuzu_ilk_fotografta_uc_oran_yoksa_mac_alinmaz(conn):
    ko_dt = NOW - timedelta(days=1)
    ko = _damga(ko_dt)
    mid = _arsiv_mac(conn, "E0", ko[:10], "Arsenal", "Chelsea", 2, 1)
    conn.execute(
        "INSERT INTO buro_yorungesi (fixture_id, league, kickoff, home_team, away_team, "
        "match_id, bookmaker, market, outcome, snapshot_at, price) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (11, "E0", ko, "Arsenal", "Chelsea", mid, "bet365", "1x2", "H",
         _damga(ko_dt - timedelta(days=8)), 2.3))
    conn.commit()
    assert by.acilis_havuzu(conn) == []


# ---------------------------------------------------------------- yapisal kilitler

def test_tablo_kolonlari_kilidi(conn):
    kolonlar = tuple(r[1] for r in conn.execute("PRAGMA table_info(buro_yorungesi)"))
    assert kolonlar == by.TABLO_KOLONLARI
    # ayni damga iki kez yazilamaz
    conn.execute(
        "INSERT INTO buro_yorungesi (fixture_id, league, kickoff, home_team, away_team, "
        "bookmaker, market, outcome, snapshot_at, price) VALUES (1,'E0','k','a','b','bet365','1x2','H','s',2.0)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO buro_yorungesi (fixture_id, league, kickoff, home_team, away_team, "
            "bookmaker, market, outcome, snapshot_at, price) VALUES (1,'E0','k','a','b','bet365','1x2','H','s',2.1)")


def test_ligler_panel_ligleri_ile_af_kimligi_kesisimi():
    from odds_sim import value
    assert by.LIGLER == tuple(lg for lg in value.PANEL_LEAGUES
                              if lg in api_football.PROBE_LEAGUE_IDS)
    assert "E0" in by.LIGLER and "D1" in by.LIGLER


def test_buro_yorungesi_karar_akisina_kapali():
    """Tabloyu yalniz buro_yorungesi.py okur; tuketici benzer_oran (Oran
    Arama Bet365 'acilis' turu, gosterim), tetikleyici cli, sema db.
    Karar akisi modulleri adi bile anmaz — yeni okuyucu bu testi ve
    gerekcesini degistirmek zorunda."""
    kok = Path(__file__).parents[1] / "odds_sim"
    metin = {p.name: p.read_text(encoding="utf-8") for p in kok.glob("*.py")}
    anan = sorted(ad for ad, t in metin.items() if "buro_yorungesi" in t)
    assert anan == ["benzer_oran.py", "buro_yorungesi.py", "cli.py", "db.py"], anan
    okuyan = sorted(ad for ad, t in metin.items() if "FROM buro_yorungesi" in t)
    assert okuyan == ["buro_yorungesi.py"], okuyan
    for karar in ("value.py", "coupon.py", "settle.py", "monitor.py", "panel.py",
                  "butce.py", "predict.py", "roi.py", "model.py", "backtest.py",
                  "odds_api.py", "esikler.py"):
        assert "buro_yorungesi" not in metin.get(karar, ""), karar


def test_cek_ozeti_lig_hatasi_ve_butce_satiri():
    """daily.log tek deseni: toplam satiri + lig basina HATA satiri (toplamdan
    gorunmeyen dusme) + butce kesintisi; hatasiz kosumda tek satir."""
    b = {"istek": 26, "fikstur": 67, "yeni_fikstur": 67, "satir": 335, "gecmis": 23,
         "pencere_oncesi": 70, "ufuk_otesi": 0, "eslesmedi": 0,
         "kesildi": None, "cozum": {"cozuldu": 0, "bekleyen": 0},
         "ligler": {"E0": {"fikstur": 18, "satir": 90, "sayfa": 4},
                    "SP1": {"hata": "API-Football HTTP 500", "fikstur": 0, "satir": 0, "sayfa": 0}}}
    s = by.cek_ozeti(b)
    assert s[0].startswith("  Bet365 yorungesi: 26 istek, 67 fikstur fotografi (67 yeni), 335 satir")
    assert "gecmis atlanan 23, pencere oncesi 70, ufuk otesi 0" in s[0]
    assert "cozum 0 / bekleyen 0" in s[0]
    assert s[1] == "  Bet365 yorungesi SP1 HATA: API-Football HTTP 500"
    assert len(s) == 2
    b["kesildi"] = "D1"
    assert by.cek_ozeti(b)[-1] == "  Bet365 yorungesi BUTCE KESTI: D1 ve sonrasi atlandi"
    b["kesildi"] = None
    b["ligler"] = {"E0": {"fikstur": 18, "satir": 90, "sayfa": 4}}
    assert len(by.cek_ozeti(b)) == 1


def test_cek_ozeti_eslesmedi_AYRI_satirda_basilir():
    """(2026-09-08, Hakan "adsizi uce bol".) Gercek ariza sinifi toplam
    satirinda DEGIL kendi satirinda basilir — 08 Eyl olcumunde `adsiz` 70'ti
    ve hepsi zararsiz gecmis mactan geliyordu; tek bir ESLESMEDI o yigin
    icinde gorunmez kalirdi. Sifirken satir HIC yazilmaz (gurultu yok)."""
    b = {"istek": 24, "fikstur": 86, "yeni_fikstur": 13, "satir": 430,
         "gecmis": 0, "pencere_oncesi": 70, "ufuk_otesi": 0, "eslesmedi": 0,
         "kesildi": None, "cozum": {"cozuldu": 4, "bekleyen": 2}, "ligler": {}}
    assert len(by.cek_ozeti(b)) == 1
    b["eslesmedi"] = 2
    s = by.cek_ozeti(b)
    assert len(s) == 2
    assert s[1].startswith("  Bet365 yorungesi ESLESMEDI: 2 fikstur")
    assert "ad koprusu DEGIL" in s[1]


def test_adsiz_sinifi_uc_sinif_ve_pencere_sinirlari_KAPSAYICI():
    """Sinir gunleri pencerenin ICINDE sayilir (AF `from`/`to` kapsayici):
    tam `from` gunu ve tam `to` gunu ESLESMEDI'dir, bir gun disi degil."""
    pencere = ("2026-09-08", "2026-09-24")
    assert by.adsiz_sinifi("2026-09-07T19:30:00Z", pencere) == "pencere_oncesi"
    assert by.adsiz_sinifi("2026-09-08T00:00:00Z", pencere) == "eslesmedi"
    assert by.adsiz_sinifi("2026-09-16T14:00:00Z", pencere) == "eslesmedi"
    assert by.adsiz_sinifi("2026-09-24T23:59:59Z", pencere) == "eslesmedi"
    assert by.adsiz_sinifi("2026-09-25T00:00:00Z", pencere) == "ufuk_otesi"


def test_cek_adsiz_uc_sinifa_ayrilir(conn, monkeypatch):
    """Ayni kosumda ucu birden: gecmis mac (AF'nin geriye donuk penceresi),
    ufkun otesi ve pencere ici eslesmeyen — eskiden ucu de tek `adsiz`di."""
    ileri = "2026-09-13T14:00:00+00:00"          # NOW 09-06 → pencere ici
    onceki = "2026-09-01T14:00:00+00:00"         # bugunden ONCE
    uzak = "2026-10-05T14:00:00+00:00"           # 09-22 ufkunun OTESI
    fiks = {39: [_fikstur_oge(11, ileri, "Arsenal", "Chelsea")]}
    sayfalar = {39: [[_odds_oge(11, ileri, 2.1, 3.4, 3.5),
                      _odds_oge(51, onceki, 2.0, 3.3, 3.8),
                      _odds_oge(52, uzak, 1.9, 3.5, 4.0),
                      _odds_oge(53, ileri, 1.7, 3.9, 4.6)]]}
    _kur(monkeypatch, fiks, sayfalar)
    b = by.cek(conn, api_limit=20, now=NOW, ligler=("E0",))
    assert b["pencere_oncesi"] == 1 and b["ufuk_otesi"] == 1 and b["eslesmedi"] == 1
    assert b["fikstur"] == 1
    assert conn.execute("SELECT DISTINCT fixture_id FROM buro_yorungesi").fetchall() == [(11,)]


def test_pencere_TEK_kaynak_fikstur_istegi_ile_siniflandirma_ayrisamaz():
    """`_fiksturler`in istedigi from/to ile `cek`in siniflandirmada kullandigi
    sinirlar AYNI fonksiyondan gelir. Ikisi ayri yazilsaydi UFUK_GUN
    degistiginde siniflandirma sessizce kayardi (`SEZON_BASLANGIC_AYI`
    dersi: "ay ikinci kez yazilmaz")."""
    kaynak = inspect.getsource(by._fiksturler)
    assert "_pencere(now)" in kaynak
    # docstring UFUK_GUN'u ANLATABILIR; yasak olan sinirin yeniden HESAPLANMASI
    assert "timedelta(days=UFUK_GUN)" not in kaynak, "pencere ikinci kez yazilmis"
    assert 'strftime("%Y-%m-%d")' not in kaynak, "pencere ikinci kez yazilmis"
    assert "_pencere(now)" in inspect.getsource(by.cek)
    now = datetime(2026, 9, 8, 6, 0, tzinfo=timezone.utc)
    assert by._pencere(now) == ("2026-09-08", "2026-09-24")
    assert by._pencere(now)[1] == (now + timedelta(days=by.UFUK_GUN)).strftime("%Y-%m-%d")


def test_daily_ve_fetch_closing_baglantisi():
    """daily listeleme fotografini (cek), fetch-closing kapanis turunu
    (kapanis_cek) cagirir; ikisi de try/except icinde (kirilma rutini
    dusurmez) ve AF anahtari yoksa butce 0."""
    daily = inspect.getsource(cli.cmd_daily)
    assert "buro_yorungesi.cek(" in daily
    assert "api_limit=80 if api_football.has_key() else 0" in daily
    assert "buro_yorungesi.cek_ozeti(b)" in daily          # lig HATA satirlari daily.log'a
    closing = inspect.getsource(cli.cmd_fetch_closing)
    assert "buro_yorungesi.kapanis_cek(" in closing
    assert "api_limit=40 if api_football.has_key() else 0" in closing
    assert "Bet365 kapanisi HATA" in closing
    for kaynak, cagri in ((daily, "buro_yorungesi.cek("),
                          (closing, "buro_yorungesi.kapanis_cek(")):
        i = kaynak.index(cagri)
        assert "try:" in kaynak[max(0, i - 200):i] and "except Exception" in kaynak[i:i + 900]
