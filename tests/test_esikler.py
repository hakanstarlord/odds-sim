"""Kanit esikleri panosu (odds_sim/esikler.py, 2026-09-03).

Kilitlenenler:
- esikler ELLE YAZILMAZ: her hedef donduran sabitten okunur (monitor.N_TARGET,
  CLV on-sartlari, roi.GATE_MIN_*); golge esigi raporun cumlesiyle kilitli,
- golge siniflandiricisi arastirma betigiyle TEK KAYNAK ve tradeable=0
  suzgeci + settled/finished evreni golge-defter-esik-nobetiyle AYNI,
- korner sayaci arastirma/korner_sinavi._evren ile BIREBIR (parity),
- LOO K2 sayaci arastirma/loo_sinavi.evren_kur ile BIREBIR (parity) ve
  pano K1'in YANINDA K2'yi de basar — protokol par.4 dordunu de ister,
  yalniz K1 basilinca "esikler doldu" diye okunuyordu (2026-09-07),
- defter dosyasi yok/bozukken pano DUSMEZ ("olculemedi" der),
- print_monitor panoyu basar (cmd_daily yolu) ve SONUC BUYUKLUGU basmaz,
- /api/veri-yonetimi ayni satir kumesini tasir (monitor <-> panel
  ayrisamaz; 2026-09-05'e kadar /api/ozet'teydi, kart Veri Yonetimi'ne
  tasininca alan da tasindi — /api/ozet artik TASIMAZ).
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

from odds_sim import db, esikler, monitor, roi, value

_NOW = datetime.now(timezone.utc)
_FMT = "%Y-%m-%dT%H:%M:%SZ"


def _mac(conn, lig, gun_ofset, ev, dep, *, skor=True, source="the-odds-api"):
    tarih = (_NOW - timedelta(days=gun_ofset)).strftime(_FMT)
    return db.upsert_match(
        conn, league=lig, match_date=tarih, home_team=ev, away_team=dep,
        source=source, fthg=2 if skor else None, ftag=1 if skor else None,
        ftr="H" if skor else None, status="settled" if skor else "scheduled")


def _golge(conn, mid, market, price, ev, tradeable, lig="E0"):
    conn.execute(
        """INSERT INTO shadow_picks (recorded_at, match_id, league, market,
                                     outcome, price, bookmaker, p_model,
                                     p_market, p_est, ev, tradeable)
           VALUES (?, ?, ?, ?, 'H', ?, 'b', 0.5, 0.45, 0.48, ?, ?)""",
        ("2026-09-01T06:00:00Z", mid, lig, market, price, ev, tradeable))


def _kupon_ayagi(conn, mid, market, result, source="auto"):
    cid = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source)
           VALUES ('2026-09-01T06:00:00Z', 'single', 1.9, 0.55, 0.04,
                   'open', ?)""", (source,)).lastrowid
    conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                    price, prob, result)
           VALUES (?, ?, ?, 'over9.5', 1.9, 0.55, ?)""",
        (cid, mid, market, result))


# ---- esikler donmus sabitlerden ------------------------------------------

def test_esikler_DONMUS_SABITLERDEN_okunur(conn, tmp_path):
    satirlar = {s["anahtar"]: s for s in esikler.kanit_esikleri(conn, tmp_path)}
    assert satirlar["n_auto"]["hedef"] == monitor.N_TARGET
    assert satirlar["clv_gun"]["hedef"] == monitor.CLV_MIN_DAYS
    assert satirlar["clv_kapsam"]["hedef"] == monitor.CLV_MIN_COVERAGE
    assert satirlar["logloss"]["hedef"] == monitor.LOGLOSS_BAND[1]
    assert satirlar["golge_ayak"]["hedef"] == esikler.GOLGE_ESIK_AYAK
    assert satirlar["golge_gun"]["hedef"] == esikler.GOLGE_ESIK_GUN
    assert satirlar["korner_ayak"]["hedef"] == roi.GATE_MIN_BETS
    assert satirlar["korner_gun"]["hedef"] == roi.GATE_MIN_DAYS
    assert satirlar["korner_lig_gun"]["hedef"] == roi.GATE_MIN_DAYS
    assert satirlar["loo_mac"]["hedef"] == roi.GATE_MIN_MATCHES
    assert satirlar["loo_gun"]["hedef"] == roi.GATE_MIN_DAYS
    assert satirlar["alt_mac"]["hedef"] == roi.GATE_MIN_MATCHES
    assert satirlar["alt_gun"]["hedef"] == roi.GATE_MIN_DAYS
    # her satir tam alan kumesini tasir (SPA tipi ve panel serilestirmesi)
    beklenen = {"grup_kod", "grup", "anahtar", "ad", "deger", "hedef", "oran",
                "durum", "birim", "kaynak", "not", "metin"}
    for s in satirlar.values():
        assert set(s) == beklenen, s["anahtar"]
        assert s["durum"] in ("dolu", "bekliyor", "olculemedi", "bilgi")
        assert s["grup_kod"] in esikler.GRUPLAR


def test_esikler_kaynakta_SABITTEN_okunur_elle_yazilmaz():
    """Degerler esit oldugu surece bir onceki test elle yazilmis 100/300'u
    yakalayamaz (korner_sinavi kilidinin ayni sinifi); kaynak metni de
    aranir — sabit degisince kod kendiliginden izler."""
    kod = Path(esikler.__file__).read_text(encoding="utf-8")
    for ad in ("roi.GATE_MIN_BETS", "roi.GATE_MIN_DAYS", "roi.GATE_MIN_MATCHES",
               "monitor.MIN_LOGLOSS_N"):
        assert ad in kod, f"{ad} kaynakta okunmuyor — elle yazilmis olabilir"
    for yasak in ("hedef=300", "hedef=100", "hedef=150", ", 300,", ", 100,"):
        assert yasak not in kod, f"elle yazilmis esik: {yasak}"


def test_ascii_katla_turkce_harfleri_katlar():
    assert esikler.ascii_katla("Sonuçlanmış ayak — İY/MS ölçüldü") == \
        "Sonuclanmis ayak — IY/MS olculdu"


def test_golge_esigi_RAPORUN_CUMLESIYLE_ayni():
    """Esik bir raporun son satirlarindan gelir (raporlar/ doktrini: anin
    kaniti, geriye donuk duzeltilmez). Sabit rapordan sapamaz.

    >>> DAGITILAN ARTEFAKTTA `raporlar/` YOKTUR ve bu BILINCLIDIR
    (build_deploy_artifact.DENIED_PARTS). Atlama sarti DIZIN yokluguna
    baglidir, DOSYA yokluguna DEGIL — aksi halde raporu silmek testi
    sessizce "atlanmis" yapardi (2026-09-02 korner protokolu dersi; bu test
    ilk yazimda ayni tuzaga dustu ve 2026-09-03 dagitimini staging'de
    dusurdu — canliya dokunulmadi).
    """
    raporlar = Path(__file__).resolve().parents[1] / "raporlar"
    if not raporlar.is_dir():
        pytest.skip("raporlar/ dagitim artefaktinda YOK (DENIED_PARTS) — "
                    "kilit depo agacinda ve CI'da calisir")
    # 2026-09-05: esik 200/20 (rapor 08-24 §7) DOLDU, ucuncu kosum yapildi ve
    # Hakan onayiyla 400/40'a tasindi — kilit artik 09-05 raporunun §7'sini
    # okur. Eski rapor degistirilmedi (anin kaniti); kilidin hedefi tasindi.
    rapor = (raporlar / "golge_defter_analizi_2026-09-05.md").read_text(
        encoding="utf-8")
    assert f"≥{esikler.GOLGE_ESIK_AYAK}" in rapor
    assert f"≥{esikler.GOLGE_ESIK_GUN} maç günü" in rapor
    # sabitin gercekten tasindigini da kilitle: eski sayi geri gelemez
    assert (esikler.GOLGE_ESIK_AYAK, esikler.GOLGE_ESIK_GUN) == (400, 40)


# ---- golge siniflandiricisi ------------------------------------------------

def test_golge_sinifi_arastirma_betigiyle_TEK_KAYNAK():
    """arastirma/golge_defter_analiz.gate_class etiketleri buradan turetir;
    dal sirasi (once EV tavani) ve market ayrimi ayni olmali."""
    from arastirma import golge_defter_analiz as g

    ust = value.MAX_EV + 0.01
    lig_disi = next(lg for lg in ("E0", "F1", "T1", "ZZ")
                    if lg not in value.TOTALS_VALUE_LEAGUES)
    lig_ici = sorted(value.TOTALS_VALUE_LEAGUES)[0]
    assert esikler.golge_sinifi("E0", "1x2", 3.0, ust) == "ev-tavani"
    assert esikler.golge_sinifi("E0", "1x2", 3.0, 0.05) == "1x2-fiyat-tavani"
    assert esikler.golge_sinifi(lig_disi, "totals", 3.0, 0.05) == "totals-lig-kapisi"
    assert esikler.golge_sinifi(lig_ici, "totals", 3.0, 0.05) == "totals-fiyat-tavani"
    assert esikler.golge_sinifi("E0", "corners", 3.0, 0.05) == "korner-lig-kapisi"
    assert esikler.golge_sinifi("E0", "btts", 3.0, 0.05) == "market-kupon-disi"
    # betigin etiketleri AYNI dallardan gecer
    assert g.gate_class("E0", "1x2", 3.0, ust).startswith("EV tavan")
    assert g.gate_class("E0", "1x2", 3.0, 0.05).startswith("1X2 fiyat tavan")
    assert g.gate_class("E0", "btts", 3.0, 0.05) == "Market kupon dışı (btts)"


def test_golge_esik_sayaci_yalniz_ELENEN_ve_SONUCLANMIS(conn):
    """Nobetin olcumuyle ayni evren: tradeable=1 satirlar ve sonucu
    yazilmamis maclar sayilmaz; EV tavanina takilan 1X2 satiri 1X2 tavan
    sinifina DEGIL EV sinifina gider (ilk elle olcumun 223 hatasi)."""
    m1 = _mac(conn, "E0", 3, "A", "B")
    m2 = _mac(conn, "E0", 2, "C", "D")
    m3 = _mac(conn, "E0", 1, "E", "F", skor=False)      # sonuc yok -> bekleyen
    _golge(conn, m1, "1x2", 2.6, 0.05, 0)                # sinif: 1x2 tavan
    _golge(conn, m2, "1x2", 2.6, 0.05, 0)                # sinif: 1x2 tavan
    _golge(conn, m3, "1x2", 2.6, 0.05, 0)                # bekleyen
    conn.execute("""INSERT INTO shadow_picks (recorded_at, match_id, league,
                        market, outcome, price, bookmaker, p_model, p_market,
                        p_est, ev, tradeable)
                    VALUES ('2026-09-01T06:00:00Z', ?, 'E0', 'totals',
                            'over2.5', 1.9, 'b', 0.6, 0.5, 0.55, 0.04, 1)""",
                 (m1,))                                   # tradeable=1: sayilmaz
    conn.execute("""INSERT INTO shadow_picks (recorded_at, match_id, league,
                        market, outcome, price, bookmaker, p_model, p_market,
                        p_est, ev, tradeable)
                    VALUES ('2026-09-01T06:00:00Z', ?, 'E0', '1x2', 'D', 1.9,
                            'b', 0.6, 0.5, 0.55, ?, 0)""",
                 (m2, value.MAX_EV + 0.05))               # EV tavani sinifi
    conn.commit()
    g = esikler.golge_esik_sayaci(conn)
    assert g["sonuclanmis"] == 4 and g["elenen"] == 3 and g["bekleyen"] == 1
    assert g["ayak"] == 2 and g["mac_gunu"] == 2
    assert g["siniflar"]["ev-tavani"]["ayak"] == 1
    assert g["esik_dolu"] is False


# ---- LOO K2 sayaci: betikle parity ----------------------------------------

def _loo_satir(mid, lig, market, outcome, price, ev, ev_loo, *, p_loo=0.5):
    return {"recorded_at": "2026-09-03T06:00:00Z", "match_id": mid,
            "market": market, "outcome": outcome, "league": lig,
            "kickoff": "2026-09-03T19:00:00Z", "p_model": 0.55,
            "p_market": 0.5, "p_market_loo": p_loo, "n_loo": 6,
            "price": price, "bookmaker": "b", "ev": ev, "ev_loo": ev_loo}


def test_loo_K2_sayaci_loo_sinavi_EVRENIYLE_birebir(conn, tmp_path):
    """Panonun K2 satiri, dondurulmus betigin K2 evreniyle BIREBIR.

    Bulgu (2026-09-07 protokol-esik-nobeti): pano yalniz K1'i basiyordu ve
    ikisi de DOLU oldugu icin "esikler doldu" diye okunabiliyordu — oysa
    betik K2 eksik oldugu icin EKSIK diyordu. Kilit, iki tanimin ayrisma
    ihtimalini kapatir (korner parity testinin ikizi).
    """
    from arastirma import loo_sinavi

    m1 = _mac(conn, "E0", 4, "A", "B")
    m2 = _mac(conn, "E0", 2, "C", "D")
    m3 = _mac(conn, "SP1", 2, "E", "F")
    m4 = _mac(conn, "E0", 1, "G", "H", skor=False)   # sonuclanmamis
    conn.commit()
    pd.DataFrame([
        # K2: LOO EV'si acar, yerlesik EV kapida kalir (ev < 0.02)
        _loo_satir(m1, "E0", "1x2", "H", 1.9, 0.01, 0.05),
        _loo_satir(m3, "SP1", "totals", "over2.5", 1.9, 0.00, 0.06),
        # ikisinde de acik -> kiyas kolu, K2 DEGIL
        _loo_satir(m2, "E0", "1x2", "H", 1.9, 0.05, 0.05),
        # LOO fiyat tavanini asiyor -> _tradeable False, K2 DEGIL
        _loo_satir(m2, "E0", "1x2", "A", 3.5, 0.01, 0.09),
        # p_market_loo bos (fail-closed) -> evren disi
        _loo_satir(m1, "E0", "1x2", "A", 1.9, 0.01, 0.05, p_loo=None),
        # market evreni disi
        _loo_satir(m1, "E0", "corners", "over9.5", 1.9, 0.01, 0.05),
        # sonuclanmamis mac -> ic birlesimde duser
        _loo_satir(m4, "E0", "1x2", "H", 1.9, 0.01, 0.05),
    ]).to_csv(tmp_path / value.LOO_OLCUM_DOSYA, index=False)

    bizim = esikler.loo_defter_sayaci(conn, tmp_path)
    onun = loo_sinavi.evren_kur(
        conn, pd.read_csv(tmp_path / value.LOO_OLCUM_DOSYA))["sayac"]

    assert bizim["k2_satir"] == onun["k2_satir"]
    assert bizim["k2_mac_gunu"] == onun["k2_mac_gunu"]
    # evren gercekten ayirt ediyor (parity bos kumede de saglanirdi)
    assert bizim["k2_satir"] == 2 and bizim["k2_mac_gunu"] == 2


def test_pano_K2_satirlarini_BASAR_ve_K1_ile_bagimsizdir(conn, tmp_path):
    """K1 DOLU + K2 EKSIK hali panoda GORUNUR (nobet bulgusunun kalici
    karsiligi): dort satirin dordu de basilir, esikler donmus sabitlerden."""
    m1 = _mac(conn, "E0", 4, "A", "B")
    conn.commit()
    pd.DataFrame([_loo_satir(m1, "E0", "1x2", "H", 1.9, 0.05, 0.05)]).to_csv(
        tmp_path / value.LOO_OLCUM_DOSYA, index=False)

    satirlar = {s["anahtar"]: s for s in
                esikler.kanit_esikleri(conn, veri_dizini=tmp_path)
                if s["grup_kod"] == esikler.GRUP_LOO}
    assert set(satirlar) == {"loo_mac", "loo_gun", "loo_k2_satir", "loo_k2_gun"}
    assert satirlar["loo_k2_satir"]["hedef"] == roi.GATE_MIN_BETS
    assert satirlar["loo_k2_gun"]["hedef"] == roi.GATE_MIN_DAYS
    # kiyas kolundaki tek satir K2'yi DOLDURMAZ -> K1 dolu, K2 bekliyor
    assert satirlar["loo_k2_satir"]["deger"] == 0
    assert satirlar["loo_k2_satir"]["durum"] == "bekliyor"


def test_loo_defteri_BOZUKSA_K2_satiri_dusmez(conn, tmp_path):
    # kolon sayisi satirdan satira degisiyor -> pandas ParserError
    (tmp_path / value.LOO_OLCUM_DOSYA).write_text(
        "a,b,c\n1,2\n3,4,5,6,7\n", encoding="utf-8")
    satirlar = {s["anahtar"]: s for s in
                esikler.kanit_esikleri(conn, veri_dizini=tmp_path)
                if s["grup_kod"] == esikler.GRUP_LOO}
    assert satirlar["loo_k2_satir"]["durum"] == "olculemedi"


def test_K2_market_evreni_VARSAYIMI(conn):
    """LOO_MARKETLER suzgecinin bugun gereksiz oldugu VARSAYIMINI kilitler.

    K2'ye yalniz `_tradeable`i gecen VE `_leg_won`un 5 argumanla cozdugu
    market ulasabilir; olculdu (2026-09-07) — bu kume {1x2, totals}. Suzgec
    o yuzden savunma amaclidir (mutasyonda esdeger cikti). Yeni bir market
    ikisini birden saglar hale gelirse burasi kirilir ve K2 evreninin
    betikle hala ortustugu ELDEN dogrulanmalidir.
    """
    from odds_sim.settle import _leg_won
    from odds_sim.value import _tradeable

    ornek = {"1x2": "H", "totals": "over2.5", "corners": "over9.5",
             "cards": "over4.5", "btts": "yes", "ht_1x2": "H",
             "ht_ft": "1/1", "alt_totals": "over3.5"}
    ulasan = {m for m, oc in ornek.items()
              if any(_tradeable(lg, m, 1.9, 0.05) for lg in value.ACTIVE_LEAGUES)
              and _leg_won(m, oc, 2, 1, "H") is not None}
    assert ulasan == set(esikler.LOO_MARKETLER), ulasan


# ---- korner protokolu sayaci: betikle parity ------------------------------

def test_korner_sayaci_korner_sinavi_EVRENIYLE_birebir(conn, tmp_path):
    from arastirma import korner_sinavi

    m1 = _mac(conn, "SP1", 4, "A", "B")
    m2 = _mac(conn, "SP1", 2, "C", "D")
    m3 = _mac(conn, "I1", 2, "E", "F")
    _kupon_ayagi(conn, m1, "corners", "won")
    _kupon_ayagi(conn, m2, "corners", "lost")
    _kupon_ayagi(conn, m3, "corners", None)               # sonuclanmamis
    _kupon_ayagi(conn, m3, "corners", "won", source="manual")  # auto degil
    _kupon_ayagi(conn, m2, "totals", "won")               # korner degil
    conn.commit()
    # pin defteri: biri evren ici (n_tam_kume dolu), biri disi
    yol = tmp_path / value.KORNER_PIN_DOSYA
    pd.DataFrame([
        {"recorded_at": "2026-09-03T06:00:00Z", "match_id": m1, "league": "SP1",
         "kickoff": "2026-09-03T19:00:00Z", "n_tam_kume": 8},
        {"recorded_at": "2026-09-03T06:00:00Z", "match_id": m2, "league": "SP1",
         "kickoff": "2026-09-04T19:00:00Z", "n_tam_kume": None},
    ]).to_csv(yol, index=False)

    bizim = esikler.korner_protokol_sayaci(conn, tmp_path)
    onun = korner_sinavi._evren(conn, korner_sinavi._pin_defteri(str(yol)))
    for k in ("korner_ayak_toplam", "korner_ayak_sonuclanmis",
              "korner_mac_gunu", "lig_mac_gunu", "pin_satir", "pin_mac_gunu",
              "pin_lig"):
        assert bizim[k] == onun[k], k
    assert bizim["korner_ayak_sonuclanmis"] == 2
    assert bizim["lig_mac_gunu"] == {"SP1": 2}
    # I1'in ayagi yok -> lig basina esik icin en dusuk lig 0 (yokluk esik
    # doldurmaz)
    assert bizim["lig_min_gun"] == 0
    assert bizim["pin_satir"] == 1 and bizim["pin_lig"] == ["SP1"]


# ---- defter dosyalari: LOO ve alt totals ----------------------------------

def test_loo_sayaci_p_loo_DOLU_ve_SONUCLANMIS_maclari_sayar(conn, tmp_path):
    m1 = _mac(conn, "E0", 3, "A", "B")
    m2 = _mac(conn, "E0", 2, "C", "D")
    m3 = _mac(conn, "E0", 1, "E", "F", skor=False)
    conn.commit()
    satirlar = [
        {"match_id": m1, "league": "E0", "kickoff": "x", "market": "1x2",
         "outcome": "H", "p_model": 0.5, "p_market": 0.45,
         "p_market_loo": 0.47, "n_loo": 5, "price": 2.1, "bookmaker": "b",
         "ev": 0.0, "ev_loo": 0.01},
        {"match_id": m1, "league": "E0", "kickoff": "x", "market": "1x2",
         "outcome": "D", "p_model": 0.3, "p_market": 0.3,
         "p_market_loo": None, "n_loo": 2, "price": 3.4, "bookmaker": "b",
         "ev": 0.0, "ev_loo": None},                     # fail-closed None
        {"match_id": m2, "league": "E0", "kickoff": "x", "market": "totals",
         "outcome": "over2.5", "p_model": 0.5, "p_market": 0.5,
         "p_market_loo": 0.52, "n_loo": 6, "price": 1.9, "bookmaker": "b",
         "ev": 0.0, "ev_loo": 0.0},
        {"match_id": m3, "league": "E0", "kickoff": "x", "market": "totals",
         "outcome": "over2.5", "p_model": 0.5, "p_market": 0.5,
         "p_market_loo": 0.52, "n_loo": 6, "price": 1.9, "bookmaker": "b",
         "ev": 0.0, "ev_loo": 0.0},                       # sonuc yok
    ]
    assert value.loo_yaz(satirlar, tmp_path / value.LOO_OLCUM_DOSYA) == 4
    s = esikler.loo_defter_sayaci(conn, tmp_path)
    assert s["var"] and s["satir"] == 4 and s["loo_dolu"] == 3
    assert s["mac"] == 3 and s["sonuclanmis_mac"] == 2 and s["mac_gunu"] == 2


def test_alt_totals_sayaci_EVREN_model_satiri_ister(conn, tmp_path):
    from odds_sim.odds_api import ALT_TOTALS_DB_MARKET

    m1 = _mac(conn, "E0", 3, "A", "B")
    m2 = _mac(conn, "E0", 1, "C", "D", skor=False)
    m3 = _mac(conn, "E0", 2, "E", "F")                    # merdivenli, modelsiz
    for mid in (m1, m2, m3):
        for b in ("b1", "b2", "b3"):
            for o, p in (("over2.5", 1.9), ("under2.5", 1.9), ("over3.5", 2.8)):
                db.insert_odds(conn, mid, b, ALT_TOTALS_DB_MARKET, o, p,
                               "2026-09-02T06:00:00Z")
    db.insert_odds(conn, m1, "b1", "totals", "over2.5", 1.9,
                   "2026-09-02T06:00:00Z")               # bulk: sayilmaz
    conn.commit()
    # model defteri YOK -> evren 0 (kolon dogumu kurali), bilgi sayaclari dolu
    a = esikler.alt_totals_sayaci(conn, tmp_path)
    assert a["mac"] == 3 and a["satir"] == 27
    assert a["sonuclanmis_mac"] == 2 and a["mac_gunu"] == 2
    assert a["evren_mac"] == 0 and a["modelli_mac"] == 0
    assert a["buro_medyan"] == 3.0
    # model satiri m1 ve m2 icin var -> evren yalniz SONUCLANMIS m1
    pd.DataFrame({"recorded_at": ["x", "x"], "match_id": [m1, m2]}).to_csv(
        tmp_path / value.ALT_TOTALS_MODEL_DOSYA, index=False)
    a = esikler.alt_totals_sayaci(conn, tmp_path)
    assert a["modelli_mac"] == 2 and a["evren_mac"] == 1
    assert a["evren_mac_gunu"] == 1
    satirlar = {s["anahtar"]: s for s in esikler.kanit_esikleri(conn, tmp_path)}
    assert satirlar["alt_mac"]["deger"] == 1
    assert "model satırlı 2" in satirlar["alt_mac"]["not"]


def test_defter_YOKKEN_ve_BOZUKKEN_pano_dusmez(conn, tmp_path):
    satirlar = {s["anahtar"]: s for s in esikler.kanit_esikleri(conn, tmp_path)}
    assert satirlar["loo_mac"]["durum"] == "olculemedi"
    assert satirlar["loo_mac"]["metin"] == "defter yok"
    assert satirlar["korner_pin"]["durum"] == "bilgi"
    # bicimce bozuk defter (satir alan sayisi baslikla uyusmuyor)
    (tmp_path / value.LOO_OLCUM_DOSYA).write_text(
        "recorded_at,match_id,p_market_loo\n2026,1,0.5,FAZLA,ALAN\n\"acik\n",
        encoding="utf-8")
    (tmp_path / value.KORNER_PIN_DOSYA).write_text("\"bozuk\n", encoding="utf-8")
    satirlar = {s["anahtar"]: s for s in esikler.kanit_esikleri(conn, tmp_path)}
    assert satirlar["loo_mac"]["durum"] == "olculemedi"
    assert satirlar["loo_mac"]["metin"] == "defter biçimce bozuk"
    assert satirlar["korner_pin"]["metin"].startswith("0 satır")


# ---- durum ve ilerleme -----------------------------------------------------

def test_durum_esik_gecince_DOLU_gecmeyince_BEKLIYOR(conn, tmp_path,
                                                     monkeypatch):
    # readiness sahtelenir: sayac mantigi olculur, kapi formulu degil
    hz = {"n": monitor.N_TARGET, "n_target": monitor.N_TARGET,
          "n_distinct": monitor.N_TARGET, "clv_days": 3,
          "clv_days_min": monitor.CLV_MIN_DAYS, "clv_cov": 0.9,
          "clv_cov_min": monitor.CLV_MIN_COVERAGE, "clv_lo": -0.02,
          "clv_ok": False, "logloss": 0.99, "logloss_ok": True,
          "logloss_n": 40, "band": monitor.LOGLOSS_BAND}
    s = {x["anahtar"]: x for x in esikler.kanit_esikleri(conn, tmp_path, hz=hz)}
    assert s["n_auto"]["durum"] == "dolu" and s["n_auto"]["oran"] == 1.0
    assert s["clv_gun"]["durum"] == "bekliyor"
    assert s["clv_gun"]["oran"] == pytest.approx(3 / monitor.CLV_MIN_DAYS)
    assert s["clv_kapsam"]["durum"] == "dolu"
    assert s["clv_alt_sinir"]["durum"] == "bekliyor"
    assert s["clv_alt_sinir"]["oran"] is None          # yuzdesi uydurulmaz
    assert s["logloss"]["durum"] == "dolu"
    assert "kapı kapalı" in s["clv_alt_sinir"]["not"]
    # olculemeyen log-loss: n / MIN_LOGLOSS_N ilerlemesi
    hz2 = dict(hz, logloss=None, logloss_ok=False, logloss_n=12, clv_lo=None)
    s2 = {x["anahtar"]: x for x in esikler.kanit_esikleri(conn, tmp_path, hz=hz2)}
    assert s2["logloss"]["durum"] == "olculemedi"
    assert s2["logloss"]["oran"] == pytest.approx(12 / monitor.MIN_LOGLOSS_N)
    assert s2["clv_alt_sinir"]["metin"] == "aralık kurulamadı"


# ---- monitor ve panel yuzeyleri -------------------------------------------

def test_print_monitor_PANOYU_basar_ve_SONUC_BUYUKLUGU_sizdirmaz(
        conn, capsys, monkeypatch):
    """print_monitor cmd_daily icinden kosar: blok patlarsa rutin duser
    (2026-08-28 FD blogu dersi). Pano sonuc buyuklugu (ROI/CLV farki)
    basmaz — tek bakis kurali (korner_sinavi --evren-kontrol emsali)."""
    monkeypatch.setattr(monitor, "fd_tazelik", lambda c, *a, **k: [])
    monitor.print_monitor(conn)
    cikti = capsys.readouterr().out
    assert "Kanit esikleri (on-kayitli; KAPI DEGIL, sayac)" in cikti
    # monitor ciktisi ASCII'dir: Turkce etiketler ascii_katla'dan gecer
    for grup in esikler.GRUPLAR.values():
        assert f"[{esikler.ascii_katla(grup)}]" in cikti
        assert grup == esikler.ascii_katla(grup) or grup not in cikti
    assert "Sonuclanan otomatik ayak" in cikti
    pano = cikti[cikti.index("Kanit esikleri"):].split("\n=== ")[0]
    for yasak in ("roi", "kelly", "gecti", "kaldi", "ev fark"):
        assert yasak not in pano.lower(), yasak


def test_pano_hatasi_MONITORU_kesmez(conn, capsys, monkeypatch):
    monkeypatch.setattr(monitor, "fd_tazelik", lambda c, *a, **k: [])

    def _patla(*a, **k):
        raise RuntimeError("defter okunamadi")

    monkeypatch.setattr(esikler, "kanit_esikleri", _patla)
    monitor.print_monitor(conn)
    cikti = capsys.readouterr().out
    assert "kanit esikleri panosu alinamadi: defter okunamadi" in cikti
    assert "Off-host yedek" in cikti  # sonraki bloklar kostu


def test_api_veri_yonetimi_esikleri_MONITORLE_AYNI_kumeyle_tasir(
        tmp_path, monkeypatch):
    """Pano 2026-09-05'te /api/ozet'ten /api/veri-yonetimi'ne TASINDI (Hakan:
    kart Veri Yonetimi'nde; yalniz yuzey degisti, esikler.py dokunulmadi).
    Eski uc alani TASIMAZ — okunmayan ikinci bir yuzey sessizce ayrisirdi."""
    from fastapi.testclient import TestClient

    from odds_sim import panel_api

    monkeypatch.setenv("PANEL_AUTH_MODE", "disabled")
    monkeypatch.setenv("PANEL_ALLOW_INSECURE_LOCAL", "1")
    dbp = tmp_path / "t.db"
    c = db.connect(dbp)
    db.init_db(c)
    c.close()
    client = TestClient(panel_api.create_app(db_path=dbp))
    r = client.get("/api/veri-yonetimi")
    assert r.status_code == 200, r.text
    api_satirlar = r.json()["esikler"]
    ozet = client.get("/api/ozet")
    assert ozet.status_code == 200, ozet.text
    assert "esikler" not in ozet.json()
    c = db.connect(dbp)
    try:
        modul = esikler.kanit_esikleri(c, tmp_path)
    finally:
        c.close()
    assert [s["anahtar"] for s in api_satirlar] == [s["anahtar"] for s in modul]
    assert [s["grup_kod"] for s in api_satirlar] == [s["grup_kod"] for s in modul]
    for a, m in zip(api_satirlar, modul):
        assert a["durum"] == m["durum"] and a["hedef"] == m["hedef"]
        assert a["metin"] == m["metin"]


def test_golge_sinifi_izleme_ligi_AYRI_sinif_ve_sayaci_kirletmez(conn):
    """2026-09-05: izleme ligi (value.IZLEME_LEAGUES) satirlari kupona yapisal
    kapali (tradeable=0) gelir; dal sirasi degismeseydi 1X2 satirlari fiyattan
    bagimsiz '1x2-fiyat-tavani' sayilip 400/40 esigini sisirirdi."""
    from arastirma import golge_defter_analiz as g

    lg = value.IZLEME_LEAGUES[0]
    for mk, pr, ev in (("1x2", 1.8, 0.05), ("1x2", 3.0, 0.05),
                       ("totals", 1.9, 0.05), ("1x2", 1.8, value.MAX_EV + 0.05)):
        assert esikler.golge_sinifi(lg, mk, pr, ev) == esikler.GOLGE_IZLEME_SINIF
    assert g.gate_class(lg, "1x2", 1.8, 0.05).startswith("İzleme ligi")
    # aktif ligde dal sirasi DEGISMEDI
    assert esikler.golge_sinifi("E0", "1x2", 1.8, value.MAX_EV + 0.05) == "ev-tavani"
    m1 = _mac(conn, "E0", 3, "A", "B")
    m2 = _mac(conn, lg, 2, "C", "D")
    for mid, lig, pr in ((m1, "E0", 2.6), (m2, lg, 1.8)):
        conn.execute("""INSERT INTO shadow_picks (recorded_at, match_id, league,
                            market, outcome, price, bookmaker, p_model, p_market,
                            p_est, ev, tradeable)
                        VALUES ('2026-09-06T06:00:00Z', ?, ?, '1x2', 'H', ?,
                                'b', 0.6, 0.5, 0.55, 0.05, 0)""", (mid, lig, pr))
    conn.commit()
    s = esikler.golge_esik_sayaci(conn)
    assert s["ayak"] == 1 and s["mac_gunu"] == 1              # yalniz E0 satiri
    assert s["siniflar"][esikler.GOLGE_IZLEME_SINIF]["ayak"] == 1
