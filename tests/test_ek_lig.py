"""football-data ek-lig dosyalari (yol haritasi 7 — Iskandinav kanit zinciri).

Testler 2026-08-12'de GERCEK dosyalardan olculmus uc tuzagi kilitler:
  (1) sezon bicimi lige gore degisir (DNK '2025/2026' / SWE-NOR-FIN '2026'),
  (2) Country/League hucrelerinde sonda bosluklu varyantlar var,
  (3) dosyalar YALNIZ kapanis orani tasir (PSC/AvgC/B365C).
"""

import pandas as pd
import pytest
import requests

from odds_sim import football_data_uk as fd, ingest_validation

BASLIK = ("Country,League,Season,Date,Time,Home,Away,HG,AG,Res,"
          "PSCH,PSCD,PSCA,MaxCH,MaxCD,MaxCA,AvgCH,AvgCD,AvgCA,"
          "BFECH,BFECD,BFECA,B365CH,B365CD,B365CA")


def _satir(ulke, lig, sezon, tarih, ev, dep, hg, ag, res, ps="2.10"):
    return (f"{ulke},{lig},{sezon},{tarih},18:00,{ev},{dep},{hg},{ag},{res},"
            f"{ps},3.40,3.60,2.15,3.50,3.70,2.05,3.30,3.50,"
            f"2.12,3.45,3.65,2.00,3.25,3.45")


def _dosya(satirlar, bom=True):
    govde = BASLIK + "\n" + "".join(s + "\n" for s in satirlar)
    return (("﻿" if bom else "") + govde).encode("utf-8")


class _Resp:
    def __init__(self, status, content=b""):
        self.status_code = status
        self.content = content

    def raise_for_status(self):
        if self.status_code != 200:
            err = requests.HTTPError(str(self.status_code))
            err.response = self
            raise err


# --- sezon kodu -----------------------------------------------------------

@pytest.mark.parametrize("ham,beklenen", [
    ("2025/2026", "2526"),      # Danimarka: AVRUPA takvimi
    ("2012/2013", "1213"),
    ("2026", "2026"),           # Isvec/Norvec/Finlandiya: takvim yili
    ("2012", "2012"),
    (" 2026 ", "2026"),         # sonda/basta bosluk
    ("", None),
    ("bozuk", None),
    ("26/27", None),            # kisa bicim kabul EDILMEZ (sessiz yanlis kod)
])
def test_extra_season_code(ham, beklenen):
    assert fd.extra_season_code(ham) == beklenen


def test_danimarka_takvim_yili_sanilmaz():
    """Regresyon: 'Iskandinav = Ocak-Aralik' varsayimi Danimarka'da YANLIS.

    '2025/2026' takvim yili sanilip '2025' yazilsaydi sezon siniri kayar,
    ayni sezonun ikinci yarisi ayri sezon gorunurdu.
    """
    assert fd.extra_season_code("2025/2026") == "2526"
    assert fd.extra_season_code("2025/2026") != "2025"


# --- lig suzme ------------------------------------------------------------

def test_extra_league_frame_sondaki_boslugu_yutar():
    """Dosyada 'Superliga ' ve 'Denmark ' varyantlari GERCEKTEN var
    (2026-08-12 olcumu: 1.050 satir bosluklu). Strip edilmezse kapsamin
    ucte biri sessizce kaybolur."""
    ham = pd.DataFrame({
        "Country": ["Denmark", "Denmark "],
        "League": ["Superliga", "Superliga "],
        "Season": ["2025/2026", "2025/2026"],
        "Date": ["01/08/2025", "02/08/2025"],
        "Home": ["A", "B"], "Away": ["X", "Y"],
        "HG": [1, 2], "AG": [0, 2], "Res": ["H", "D"],
    })
    df = fd.extra_league_frame(ham, "DK1")
    assert len(df) == 2
    assert set(df["Season"]) == {"2526"}


def test_extra_league_frame_baska_ligi_almaz():
    ham = pd.DataFrame({
        "Country": ["Denmark", "Denmark"],
        "League": ["Superliga", "Division 1"],
        "Season": ["2026", "2026"],
        "Date": ["01/08/2026", "02/08/2026"],
        "Home": ["A", "B"], "Away": ["X", "Y"],
        "HG": [1, 2], "AG": [0, 2], "Res": ["H", "D"],
    })
    df = fd.extra_league_frame(ham, "DK1")
    assert list(df["HomeTeam"]) == ["A"]


def test_extra_league_frame_cozulemeyen_sezonu_duser():
    ham = pd.DataFrame({
        "Country": ["Sweden"] * 2, "League": ["Allsvenskan"] * 2,
        "Season": ["2026", "bozuk"],
        "Date": ["01/08/2026", "02/08/2026"],
        "Home": ["A", "B"], "Away": ["X", "Y"],
        "HG": [1, 2], "AG": [0, 2], "Res": ["H", "D"],
    })
    df = fd.extra_league_frame(ham, "SE1")
    assert list(df["Season"]) == ["2026"]


# --- indirme --------------------------------------------------------------

def test_download_extra_bom_yer(monkeypatch):
    """Dosya BOM'lu UTF-8 sunuluyor (olculdu). utf-8 ile cozulurse ilk kolon
    adi '\\ufeffCountry' olur ve zorunlu kolon kontrolu patlar."""
    icerik = _dosya([_satir("Denmark", "Superliga", "2025/2026",
                            "01/08/2025", "Aarhus", "Aalborg", 1, 1, "D")])
    monkeypatch.setattr(fd.http_client, "get", lambda *a, **kw: _Resp(200, icerik))
    df = fd.download_extra("DNK")
    assert "Country" in df.columns
    assert len(df) == 1


def test_download_extra_zorunlu_kolon_eksikse_reddeder(monkeypatch):
    icerik = b"Country,League,Season,Date\nDenmark,Superliga,2026,01/08/2026\n"
    monkeypatch.setattr(fd.http_client, "get", lambda *a, **kw: _Resp(200, icerik))
    with pytest.raises(ingest_validation.IngestValidationError, match="zorunlu"):
        fd.download_extra("DNK")


def test_download_extra_http_hatasi_yukselir(monkeypatch):
    monkeypatch.setattr(fd.http_client, "get", lambda *a, **kw: _Resp(404))
    with pytest.raises(requests.HTTPError):
        fd.download_extra("DNK")


# --- uctan uca ------------------------------------------------------------

def test_fetch_extra_history_kapanis_oranlarini_yazar(conn, monkeypatch):
    icerik = _dosya([
        _satir("Norway", "Eliteserien", "2025", "05/04/2025",
               "Molde", "Bodo/Glimt", 2, 1, "H", ps="2.50"),
        _satir("Norway", "Eliteserien", "2026", "09/08/2026",
               "Kristiansund", "Molde", 2, 1, "H", ps="3.10"),
    ])
    monkeypatch.setattr(fd.http_client, "get", lambda *a, **kw: _Resp(200, icerik))

    saved = fd.fetch_extra_history(conn, ["NO1"], n_seasons=2)
    assert saved == {"NO1": 2}

    rows = conn.execute(
        "SELECT league, season, match_date, home_team, away_team, fthg, ftag, ftr "
        "FROM matches ORDER BY match_date").fetchall()
    assert rows == [
        ("NO1", "2025", "2025-04-05", "Molde", "Bodo/Glimt", 2, 1, "H"),
        ("NO1", "2026", "2026-08-09", "Kristiansund", "Molde", 2, 1, "H"),
    ]
    # Tarih gg/aa/yyyy'dir: 05/04/2025 5 NISAN olmali, 4 Mayis DEGIL.
    assert rows[0][2] == "2025-04-05"

    # PSC -> pinnacle, kapanis olarak yazilir (dosyada acilis orani YOK).
    fiyat = conn.execute(
        """SELECT price FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE o.bookmaker='pinnacle' AND o.outcome='H'
                 AND m.home_team='Molde'""").fetchone()
    assert fiyat[0] == pytest.approx(2.50)
    assert {r[0] for r in conn.execute("SELECT DISTINCT fetched_at FROM odds")} == {"closing"}


def test_fetch_extra_history_sezon_sinirini_uygular(conn, monkeypatch):
    icerik = _dosya([
        _satir("Sweden", "Allsvenskan", str(yil), f"01/05/{yil}",
               f"Ev{yil}", f"Dep{yil}", 1, 0, "H")
        for yil in (2023, 2024, 2025, 2026)
    ])
    monkeypatch.setattr(fd.http_client, "get", lambda *a, **kw: _Resp(200, icerik))
    fd.fetch_extra_history(conn, ["SE1"], n_seasons=2)
    sezonlar = {r[0] for r in conn.execute("SELECT DISTINCT season FROM matches")}
    assert sezonlar == {"2025", "2026"}     # EN YENI iki sezon


def test_fetch_history_ek_ligi_sezon_dongusune_sokmaz(conn, monkeypatch):
    """Regresyon: ek-lig kodu mmz4281 dongusune girerse her sezon icin 404
    alir ve sessizce 0 mac kaydeder."""
    cagrilar = []

    def _sahte_indir(file_code):
        cagrilar.append(file_code)
        return pd.DataFrame({
            "Country": ["Finland"], "League": ["Veikkausliiga"],
            "Season": ["2026"], "Date": ["09/08/2026"],
            "Home": ["HJK"], "Away": ["AC Oulu"],
            "HG": [1], "AG": [0], "Res": ["H"],
        }).rename(columns={})

    monkeypatch.setattr(fd, "download_extra", _sahte_indir)
    monkeypatch.setattr(fd, "download_season",
                        lambda *a, **kw: pytest.fail("ek-lig sezon dongusune girdi"))
    saved = fd.fetch_history(conn, ["FI1"], n_seasons=1)
    assert saved == {"FI1": 1}
    assert cagrilar == ["FIN"]


def test_ek_lig_kodlari_desteklenir():
    # CN1 2026-08-29'da eklendi (Cin kapi sinavi) — girdinin varligi
    # kilitlenir, yoksa "hatali konfigurasyon testi KIRMAZ" sinifi.
    for kod in ("DK1", "SE1", "NO1", "FI1", "CN1"):
        assert fd.is_supported(kod)
        assert fd.is_extra(kod)
    assert not fd.is_extra("E0")
    # Ek kodlar ANA kod uzayiyla cakismamali (D1 = Bundesliga, N1 = Eredivisie)
    assert not (set(fd.EXTRA_LEAGUES) & (set(fd.LEAGUES) | set(fd.FD_CODES)))


def test_cn1_takvim_yili_sezon_kodu():
    # CHN dosyasi takvim yili kullanir ('2026' -> '2026'); Avrupa koduna
    # cevrilmeye kalkilirsa (orn '2526') CN1 ingest'i sessizce kayardi.
    assert fd.extra_season_code("2026") == "2026"
    assert fd.EXTRA_LEAGUES["CN1"] == ("CHN", "Super League")
