"""Korner tek-buro (Pinnacle-referans) paralel olcum defteri (2026-08-28).

Kilitlenen sertler (LOO emsalinin kardesi):
- karar akisina SIFIR etki: value_picks donusu pin_topla verilse de
  verilmese de AYNIDIR; kapilar/EV degismez,
- pin konsensusu YALNIZ PIN_BOOKMAKER'in TAM kumeli fiyatindan kurulur;
  kismi kume fail-closed None'dur,
- olcum LIG KAPISINI ATLAMAZ: CORNER_VALUE_LEAGUES disindaki ligin korner
  satiri deftere de girmez (olcum, kapi degisikligi degildir),
- Nesine iliskilendirmesi quote_open_legs ile AYNI eslestirme kuralini
  kullanir ve cizgi (SOV) BIREBIR eslesir — 8.5 ile 9.5 ayri pazardir.
"""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from odds_sim import db, nesine, value
from odds_sim.model import model_name
from odds_sim.value import _market_consensus_pin


def _group(rows):
    return pd.DataFrame(rows, columns=["bookmaker", "outcome", "price"])


def test_pin_konsensus_pinnacle_tam_kume():
    g = _group([("pinnacle", "over9.5", 1.90), ("pinnacle", "under9.5", 1.90),
                ("mybookieag", "over9.5", 1.85)])
    cons = _market_consensus_pin(g)
    assert cons is not None
    assert abs(sum(cons.values()) - 1.0) < 1e-9
    assert set(cons) == {"over9.5", "under9.5"}


def test_pin_konsensus_pinnacle_yoksa_none():
    g = _group([("mybookieag", "over9.5", 1.85),
                ("mybookieag", "under9.5", 1.85)])
    assert _market_consensus_pin(g) is None


def test_pin_konsensus_kismi_kume_fail_closed():
    # Pinnacle yalniz over'i fiyatlamis: kismi kumeden olasilik UYDURULMAZ
    g = _group([("pinnacle", "over9.5", 1.90),
                ("mybookieag", "over9.5", 1.85),
                ("mybookieag", "under9.5", 1.85)])
    assert _market_consensus_pin(g) is None


def _kur(conn, league="I1", korner_burolar=("pinnacle",)):
    """1x2 (4 buro, konsensus kurulur) + korner (tek buro) fiksturu."""
    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    mid = db.upsert_match(conn, league=league,
                          match_date=(now + timedelta(hours=6)).strftime(fmt),
                          home_team="Ev", away_team="Dep",
                          status="scheduled", source="test")
    fetched = (now - timedelta(hours=1)).strftime(fmt)
    for b in ("b1", "b2", "b3", "b4"):
        for o, p in (("H", 2.0), ("D", 3.5), ("A", 4.0)):
            db.insert_odds(conn, mid, b, "1x2", o, p, fetched)
    for b in korner_burolar:
        for o, p in (("over9.5", 1.90), ("under9.5", 1.90)):
            db.insert_odds(conn, mid, b, "corners", o, p, fetched)
    etiket = model_name(league)
    for o, p in (("H", 0.55), ("D", 0.25), ("A", 0.20),
                 ("over9.5", 0.55), ("under9.5", 0.45)):
        market = "1x2" if o in ("H", "D", "A") else "corners"
        db.upsert_prediction(conn, mid, market, o, p, etiket,
                             now.strftime(fmt))
    conn.commit()
    return mid


def test_value_picks_pin_toplar_ve_donus_degismez(conn):
    mid = _kur(conn)
    duz = value.value_picks(conn, "I1", min_ev=-1.0)
    pin: list = []
    ile = value.value_picks(conn, "I1", min_ev=-1.0, pin_topla=pin)
    # KARAR AKISINA SIFIR ETKI (LOO emsalindeki ayni sozlesme; odds_age_h
    # cagri aninin duvar saatinden hesaplanir, yakinlikla dogrulanir)
    pd.testing.assert_frame_equal(duz.drop(columns=["odds_age_h"]),
                                  ile.drop(columns=["odds_age_h"]))
    assert (ile["odds_age_h"] - duz["odds_age_h"]).abs().max() < 0.01
    # picks'te korner YOK (tek buro < MIN_BOOKMAKERS) ama defterde VAR
    assert not (duz["market"] == "corners").any()
    assert len(pin) == 2 and {r["match_id"] for r in pin} == {mid}
    kayit = {r["outcome"]: r for r in pin}
    assert kayit["over9.5"]["p_pin"] is not None
    assert kayit["over9.5"]["ev_pin"] is not None
    assert kayit["over9.5"]["n_bookmakers"] == 1
    assert kayit["over9.5"]["konsensus_kuruldu"] is False
    assert kayit["over9.5"]["price_pin"] == 1.90
    assert kayit["over9.5"]["line"] == "9.5"
    assert isinstance(kayit["over9.5"]["tradeable_pin"], bool)
    # 1x2 satirlari pin defterine GIRMEZ (olcumun kapsami korner)
    assert all(r["market"] == "corners" for r in pin)


def test_pin_pinnacle_yokken_satir_yine_yazilir(conn):
    # fiyati baska buro veriyorsa p_pin None ama satir kaydedilir —
    # "Pinnacle yokken korner fiyati kimden geliyor" da olcumun parcasi
    _kur(conn, korner_burolar=("mybookieag",))
    pin: list = []
    value.value_picks(conn, "I1", min_ev=-1.0, pin_topla=pin)
    assert len(pin) == 2
    assert all(r["p_pin"] is None and r["ev_pin"] is None for r in pin)
    assert all(r["price_pin"] is None for r in pin)


def test_pin_lig_kapisini_atlamaz(conn):
    # E0 CORNER_VALUE_LEAGUES'te degil: korner satirlari taramadan once
    # dusuyor ve OLCUM DEFTERI DE ALMAZ — paralel olcum kapi degisikligi
    # degildir, kapinin acacagi evreni degil MEVCUT kapili evreni olcer
    _kur(conn, league="E0")
    pin: list = []
    value.value_picks(conn, "E0", min_ev=-1.0, pin_topla=pin)
    assert pin == []


# --- Sema evrimi (2026-09-02 canli kusuru) --------------------------------
# Bu blogun VAR OLMA SEBEBI: yukaridaki "append_ve_baslik" testi (ve
# test_loo_olcum.py'deki kardesi) defteri IKI KEZ AYNI SEMAYLA yaziyor,
# yani "baslik tekrarlanmiyor"u kilitliyor ama SEMA EVRIMINI hic gormuyor.
# Kusur tam o kor noktada yasandi: korner pin defterine alti kolon eklendi,
# canli dosyanin basligi 21 kolonda kaldi, yeni satirlar 27 alanli dusup
# dosyayi ayristirilamaz yapti ve bu ancak defteri OKUYAN sinav betigi
# kosunca gorunecekti. "Test geciyor" ile "test olcuyor" ayri seylerdir.

def _oku(yol):
    return pd.read_csv(yol)


def test_defter_KOLON_EKLENINCE_dosya_AYRISTIRILABILIR_kalir(tmp_path):
    """Canli kusurun BIREBIR uretimi: kolonlar buyuyunce defter okunur kalmali."""
    yol = tmp_path / "pin.csv"
    value.korner_pin_yaz([{"match_id": 1, "n_bookmakers": 2, "ev_pin": 0.1}], yol=yol)
    # yeni sema: iki kolon ARAYA girer (sona degil — hiza kaymasi da sinanir)
    value.korner_pin_yaz([{"match_id": 2, "n_bookmakers": 3,
                           "n_tam_kume": 6, "cekim_bolgeleri": "eu,us",
                           "ev_pin": 0.2}], yol=yol)
    df = _oku(yol)                      # eski kodda ParserError atardi
    assert list(df.columns) == ["recorded_at", "match_id", "n_bookmakers",
                                "n_tam_kume", "cekim_bolgeleri", "ev_pin"]
    assert len(df) == 2
    # eski satirin DEGERLERI korunur, yeni kolonlari BOS (deger uydurulmaz)
    eski = df[df["match_id"] == 1].iloc[0]
    assert eski["n_bookmakers"] == 2 and eski["ev_pin"] == 0.1
    assert pd.isna(eski["n_tam_kume"]) and pd.isna(eski["cekim_bolgeleri"])
    # yeni satir dogru kolonlara oturur (hiza kaymasi yok)
    yeni = df[df["match_id"] == 2].iloc[0]
    assert yeni["n_tam_kume"] == 6 and yeni["cekim_bolgeleri"] == "eu,us"
    assert yeni["ev_pin"] == 0.2


def test_defter_gocunde_EVREN_SINIRI_kolonu_BOS_kalir(tmp_path):
    """Goc eski satirlari sinav evrenine SOKMAZ.

    Korner sinav protokolu evreni `n_tam_kume` DOLU satirlar diye tanimlar
    (arastirma/korner_sinavi.py::_pin_defteri). Goc o kolona deger yazsaydi
    on-kayitli evren sinirini geriye donuk genisletirdi.
    """
    yol = tmp_path / "pin.csv"
    for i in range(3):
        value.korner_pin_yaz([{"match_id": i, "konsensus_kuruldu": False}], yol=yol)
    value.korner_pin_yaz([{"match_id": 9, "konsensus_kuruldu": True,
                           "n_tam_kume": 7}], yol=yol)
    df = _oku(yol)
    assert df["n_tam_kume"].notna().sum() == 1          # yalniz YENI satir
    assert df.loc[df["n_tam_kume"].notna(), "match_id"].tolist() == [9]


def test_defter_KOLON_KAYBOLURSA_eski_defter_KORUNUR_silinmez(tmp_path):
    """Kolon kaybi bir sema HATASI olabilir: tahmin edilmez, yana alinir."""
    yol = tmp_path / "pin.csv"
    value.korner_pin_yaz([{"a": 1, "b": 2}], yol=yol)
    value.korner_pin_yaz([{"a": 3}], yol=yol)           # 'b' kayboldu
    yedekler = list(tmp_path.glob("pin.csv.bak-sema-*"))
    assert len(yedekler) == 1, "eski defter korunmadi"
    eski = _oku(yedekler[0])
    assert list(eski.columns) == ["recorded_at", "a", "b"] and len(eski) == 1
    yeni = _oku(yol)                                     # temiz baslik
    assert list(yeni.columns) == ["recorded_at", "a"] and len(yeni) == 1


def test_defter_BOZUK_dosyayi_TAHMIN_ETMEZ_yana_alir(tmp_path):
    """Zaten bozulmus defter (satir alan sayisi baslikla uyusmuyor).

    Alan tasima ilk N alani okuyup fazlasini SESSIZCE atardi — veri kaybi.
    """
    yol = tmp_path / "pin.csv"
    yol.write_text("recorded_at,a\n2026-01-01T00:00:00Z,1,FAZLADAN\n",
                   encoding="utf-8")
    value.korner_pin_yaz([{"a": 5, "b": 6}], yol=yol)
    yedekler = list(tmp_path.glob("pin.csv.bak-sema-*"))
    assert len(yedekler) == 1
    assert "FAZLADAN" in yedekler[0].read_text(encoding="utf-8")
    df = _oku(yol)
    assert list(df.columns) == ["recorded_at", "a", "b"] and len(df) == 1


def test_loo_defteri_de_AYNI_sema_korumasini_kullanir(tmp_path):
    """loo_yaz ayni kaliba sahipti; biri duzeltilip oteki unutulmasin."""
    yol = tmp_path / "loo.csv"
    value.loo_yaz([{"match_id": 1, "p_market": 0.5}], yol=yol)
    value.loo_yaz([{"match_id": 2, "p_market": 0.5, "n_loo": 4}], yol=yol)
    df = _oku(yol)
    assert list(df.columns) == ["recorded_at", "match_id", "p_market", "n_loo"]
    assert len(df) == 2 and pd.isna(df.iloc[0]["n_loo"])


def test_BAYAT_header_not_exists_kalibi_GERI_GELMEZ():
    """Circir: iki defter yazicisi da ham `header=not hedef.exists()` YAZAMAZ.

    Kusurun tam kaynagi o ifadeydi; yeniden yazilirsa sessizce geri gelirdi.
    Tarama YORUM VE DIZGELERI DISLAR — ilk yazimda bu test kendi
    aciklamasini yakalayip yanlis alarm verdi ("kilit kendi kuyrugunu
    isirir", makas kilidinin dersi).
    """
    import io
    import tokenize
    from pathlib import Path as _P

    kaynak = _P(value.__file__).read_text(encoding="utf-8")
    kod = "".join(
        tok.string for tok in
        tokenize.generate_tokens(io.StringIO(kaynak).readline)
        if tok.type not in (tokenize.COMMENT, tokenize.STRING))
    assert "header=nothedef.exists()" not in kod.replace(" ", ""), (
        "sema-guvenli yazici atlandi — bkz. value._defter_yaz")


def test_HER_IKI_defter_yazicisi_da_ORTAK_yardimciyi_kullanir():
    """Biri duzeltilip oteki unutulmasin (loo_yaz ayni kaliba sahipti)."""
    from pathlib import Path as _P

    kaynak = _P(value.__file__).read_text(encoding="utf-8")
    for fn in ("loo_yaz", "korner_pin_yaz"):
        govde = kaynak.split("def %s(" % fn)[1].split("\ndef ")[0]
        assert "_defter_yaz(" in govde, "%s ortak yaziciyi kullanmiyor" % fn

def test_korner_pin_yaz_append_ve_baslik(tmp_path):
    yol = tmp_path / "pin.csv"
    n1 = value.korner_pin_yaz([{"a": 1, "b": 2}], yol=yol)
    n2 = value.korner_pin_yaz([{"a": 3, "b": 4}], yol=yol)
    assert (n1, n2) == (1, 1)
    df = pd.read_csv(yol)
    assert len(df) == 2 and "recorded_at" in df.columns
    assert value.korner_pin_yaz([], yol=yol) == 0
    assert len(pd.read_csv(yol)) == 2


# --- Nesine iliskilendirmesi ---------------------------------------------

def _ms(h, x, a, mbs=1):
    return {"MTID": 1, "SOV": 0.0, "MBS": mbs,
            "OCA": [{"N": 1, "O": h}, {"N": 2, "O": x}, {"N": 3, "O": a}]}


def _korner(line, alt, ust, mbs=1):
    # N yonu 2026-08-28'de olculdu: N=1=Alt, N=2=Ust (TOTALS_N ile ayni)
    return {"MTID": nesine.KORNER_MTID, "SOV": line, "MBS": mbs,
            "OCA": [{"N": 1, "O": alt}, {"N": 2, "O": ust}]}


def _event(hn, an, d="15.08.2026", markets=None):
    return {"TYPE": 1, "GT": 1, "HN": hn, "AN": an, "D": d,
            "MA": markets if markets is not None else
            [_ms(2.0, 3.4, 3.6)]}


def _bulletin(events):
    dolgu = [_event(f"Ev{i}", f"Dep{i}") for i in range(25)]
    return {"sg": {"EA": events + dolgu}}


def _satir(outcome="over9.5", home="Arsenal", away="Chelsea",
           kickoff="2026-08-15T19:00:00Z", market="corners"):
    return {"market": market, "kickoff": kickoff, "home": home, "away": away,
            "outcome": outcome, "nesine_oran": None, "nesine_mbs": None,
            "nesine_durum": None}


def test_korner_fiyatla_esler_mbs_ve_yon():
    b = _bulletin([_event("Arsenal", "Chelsea",
                          markets=[_ms(2.0, 3.4, 3.6),
                                   _korner(9.5, 1.70, 1.60, mbs=2)])])
    satirlar = [_satir("over9.5"), _satir("under9.5")]
    stats = nesine.korner_fiyatla(b, satirlar)
    assert stats["fiyatlanan"] == 2
    # over -> N=2 (Ust), under -> N=1 (Alt); ters cevrilirse EV olcumu
    # sessizce yanlis fiyattan kurulur
    assert satirlar[0]["nesine_oran"] == 1.60
    assert satirlar[1]["nesine_oran"] == 1.70
    assert satirlar[0]["nesine_mbs"] == 2
    assert satirlar[0]["nesine_durum"] == "ok"


def test_korner_fiyatla_cizgi_birebir_eslesir():
    # bultende yalniz 9.5 var; 8.5 satiri komsu cizgiden FIYAT ALMAZ
    b = _bulletin([_event("Arsenal", "Chelsea",
                          markets=[_ms(2.0, 3.4, 3.6),
                                   _korner(9.5, 1.70, 1.60)])])
    satirlar = [_satir("over8.5")]
    stats = nesine.korner_fiyatla(b, satirlar)
    assert stats["fiyatlanan"] == 0 and stats["cizgi_yok"] == 1
    assert satirlar[0]["nesine_oran"] is None
    assert satirlar[0]["nesine_durum"] == "cizgi-yok"


def test_korner_fiyatla_market_yok_ve_eslesmeyen():
    b = _bulletin([_event("Arsenal", "Chelsea")])  # korner marketi yok
    s1, s2 = _satir(), _satir(home="Bilinmeyen", away="Takim")
    stats = nesine.korner_fiyatla(b, [s1, s2])
    assert stats["market_yok"] == 1 and stats["eslesmeyen"] == 1
    assert s1["nesine_durum"] == "market-yok"
    assert s2["nesine_durum"] == "eslesmedi"


def test_korner_fiyatla_marj_sigortasi():
    # MS marji bandin disinda (bozuk kayit) -> korner fiyati OKUNMAZ
    b = _bulletin([_event("Arsenal", "Chelsea",
                          markets=[_ms(1.01, 1.01, 1.01),
                                   _korner(9.5, 1.70, 1.60)])])
    satirlar = [_satir()]
    stats = nesine.korner_fiyatla(b, satirlar)
    assert stats["marj_disi"] == 1 and satirlar[0]["nesine_oran"] is None


def test_korner_fiyatla_belirsiz_eslesme_yazilmaz():
    ayni = [_ms(2.0, 3.4, 3.6), _korner(9.5, 1.70, 1.60)]
    b = _bulletin([_event("Arsenal", "Chelsea", markets=ayni),
                   _event("Arsenal", "Chelsea", d="16.08.2026", markets=ayni)])
    satirlar = [_satir()]
    stats = nesine.korner_fiyatla(b, satirlar)
    assert stats["belirsiz"] == 1 and satirlar[0]["nesine_oran"] is None


def test_korner_fiyatla_korner_disi_satira_dokunmaz():
    b = _bulletin([_event("Arsenal", "Chelsea",
                          markets=[_ms(2.0, 3.4, 3.6),
                                   _korner(9.5, 1.70, 1.60)])])
    s = _satir(market="totals")
    nesine.korner_fiyatla(b, [s])
    assert s["nesine_oran"] is None and s["nesine_durum"] is None


def test_nesine_run_verilen_bulteni_yeniden_cekmez(conn, monkeypatch):
    # daily tek istek atar: run'a bulletin verilirse fetch_bulletin
    # CAGRILMAZ (cagrilirsa ayni sabah iki istek + iki farkli an olurdu)
    def patlat(*a, **k):
        raise AssertionError("fetch_bulletin cagrilmamali")

    monkeypatch.setattr(nesine, "fetch_bulletin", patlat)
    stats = nesine.run(conn, bulletin=_bulletin([]))
    assert stats.get("sanity") is True


# ---------------------------------------------------------------------------
# COK-BURO TARAFI AYNI SATIRDA (2026-09-01, korner sinav protokolu on-sarti)
#
# Defter bugune kadar yalnizca `konsensus_kuruldu` (bool) tasiyordu;
# olasiligin KENDISI yoktu, yani "tek-buro pin referansi ile cok-buro
# konsensusu AYRISIYOR MU" sorusu — defterin var olma sebebi — bugunku
# defterle OLCULEMIYORDU. Kolonlar ilk BES-BOLGELI satirlar dogmadan ONCE
# eklendi ki sinav on-kayitli kalsin.
# ---------------------------------------------------------------------------

def test_pin_satiri_KONSENSUS_YOKKEN_cok_buro_alanlarini_None_birakir(conn):
    """Tek buro: konsensus kurulamaz -> p_market/ev/tradeable None.

    UYDURMA YOK: kismi/eksik evrenden olasilik turetmek `_market_consensus`
    fail-closed'inin defter tarafindaki karsiligi olurdu.
    """
    _kur(conn)                                   # yalniz pinnacle
    pin: list = []
    value.value_picks(conn, "I1", min_ev=-1.0, pin_topla=pin)
    for r in pin:
        assert r["konsensus_kuruldu"] is False
        assert r["p_market"] is None and r["ev"] is None
        assert r["tradeable"] is None
        assert r["n_tam_kume"] == 1


def test_pin_satiri_KONSENSUS_VARKEN_iki_konsensusu_YAN_YANA_yazar(conn):
    """Uc tam-kumeli buro: p_market dolu ve ev, ev_pin ile AYNI en iyi
    fiyattan hesaplanir — iki EV ancak boyle kiyaslanabilir."""
    mid = _kur(conn, korner_burolar=("pinnacle",))
    # FIKSTUR AYIRT EDICI OLMAK ZORUNDA: uc buro da AYNI fiyati verirse
    # p_pin ile p_market SAYISAL OLARAK OZDES cikar ve "ev hangi
    # olasiliktan hesaplandi" mutasyonu KACAR (ilk yazimda birebir yasandi;
    # fanduel turunun dersinin tekrari — 'test geciyor' ile 'test olcuyor'
    # ayri seylerdir). Diger iki buro BILEREK farkli fiyatliyor.
    fetched = (datetime.now(timezone.utc) - timedelta(hours=1)
               ).strftime("%Y-%m-%dT%H:%M:%SZ")
    for b, (o_p, u_p) in (("b1", (1.70, 2.25)), ("b2", (1.75, 2.15))):
        db.insert_odds(conn, mid, b, "corners", "over9.5", o_p, fetched)
        db.insert_odds(conn, mid, b, "corners", "under9.5", u_p, fetched)
    conn.commit()
    pin: list = []
    picks = value.value_picks(conn, "I1", min_ev=-1.0, pin_topla=pin)
    kayit = {r["outcome"]: r for r in pin}
    ust = kayit["over9.5"]
    assert ust["konsensus_kuruldu"] is True
    assert ust["n_tam_kume"] == 3
    assert ust["p_market"] is not None and ust["ev"] is not None
    assert isinstance(ust["tradeable"], bool)
    # ev ve ev_pin AYNI fiyattan: fark yalnizca olasilik farkindan gelmeli
    assert abs(ust["p_market"] - ust["p_pin"]) > 1e-3, (
        "fikstur ayirt edici degil: p_pin ile p_market ozdes cikarsa "
        "asagidaki iddia iki dali da gecirir ve hicbir sey olcmez")
    p_est = 0.5 * ust["p_model"] + 0.5 * ust["p_market"]
    assert ust["ev"] == pytest.approx(p_est * ust["price"] - 1)
    p_est_pin = 0.5 * ust["p_model"] + 0.5 * ust["p_pin"]
    assert ust["ev_pin"] == pytest.approx(p_est_pin * ust["price"] - 1)
    # konsensus kuruldugu icin korner artik picks'e de girer
    assert (picks["market"] == "corners").any()


def test_n_tam_kume_ile_n_bookmakers_AYRISIR_ve_fark_ANLAMLIDIR(conn):
    """n_bookmakers grubu FIYATLAYAN her buroyu sayar; n_tam_kume kapinin
    okudugu sayidir (TUM sonuclari fiyatlayanlar). Fark tam da "konsensus
    neden kurulmadi" sorusunun cevabidir — tek sayiyla ayirt edilemezdi."""
    mid = _kur(conn, korner_burolar=("pinnacle", "b1"))
    # ucuncu buro YALNIZ over fiyatliyor: sayilir ama tam kumede degil
    fetched = (datetime.now(timezone.utc) - timedelta(hours=1)
               ).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.insert_odds(conn, mid, "yarim", "corners", "over9.5", 2.10, fetched)
    conn.commit()
    pin: list = []
    value.value_picks(conn, "I1", min_ev=-1.0, pin_topla=pin)
    ust = {r["outcome"]: r for r in pin}["over9.5"]
    assert ust["n_bookmakers"] == 3      # pinnacle + b1 + yarim
    assert ust["n_tam_kume"] == 2        # yalniz pinnacle + b1
    assert ust["konsensus_kuruldu"] is False   # 2 < MIN_BOOKMAKERS


def test_n_tam_kume_KONSENSUSLE_AYNI_KAYNAKTAN_sayilir():
    """Defterdeki sayi ile kapinin okudugu sayi ayrisamaz: ikisi de
    `_tam_kume_devigleri`'nden gelir. Ayri sayilsalardi defter, tam da
    degerlendirmesi gereken kapiyi YANLIS sayiyla anlatirdi."""
    from odds_sim.value import MIN_BOOKMAKERS, _tam_kume_devigleri
    g = _group([("a", "over9.5", 1.9), ("a", "under9.5", 1.9),
                ("b", "over9.5", 1.8), ("b", "under9.5", 2.0),
                ("c", "over9.5", 2.0),                       # kismi: duser
                ("d", "over9.5", 1.95), ("d", "under9.5", 1.85)])
    n = len(_tam_kume_devigleri(g))
    assert n == 3
    assert (value._market_consensus(g) is not None) == (n >= MIN_BOOKMAKERS)


def test_konsensus_tam_kume_sayimini_KENDI_ICINDE_TEKRARLAMAZ():
    """`_market_consensus` sayimi KENDISI yapmamali, `_tam_kume_devigleri`
    cagirmali.

    Neden davranis testi YETMEZ: sadik bir KOPYA da ayni sonucu verir ve
    tutarlilik testini gecer; ayrisma ancak biri degistiginde — yani aylar
    sonra — gorunur. Bu deponun tekrar eden 'iki yerde iki tanim' sinifi
    (makas slippage seti, FD arsiv ufku) tam boyle olustu. Kilit bu yuzden
    KAYNAK duzeyinde.
    """
    import inspect

    govde = inspect.getsource(value._market_consensus)
    assert "_tam_kume_devigleri(" in govde, (
        "_market_consensus tam-kume sayimini kendi icinde tekrarliyor — "
        "pin defterinin n_tam_kume kolonu ile SESSIZCE ayrisabilir")
    assert "groupby(\"bookmaker\")" not in govde, (
        "ikinci bir buro dongusu geri gelmis")


def test_pin_satiri_REJIM_KIMLIGINI_tasir(conn):
    """Defter kendini anlatmali: hangi bolge yapilandirmasiyla ve ne kadar
    taze bir orandan yazildi. `au` dusurulurse (2026-09-01 raporu bugun
    ONERMIYOR ama karar acik) sinav evreni rejim degisikliginde IKIYE
    BOLUNMEK zorunda — kolon olmadan bu ancak dagitim tarihini hatirlayarak
    yapilabilirdi."""
    from odds_sim import odds_api

    _kur(conn)
    pin: list = []
    value.value_picks(conn, "I1", min_ev=-1.0, pin_topla=pin)
    for r in pin:
        assert r["cekim_bolgeleri"] == odds_api.CORNER_REGIONS
        assert 0 <= r["odds_age_h"] <= value.MAX_ODDS_AGE_H
