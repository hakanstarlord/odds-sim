"""Yari bazli istatistik hatti (2026-09-06, Hakan "AF yari verisini de bagla").

Kilitlenenler: (1) yanit ayristirma uc donem + yuzde/xG cozumu, taraf
kimligi FIKSTURDEN; (2) yazim idempotent, ikinci kosum istek atmaz; (3) bos
yanit isaretlenir ve PROB_YENIDEN_GUN sonra yeniden denenir; (4) xG
fill-only — mevcut deger ezilmez; (5) butce fikstur listesini de sayar;
(6) panel: yalniz ARSIV ikizinden, detay ucunda `donem`, listede YOK;
(7) tablo kolonlari modul listesiyle birebir. Resmi mock noktasi
api_football._get (tests/test_xg.py emsali).
"""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from odds_sim import api_football as af
from odds_sim import db, panel, panel_api, twin, value
from odds_sim import donem_istatistik as di

NOW = datetime(2026, 9, 6, 12, 0, tzinfo=timezone.utc)
ARSIV = "football-data.co.uk"
CANLI = "the-odds-api"


@pytest.fixture(autouse=True)
def _sonuc_onbellegi_temiz():
    panel_api._SONUC_CACHE.clear()
    yield
    panel_api._SONUC_CACHE.clear()


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    monkeypatch.setenv("PANEL_COOKIE_SECURE", "0")
    yol = tmp_path / "donem.db"
    c = db.connect(yol)
    db.init_db(c)
    yield c, TestClient(panel_api.create_app(db_path=yol))
    c.close()


def _arsiv(conn, *, lig="E0", tarih="2026-08-16", ev="Aston Villa",
           dep="Newcastle", skor=(0, 0), xg=None) -> int:
    ftr = "H" if skor[0] > skor[1] else ("A" if skor[1] > skor[0] else "D")
    mid = db.upsert_match(conn, league=lig, match_date=tarih, home_team=ev,
                          away_team=dep, source=ARSIV, status="finished",
                          season="2627", fthg=skor[0], ftag=skor[1], ftr=ftr,
                          hthg=0, htag=0, htr="D", hc=3, ac=6,
                          hy=1, ay=1, hr=1, ar=0)
    if xg:
        conn.execute("UPDATE matches SET xg_h=?, xg_a=?, xg_source=? WHERE id=?",
                     (xg[0], xg[1], "understat", mid))
    conn.commit()
    return mid


def _fikstur(fid, gun, ev, dep, ev_id=10, dep_id=20, durum="FT"):
    return {"fixture": {"id": fid, "status": {"short": durum},
                        "date": f"{gun}T17:00:00+00:00"},
            "teams": {"home": {"id": ev_id, "name": ev},
                      "away": {"id": dep_id, "name": dep}},
            "goals": {"home": 0, "away": 0}}


def _taraf(tid, sut, korner, sari, kirmizi, topla, xg_, yari=True):
    def liste(s, k, sa, ki, t, x):
        return [{"type": "Shots on Goal", "value": s},
                {"type": "Total Shots", "value": s + 2},
                {"type": "Fouls", "value": None},
                {"type": "Corner Kicks", "value": k},
                {"type": "Ball Possession", "value": f"{t}%"},
                {"type": "Yellow Cards", "value": sa},
                {"type": "Red Cards", "value": ki},
                {"type": "Passes %", "value": "73%"},
                {"type": "expected_goals", "value": f"{x:.2f}"},
                {"type": "goals_prevented", "value": "0.20"}]
    t = {"team": {"id": tid, "name": "x"},
         "statistics": liste(sut, korner, sari, kirmizi, topla, xg_)}
    if yari:
        t["statistics_1h"] = liste(sut // 2, korner // 2, 0, 0, topla, xg_ / 2)
        t["statistics_2h"] = liste(sut - sut // 2, korner - korner // 2, sari,
                                   kirmizi, topla, xg_ - xg_ / 2)
    return t


def _istatistik(ev_id=10, dep_id=20, yari=True):
    # SIRA GUVENILMEZ: deplasman once — kimlik fiksturden cozulur.
    return {"response": [_taraf(dep_id, 16, 6, 1, 0, 60, 1.43, yari),
                         _taraf(ev_id, 3, 3, 1, 1, 40, 0.20, yari)]}


def _sahte_af(monkeypatch, fiksturler, istatistik=None, istekler=None):
    def fake_get(path, **params):
        if istekler is not None:
            istekler.append((path, params))
        if path == "/fixtures":
            return {"response": fiksturler}
        return istatistik if istatistik is not None else _istatistik()
    monkeypatch.setattr(af, "_get", fake_get)


# ---- ayristirma -------------------------------------------------------------

def test_yanit_uc_donem_yuzde_ve_xg_cozumu_kimlik_fiksturden():
    satirlar, elenen = di.yanit_satirlari(_istatistik()["response"], 10, 20)
    assert set(satirlar) == {"mac", "iy", "2y"}
    m = satirlar["mac"]
    assert (m["ev_sut_isabet"], m["dep_sut_isabet"]) == (3, 16)   # sira degil kimlik
    assert (m["ev_korner"], m["dep_korner"]) == (3, 6)
    assert (m["ev_topla"], m["dep_topla"]) == (40, 60)             # '40%' -> 40
    assert m["ev_xg"] == pytest.approx(0.20) and m["dep_xg"] == pytest.approx(1.43)
    assert m["ev_faul"] is None                                     # null = yok, eleme degil
    assert m["ev_pas_yuzde"] == 73
    assert satirlar["iy"]["dep_korner"] == 3 and satirlar["2y"]["ev_kirmizi"] == 1
    assert elenen == 0


def test_yanit_yari_listesi_yoksa_yalniz_mac():
    satirlar, _ = di.yanit_satirlari(_istatistik(yari=False)["response"], 10, 20)
    assert set(satirlar) == {"mac"}


def test_yanit_bir_taraf_eksikse_hicbir_donem_yazilmaz():
    yanit = [_taraf(10, 3, 3, 1, 1, 40, 0.2)]         # deplasman yok
    assert di.yanit_satirlari(yanit, 10, 20) == ({}, 0)


def test_bozuk_deger_ELENIR_ve_sayilir():
    yanit = _istatistik()["response"]
    yanit[0]["statistics"][0]["value"] = "abc"          # sut_isabet
    yanit[1]["statistics"][8]["value"] = "99"           # xG > MAX_XG
    satirlar, elenen = di.yanit_satirlari(yanit, 10, 20)
    assert satirlar["mac"]["dep_sut_isabet"] is None
    assert satirlar["mac"]["ev_xg"] is None
    assert elenen == 2


# ---- toplama ----------------------------------------------------------------

def test_topla_yazar_idempotent_ve_ikinci_kosum_istek_atmaz(conn, monkeypatch):
    mid = _arsiv(conn)
    istekler = []
    _sahte_af(monkeypatch, [_fikstur(1378970, "2026-08-16", "Aston Villa", "Newcastle")],
              istekler=istekler)
    s = di.topla(conn, api_limit=10, sleep_s=0, now=NOW, ligler=("E0",))
    assert s["requests"] == 2 and s["islendi"] == 1 and s["bos"] == 0
    assert istekler[1][1] == {"fixture": 1378970, "half": "true"}
    satir = conn.execute("SELECT donem, ev_korner, dep_korner, ev_xg FROM donem_istatistik "
                         "WHERE match_id = ? ORDER BY donem", (mid,)).fetchall()
    assert satir == [("2y", 2, 3, pytest.approx(0.1)), ("iy", 1, 3, pytest.approx(0.1)),
                     ("mac", 3, 6, pytest.approx(0.2))]
    s2 = di.topla(conn, api_limit=10, sleep_s=0, now=NOW, ligler=("E0",))
    assert s2["requests"] == 0                      # bekleyen yok -> fikstur bile yok
    assert conn.execute("SELECT COUNT(*) FROM donem_istatistik").fetchone()[0] == 3


def test_bos_yanit_isaretlenir_ve_esikten_sonra_yeniden_denenir(conn, monkeypatch):
    mid = _arsiv(conn)
    _sahte_af(monkeypatch, [_fikstur(1, "2026-08-16", "Aston Villa", "Newcastle")],
              istatistik={"response": []})
    s = di.topla(conn, api_limit=10, sleep_s=0, now=NOW, ligler=("E0",))
    assert s["bos"] == 1 and s["islendi"] == 0
    rows = conn.execute("SELECT donem, ev_sut, ev_korner, ev_xg FROM donem_istatistik "
                        "WHERE match_id = ?", (mid,)).fetchall()
    assert len(rows) == 3 and all(r[1] is None and r[2] is None and r[3] is None for r in rows)
    assert di.topla(conn, api_limit=10, sleep_s=0, now=NOW + timedelta(days=10),
                    ligler=("E0",))["requests"] == 0
    s3 = di.topla(conn, api_limit=10, sleep_s=0,
                  now=NOW + timedelta(days=di.PROB_YENIDEN_GUN + 1), ligler=("E0",))
    assert s3["requests"] == 2


def test_xg_FILL_ONLY_yalniz_T1_B1_mevcut_deger_ezilmez(conn, monkeypatch):
    # T1 (xg.APIFOOTBALL_LEAGUES): NULL doldurulur, dolu EZILMEZ.
    # E0 (Understat ligi): HIC yazilmaz — kaynak soyu bu hattan degismez.
    bos = _arsiv(conn, lig="T1")                                  # xg NULL
    dolu = _arsiv(conn, lig="T1", tarih="2026-08-23", ev="Arsenal", dep="Chelsea",
                  xg=(1.5, 0.7))
    e0 = _arsiv(conn, lig="E0")                                    # xg NULL, Understat ligi
    _sahte_af(monkeypatch, [_fikstur(1, "2026-08-16", "Aston Villa", "Newcastle"),
                            _fikstur(2, "2026-08-23", "Arsenal", "Chelsea")])
    s = di.topla(conn, api_limit=20, sleep_s=0, now=NOW, ligler=("T1", "E0"))
    assert s["xg_yazildi"] == 1
    assert conn.execute("SELECT xg_h, xg_a, xg_source FROM matches WHERE id=?",
                        (bos,)).fetchone() == (pytest.approx(0.2), pytest.approx(1.43),
                                                "api-football")
    assert conn.execute("SELECT xg_h, xg_source FROM matches WHERE id=?",
                        (dolu,)).fetchone() == (1.5, "understat")
    assert conn.execute("SELECT xg_h FROM matches WHERE id=?", (e0,)).fetchone() == (None,)
    # E0'in donem satirlari yine yazildi — yalniz xG kopyasi yok.
    assert conn.execute("SELECT COUNT(*) FROM donem_istatistik WHERE match_id=?",
                        (e0,)).fetchone()[0] == 3


def test_eslesmeyen_ad_SAYILIR_istatistik_istegi_harcanmaz(conn, monkeypatch):
    _arsiv(conn)
    istekler = []
    _sahte_af(monkeypatch, [_fikstur(1, "2026-08-16", "Bilinmeyen FK", "Newcastle")],
              istekler=istekler)
    s = di.topla(conn, api_limit=10, sleep_s=0, now=NOW, ligler=("E0",))
    assert s["eslesmedi"] == 1 and s["requests"] == 1
    assert [p for p, _ in istekler] == ["/fixtures"]
    assert s["ligler"]["E0/2026"]["eslesmeyen"] == [("Bilinmeyen FK", "Newcastle")]


def test_butce_fikstur_listesini_de_sayar_ve_yeni_mac_once(conn, monkeypatch):
    eski = _arsiv(conn, tarih="2026-08-16")
    yeni = _arsiv(conn, tarih="2026-08-30", ev="Arsenal", dep="Chelsea")
    _sahte_af(monkeypatch, [_fikstur(1, "2026-08-16", "Aston Villa", "Newcastle"),
                            _fikstur(2, "2026-08-30", "Arsenal", "Chelsea")])
    s = di.topla(conn, api_limit=2, sleep_s=0, now=NOW, ligler=("E0",))
    assert s["requests"] == 2 and s["islendi"] == 1 and s["bekleyen"] == 1
    var = {r[0] for r in conn.execute("SELECT match_id FROM donem_istatistik")}
    assert var == {yeni} and eski not in var


def test_sira_SEZON_MAJOR_guncel_sezon_tum_liglerde_once(conn, monkeypatch):
    # Canlida olculdu (ilk kosum): lig-major sirada T1'in eski sezon backlog'u
    # butceyi yutuyor, diger liglerin dunku maclari bekliyordu.
    t_yeni = _arsiv(conn, lig="T1", tarih="2026-08-16")
    e_yeni = _arsiv(conn, lig="E0", tarih="2026-08-16")
    t_eski = _arsiv(conn, lig="T1", tarih="2025-08-16", ev="Arsenal", dep="Chelsea")
    e_eski = _arsiv(conn, lig="E0", tarih="2025-08-16", ev="Arsenal", dep="Chelsea")
    _sahte_af(monkeypatch, [_fikstur(1, "2026-08-16", "Aston Villa", "Newcastle"),
                            _fikstur(2, "2025-08-16", "Arsenal", "Chelsea")])
    s = di.topla(conn, api_limit=6, sleep_s=0, now=NOW, ligler=("T1", "E0"))
    var = {r[0] for r in conn.execute("SELECT DISTINCT match_id FROM donem_istatistik")}
    assert var == {t_yeni, e_yeni, t_eski} and e_eski not in var
    assert s["requests"] == 6


def test_kuru_kosum_istatistik_istegi_atmaz(conn, monkeypatch):
    _arsiv(conn)
    istekler = []
    _sahte_af(monkeypatch, [_fikstur(1, "2026-08-16", "Aston Villa", "Newcastle")],
              istekler=istekler)
    s = di.topla(conn, api_limit=0, sleep_s=0, now=NOW, ligler=("E0",), kuru=True)
    assert [p for p, _ in istekler] == ["/fixtures"]
    assert s["ligler"]["E0/2026"]["hedef"] == 1
    assert conn.execute("SELECT COUNT(*) FROM donem_istatistik").fetchone()[0] == 0


def test_butce_sifirsa_hic_istek_yok(conn, monkeypatch):
    _arsiv(conn)
    istekler = []
    _sahte_af(monkeypatch, [], istekler=istekler)
    assert di.topla(conn, api_limit=0, sleep_s=0, now=NOW)["requests"] == 0
    assert istekler == []


def test_sezonlar_yeniden_eskiye_ilk_sezon_2024():
    assert di.sezonlar(NOW) == [2026, 2025, 2024]
    assert di.sezonlar(datetime(2026, 3, 1, tzinfo=timezone.utc)) == [2025, 2024]


# ---- sozlesme kilitleri -----------------------------------------------------

def test_tablo_kolonlari_modul_listesiyle_BIREBIR(conn):
    kolonlar = {r[1] for r in conn.execute("PRAGMA table_info(donem_istatistik)")}
    sabit = {"id", "match_id", "donem", "fixture_id", "kaynak", "cekim"}
    assert kolonlar - sabit == set(di.TABLO_KOLONLARI)
    assert set(di.TABLO_KOLONLARI) <= kolonlar


def test_lig_evreni_panel_ligleri_ve_af_kimligi():
    assert set(di.LIGLER) == {lg for lg in value.PANEL_LEAGUES if lg in af.PROBE_LEAGUE_IDS}
    assert "D1" in di.LIGLER and "E0" in di.LIGLER       # izleme ligi de gosterilir


# ---- panel / API ------------------------------------------------------------

def test_detay_ucu_donem_tasir_liste_tasimaz_yalniz_arsiv_ikizinden(api, monkeypatch):
    c, cl = api
    canli = db.upsert_match(c, league="E0", match_date="2026-08-16T16:00:00Z",
                            home_team="Aston Villa", away_team="Newcastle",
                            source=CANLI, status="settled", fthg=0, ftag=0, ftr="D")
    arsiv = _arsiv(c)
    _sahte_af(monkeypatch, [_fikstur(1378970, "2026-08-16", "Aston Villa", "Newcastle")])
    di.topla(c, api_limit=10, sleep_s=0, now=NOW, ligler=("E0",))
    liste = cl.get("/api/sonuclar").json()["maclar"]
    assert len(liste) == 1 and liste[0]["ikiz"] == twin.ESLESTI
    assert "donem" not in liste[0]                     # liste yuku sismez
    d = cl.get(f"/api/sonuclar/{canli}").json()
    assert d["donem"]["kaynak"] == "api-football" and d["donem"]["bos"] is False
    assert d["donem"]["donemler"]["iy"]["ev"]["korner"] == 1
    assert d["donem"]["donemler"]["mac"]["dep"]["topla"] == 60
    assert d["donem"]["donemler"]["2y"]["ev"]["xg"] == pytest.approx(0.1)
    assert d["donem"]["cekim"]["iso"].startswith("2026-09-06")
    assert panel.donem_istatistikleri(c, arsiv)["donemler"]["mac"]["ev"]["sut_isabet"] == 3
    # Ikiz reddedilirse (ad cozulmez) canli satirin detayi yari verisi TASIMAZ
    tek = db.upsert_match(c, league="E0", match_date="2026-08-23T16:00:00Z",
                          home_team="Cozulmez Ad", away_team="Baska",
                          source=CANLI, status="settled", fthg=1, ftag=0, ftr="H")
    c.commit()
    panel_api._SONUC_CACHE.clear()
    assert cl.get(f"/api/sonuclar/{tek}").json()["donem"] is None


def test_tablo_henuz_yokken_detay_ucu_500_VERMEZ(api):
    # init_db yalniz yazan sureclerde kosar; dagitimdan ilk daily'ye kadar
    # panel API tabloyu gormeyebilir. MUTASYON: except dalini kaldirinca duser.
    c, cl = api
    arsiv = _arsiv(c)
    c.execute("DROP TABLE donem_istatistik")
    c.commit()
    assert panel.donem_istatistikleri(c, arsiv) is None
    r = cl.get(f"/api/sonuclar/{arsiv}")
    assert r.status_code == 200 and r.json()["donem"] is None


def test_baska_sqlite_hatasi_YUTULMAZ():
    import sqlite3

    class Kilitli:                      # sqlite3.Connection.execute salt-okur, sarmal
        def execute(self, *a, **k):
            raise sqlite3.OperationalError("database is locked")
    with pytest.raises(sqlite3.OperationalError):
        panel.donem_istatistikleri(Kilitli(), 1)


def test_bos_isaret_detayda_BOS_olarak_gorunur(api, monkeypatch):
    c, cl = api
    arsiv = _arsiv(c)
    _sahte_af(monkeypatch, [_fikstur(1, "2026-08-16", "Aston Villa", "Newcastle")],
              istatistik={"response": []})
    di.topla(c, api_limit=10, sleep_s=0, now=NOW, ligler=("E0",))
    d = cl.get(f"/api/sonuclar/{arsiv}").json()
    assert d["donem"]["bos"] is True
    assert d["donem"]["donemler"] == {"mac": None, "iy": None, "2y": None}


def test_yari_listesi_olmayan_sezonda_yalniz_mac_dolu(api, monkeypatch):
    c, cl = api
    arsiv = _arsiv(c)
    _sahte_af(monkeypatch, [_fikstur(1, "2026-08-16", "Aston Villa", "Newcastle")],
              istatistik=_istatistik(yari=False))
    di.topla(c, api_limit=10, sleep_s=0, now=NOW, ligler=("E0",))
    d = cl.get(f"/api/sonuclar/{arsiv}").json()["donem"]
    assert d["bos"] is False and d["donemler"]["mac"]["ev"]["korner"] == 3
    assert d["donemler"]["iy"] is None and d["donemler"]["2y"] is None
