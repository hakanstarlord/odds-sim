"""Uc arastirma yukleyicisinin 1X2 kolu kapanis/bekleyen anahtar ALMAZ.

NEDEN VAR (2026-09-07): y09_gercek_kapanis / d1_xg_cift_sinavi /
ikinci_lig_kapi_sinavi kendi `kapanis_yukle`'lerini `roi._load_closing`
yerine koyar, yani uretimdeki `roi.DEFTER_DISI_BUROLAR` suzgeci o yolda
CALISMAZ. Ucunun de suzgeci `if market == "totals":` ile kapiliydi; 09-06
arsiv dolumu (c'li 1X2) ve 09-07 Adim 0 (`*fd`) o anahtarlari sonradan
getirdiginde 1X2 kolu onlari ALIRDI ve betiklerin docstring'inde verdigi
soz ("1X2 pre-closing kalir") TUTMAZDI. Onarim betiklerin KENDI kosum
evrenini geri getirir (hepsi dolumdan ONCE kostu), yeni evren KURMAZ.

Bu kilit olmadan ayni sinif sessizce geri gelir: uretime yeni bir kapanis
grubu eklenir, arastirma yolu onu fark etmez, ve MODEL-05'te yeniden
kosulan sinav baska bir sey olcer.
"""
import importlib

import pytest

from odds_sim import db, roi

BETIKLER = ("y09_gercek_kapanis", "d1_xg_cift_sinavi",
            "ikinci_lig_kapi_sinavi")

ON_KAPANIS = ("bet365", "max", "avg", "pinnacle")
DISLANMALI = ("maxc", "avgc", "b365c", "pinnaclec", "maxfd")


def _modul(ad, monkeypatch, tmp_path):
    # Iki betik import aninda ODDS_DB_PATH'i setdefault eder; onceden
    # sabitleyip surec genelinde gercek olcum DB'sine kaymalarini onluyoruz
    # (monkeypatch testten sonra geri alir).
    monkeypatch.setenv("ODDS_DB_PATH", str(tmp_path / "olcum.db"))
    return importlib.import_module(f"arastirma.{ad}")


def _mac_ve_oranlar(conn):
    mid = db.upsert_match(conn, league="TT", season="2425",
                          match_date="2025-01-05", home_team="A",
                          away_team="B", fthg=1, ftag=0, ftr="H",
                          status="finished", source="test")
    for book in ON_KAPANIS:
        for oc, pr in (("H", 2.00), ("D", 3.50), ("A", 4.00)):
            db.insert_odds(conn, mid, book, "1x2", oc, pr, "closing")
    # Dislanmasi gerekenler BILEREK cok yuksek: suzgec kalkarsa en iyi
    # fiyati ele gecirirler ve fark gorunur olur
    for book in DISLANMALI:
        for oc in ("H", "D", "A"):
            db.insert_odds(conn, mid, book, "1x2", oc, 9.90, "closing")
    conn.commit()
    return mid


def _yukle(mod, ad, conn, varyant="on-kapanis"):
    if ad == "y09_gercek_kapanis":
        return mod.kapanis_yukle(conn, "TT", varyant, None)
    return mod.kapanis_yukle(conn, "TT")


@pytest.mark.parametrize("ad", BETIKLER)
def test_1x2_kolu_kapanis_ve_bekleyen_anahtar_ALMAZ(ad, monkeypatch, tmp_path,
                                                    conn):
    mod = _modul(ad, monkeypatch, tmp_path)
    mid = _mac_ve_oranlar(conn)
    burolar = set(_yukle(mod, ad, conn)[mid]["1x2"])
    assert burolar == set(ON_KAPANIS), burolar
    assert not (burolar & set(roi.DEFTER_DISI_BUROLAR)), burolar


def test_y09_gercek_kapanis_varyantinda_da_1X2_pre_closing_kalir(
        monkeypatch, tmp_path, conn):
    """Y-09 totals-only'dir: 'gercek-kapanis' varyanti YALNIZ totals'i
    cevirir, 1X2 her iki varyantta da pre-closing kalmalidir."""
    mod = _modul("y09_gercek_kapanis", monkeypatch, tmp_path)
    mid = _mac_ve_oranlar(conn)
    burolar = set(_yukle(mod, "y09_gercek_kapanis", conn,
                         varyant="gercek-kapanis")[mid]["1x2"])
    assert burolar == set(ON_KAPANIS), burolar


def test_cn1_sinav_evreni_CIVILI_b365c_havuzda_KALIR(monkeypatch, tmp_path,
                                                     conn):
    """CN1 ters yondedir: uretimin suzgeci burada ZARAR verirdi.

    `cin.db`'de `b365c` uretimin kapanis ailesi DEGIL, sinavin ON-KAYITLI
    fiyat havuzudur (CHN'de B365C 2014-2024 arasi yok, AvgC 'bet365'e
    hizalanmisti). 2026-09-07 suzgeci onu havuzdan dusurecekti; onarim
    evreni civiler. Ayrica ileride bir `--kur` DB'ye yeni anahtar yazsa
    (orn. `*fd`) sinav evreni SABIT kalmali — fail-closed.
    """
    mod = _modul("cin_kapi_sinavi", monkeypatch, tmp_path)
    mid = db.upsert_match(conn, league="CN1", season="2425",
                          match_date="2025-01-05", home_team="A",
                          away_team="B", fthg=1, ftag=0, ftr="H",
                          status="finished", source="test")
    for book in ("avg", "bet365", "pinnacle", "b365c"):
        for oc, pr in (("H", 2.00), ("D", 3.50), ("A", 4.00)):
            db.insert_odds(conn, mid, book, "1x2", oc, pr, "closing")
    # sinav evrenine AIT OLMAYAN anahtarlar (gelecekteki --kur'un yazabilecegi)
    for book in ("maxc", "avgc", "maxfd", "avgfd"):
        for oc in ("H", "D", "A"):
            db.insert_odds(conn, mid, book, "1x2", oc, 9.90, "closing")
    conn.commit()
    burolar = set(mod.kapanis_yukle(conn, "CN1")[mid]["1x2"])
    assert burolar == set(mod.SINAV_BUROLARI), burolar
    assert "b365c" in burolar, "sinavin on-kayitli havuzu dusmus"
    assert not (burolar & {"maxc", "avgc", "maxfd", "avgfd"}), burolar
    # uretimin suzgeci BU yolda calismamali (ad uzaylari ayri)
    assert "b365c" in roi.KAPANIS_BUROLARI
    # YUKLEYICI BAGLI MI: yalnizca tanimlamak yetmez, main() onu
    # `roi._load_closing` yerine KOYMALI — yoksa uretimin suzgeci devreye
    # girer ve 807 satir yine duser (yamayi silen mutasyon bu satirla yakalanir)
    assert {"_load_closing", "kapanis_yukle"} <= set(mod.main.__code__.co_names)


def test_suzgec_URETIM_sabitinden_turer_yerel_kopya_DEGIL(monkeypatch,
                                                          tmp_path):
    """Uc betik de uretimin kumesini okur; kendi kopyasini tutmaz.

    Yerel bir kopya tutulsaydi, uretime yeni bir kapanis grubu eklendiginde
    (CLOSING_1X2_PINNACLE_COLUMNS emsali) sessizce ayrisirdi — bu hatanin
    ILK dogus mekanizmasi tam olarak oydu.
    """
    for ad in BETIKLER:
        mod = _modul(ad, monkeypatch, tmp_path)
        kaynak = mod.kapanis_yukle.__code__.co_names
        assert "BEKLEYEN_BUROLAR" in kaynak, ad
        assert "KAPANIS_BUROLARI" in kaynak, ad
