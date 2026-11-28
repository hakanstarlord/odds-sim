"""predict.audit_names — fikstur adi tarihsel evrene eslesiyor mu (2026-07-29).

Eslesmeyen ad sessizce LIG SONU VARSAYILAN gucune duser; kapi kupondan uzak
tutar ama panelde gorunur, yani sorun kendiliginden gorunur OLMAZ. Denetimin
isi bunu gorunur kilmak — ve predict_league ile AYNI evreni/ayni map_name
cagrisini kullanmak, yoksa "temiz" derken uretim fallback'e duserdi.
"""

import sqlite3

import pytest

from odds_sim import db, predict


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    db.init_db(c)
    # tarihsel evren: 'finished' maclar (load_league bunlari okur)
    gunler = [f"2025-0{m}-1{d}" for m in (8, 9) for d in range(1, 6)]
    ciftler = [("Galatasaray", "Fenerbahçe"), ("Beşiktaş", "Trabzonspor"),
               ("Fenerbahçe", "Beşiktaş"), ("Trabzonspor", "Galatasaray"),
               ("Çorum FK", "Galatasaray")]
    i = 0
    for g in gunler:
        for ev, dep in ciftler:
            db.upsert_match(c, league="T1", season="2526", match_date=g,
                            home_team=ev, away_team=dep, source="test",
                            status="finished", fthg=1, ftag=0, ftr="H")
            i += 1
    return c


def _fikstur(conn, ev, dep, tarih="2030-08-14T18:30:00Z"):
    db.upsert_match(conn, league="T1", match_date=tarih, home_team=ev,
                    away_team=dep, source="the-odds-api", status="scheduled")


def test_eslesen_ad_bildirilmez(conn):
    _fikstur(conn, "Galatasaray", "Çorum FK")
    assert predict.audit_names(conn, ["T1"]) == []


def test_eslesmeyen_ad_yakalanir(conn):
    _fikstur(conn, "Galatasaray", "Akhisar Belediyespor")
    b = predict.audit_names(conn, ["T1"])
    assert len(b) == 1
    assert b[0]["team"] == "Akhisar Belediyespor"
    assert b[0]["league"] == "T1"
    assert b[0]["n"] == 1


def test_alias_ile_eslesen_bildirilmez(conn):
    """ALIAS yoluyla cozulen ad TEMIZDIR — predict de onu cozer, denetim de.

    'Buyuksehyr' football-data adidir, tarihsel evrende 'Başakşehir' olarak
    durur; ALIASES koprusu olmasa fallback'e duserdi."""
    from odds_sim import teams
    assert teams.ALIASES.get("Buyuksehyr") == "Başakşehir"
    db.upsert_match(conn, league="T1", season="2526", match_date="2025-08-20",
                    home_team="Başakşehir", away_team="Galatasaray",
                    source="test", status="finished", fthg=0, ftag=1, ftr="A")
    _fikstur(conn, "Buyuksehyr", "Galatasaray")
    assert predict.audit_names(conn, ["T1"]) == []


def test_denetim_predict_ile_ayni_sonucu_verir(conn):
    """En kritik ozellik: denetim 'temiz' diyorsa predict fallback'e DUSMEMELI.

    Ayni evren + ayni map_name cagrisi kullanildigi icin ikisi ayrisamaz;
    bu test o baglantiyi kilitler."""
    from odds_sim import backtest, teams
    _fikstur(conn, "Galatasaray", "Akhisar Belediyespor")
    hist = backtest.load_league(conn, "T1")
    known = sorted(set(hist["home_team"]) | set(hist["away_team"]))
    bildirilen = {b["team"] for b in predict.audit_names(conn, ["T1"])}
    fiilen_dusen = {ad for ad in ("Galatasaray", "Akhisar Belediyespor")
                    if teams.map_name(ad, known) is None}
    assert bildirilen == fiilen_dusen


def test_ayni_ad_birden_cok_macta_tek_satir(conn):
    _fikstur(conn, "Galatasaray", "Akhisar Belediyespor", "2030-08-14T18:30:00Z")
    _fikstur(conn, "Akhisar Belediyespor", "Beşiktaş", "2030-08-21T18:30:00Z")
    b = predict.audit_names(conn, ["T1"])
    assert len(b) == 1 and b[0]["n"] == 2


def test_gecmis_mac_denetime_girmez(conn):
    """Yalniz YAKLASAN fikstur denetlenir; oynanmis mac tahmin uretmez."""
    db.upsert_match(conn, league="T1", match_date="2020-01-01",
                    home_team="Bilinmeyen FK", away_team="Galatasaray",
                    source="test", status="finished", fthg=0, ftag=1, ftr="A")
    assert predict.audit_names(conn, ["T1"]) == []


def test_bos_lig_cokmez(conn):
    assert predict.audit_names(conn, ["ZZ"]) == []


def test_rapor_bos_listede_de_calisir(capsys):
    predict.print_name_audit([])
    assert "eslesmeyen takim adi yok" in capsys.readouterr().out


def test_rapor_bulguyu_yazar(capsys):
    predict.print_name_audit([{"league": "T1", "team": "Akhisar Belediyespor",
                               "n": 1, "ornekler": ["2030-08-14 A - B"]}])
    cikti = capsys.readouterr().out
    assert "Akhisar Belediyespor" in cikti
    assert "VARSAYILAN" in cikti


def test_belirsiz_marj_ayri_etiketlenir(conn, capsys):
    """O-11 tuketici kilidi: skor-marj belirsizligi duz 'eslesme yok'tan
    AYRI etiketlenmeli — alias-mi-yeni-takim-mi karari bu etikete bakar.
    Uretici gerekce metnini degistiren bu kilidi de gormek zorunda."""
    from odds_sim import teams
    for ev in ("Takimspor AB", "Takimspor AD"):
        db.upsert_match(conn, league="T1", season="2526",
                        match_date="2025-09-20", home_team=ev,
                        away_team="Galatasaray", source="test",
                        status="finished", fthg=1, ftag=0, ftr="H")
    _fikstur(conn, "Takimspor AE", "Galatasaray")
    b = predict.audit_names(conn, ["T1"])
    assert len(b) == 1 and b[0]["team"] == "Takimspor AE"
    assert b[0]["neden"].startswith(teams.BELIRSIZ_ONEKI)
    predict.print_name_audit(b)
    assert "[belirsiz" in capsys.readouterr().out
