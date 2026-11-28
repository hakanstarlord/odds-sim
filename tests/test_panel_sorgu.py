"""Panel sorgu katmani: kullanici yuzeyi zaman semantigi (O-03 regresyonu).

2. tur karsi-degerlendirme sarti: "bugun baslamis mac lig secici, ozet
sayaci ve tahmin tablosundan duser" davranisi OTOMATIK testle kilitlenmeli
— app.py test ortaminda import edilemedigi icin sorgular odds_sim.panel'e
alindi; bu test o katmani uc yuzeyde birden dogrular.
"""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from odds_sim import coupon, db, makas, panel
from odds_sim.model import model_name


def test_baslamis_mac_tum_yuzeylerden_duser(conn):
    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    started = db.upsert_match(conn, league="E0",
                              match_date=(now - timedelta(hours=1)).strftime(fmt),
                              home_team="Basladi", away_team="X",
                              status="scheduled", source="t")
    future = db.upsert_match(conn, league="SP1",
                             match_date=(now + timedelta(hours=3)).strftime(fmt),
                             home_team="Gelecek", away_team="Y",
                             status="scheduled", source="t")
    for mid, lg in ((started, "E0"), (future, "SP1")):
        db.upsert_prediction(conn, mid, "1x2", "H", 0.5, model_name(lg),
                             "2026-08-15T06:00:00Z")
    conn.commit()

    assert panel.upcoming_leagues(conn) == ["SP1"]      # lig secici
    assert panel.upcoming_prediction_count(conn) == 1   # ozet sayaci
    assert panel.upcoming_fixture_predictions(          # tahmin tablosu
        conn, "E0", model_name("E0")).empty
    df = panel.upcoming_fixture_predictions(conn, "SP1", model_name("SP1"))
    assert list(df["id"]) == [future]


def test_eski_model_etiketi_tabloya_girmez(conn):
    # Y-01 regresyonu ayni katmanda: eski xi etiketli tahmin gorunmez
    now = datetime.now(timezone.utc)
    mid = db.upsert_match(conn, league="E0",
                          match_date=(now + timedelta(hours=3))
                          .strftime("%Y-%m-%dT%H:%M:%SZ"),
                          home_team="Tek", away_team="Surum",
                          status="scheduled", source="t")
    db.upsert_prediction(conn, mid, "1x2", "H", 0.5, model_name("E0"),
                         "2026-08-15T06:00:00Z")
    db.upsert_prediction(conn, mid, "1x2", "H", 0.9, "dixon-coles-xi9.9",
                         "2026-08-15T06:00:00Z")
    conn.commit()
    df = panel.upcoming_fixture_predictions(conn, "E0", model_name("E0"))
    assert len(df) == 1 and float(df["prob"].iloc[0]) == 0.5


# ---- skor matrisi kuyruk katlamasi (2026-07-27) ----------------------------
# Panel matrisi `[:7, :7]` diye kirpiyordu; dengesiz eslesmede olasilik
# kutlesinin %8,7'si ekranda GORUNMUYORDU. Katlama toplami korur.

def test_collapse_matrix_kutleyi_korur():
    rng = np.random.default_rng(7)
    g = rng.random((11, 11))
    g /= g.sum()
    out = panel.collapse_matrix(g, 6)
    assert out.shape == (7, 7)
    assert out.sum() == pytest.approx(g.sum())
    assert out.sum() == pytest.approx(1.0)
    # kuyruk gercekten son satir/sutuna toplanmis
    assert out[0, 6] == pytest.approx(g[0, 6:].sum())
    assert out[6, 0] == pytest.approx(g[6:, 0].sum())
    assert out[6, 6] == pytest.approx(g[6:, 6:].sum())
    # kirpilmamis bolge aynen kalir
    assert np.allclose(out[:6, :6], g[:6, :6])


def test_collapse_matrix_kucuk_matriste_aynen_doner():
    g = np.full((4, 4), 1 / 16)
    out = panel.collapse_matrix(g, 6)
    assert out.shape == (4, 4)
    assert np.allclose(out, g)


def test_collapse_matrix_kare_olmayani_reddeder():
    with pytest.raises(ValueError):
        panel.collapse_matrix(np.zeros((3, 5)))


# ---- tahmin tablosu pivotu -------------------------------------------------

def _uzun(satirlar):
    return pd.DataFrame(
        [{"id": 1, "Tarih": "2026-08-15T18:00:00Z", "Maç": "A - B",
          "home_team": "A", "away_team": "B", "fb": 0,
          "market": m, "outcome": o, "prob": p} for m, o, p in satirlar])


def test_fixture_prob_wide_kolon_eslemesi():
    w = panel.fixture_prob_wide(_uzun([
        ("1x2", "H", 0.5), ("1x2", "D", 0.3), ("1x2", "A", 0.2),
        ("totals", "over2.5", 0.6), ("btts", "yes", 0.55)]))
    assert len(w) == 1
    assert list(w.columns) == ["id", "Tarih", "Maç", "home_team", "away_team",
                               "fb", "P1", "PX", "P2", "Üst 2.5", "KG Var"]
    assert float(w["P1"].iloc[0]) == 0.5
    # verisi olmayan market kolonu HIC acilmaz (bos kolon '0' gibi okunurdu)
    assert "Alt 2.5" not in w.columns


def test_fixture_prob_wide_bilinmeyen_marketi_duser():
    w = panel.fixture_prob_wide(_uzun([
        ("1x2", "H", 0.5), ("ht_ft", "1/1", 0.2), ("corners", "over8.5", 0.7)]))
    assert list(w.columns)[-1] == "P1"


def test_fixture_prob_wide_bos_girdi():
    assert panel.fixture_prob_wide(pd.DataFrame()).empty
    assert panel.fixture_prob_wide(_uzun([("ht_ft", "1/1", 0.2)])).empty


# ---- market bazli uyari (2026-09-06, Hakan) --------------------------------

def _uzun_fb(satirlar):
    return pd.DataFrame(
        [{"id": mid, "Tarih": "2026-08-15T18:00:00Z", "Maç": "A - B",
          "home_team": "A", "away_team": "B", "fb": 1,
          "market": m, "outcome": o, "prob": 0.5, "fallback": fb}
         for mid, m, o, fb in satirlar])


def test_fixture_fallback_columns_market_bazli():
    # D1 vakasi: Paderborn/Elversberg maclari yalniz korner satirindan
    # isaretleniyordu ve isaret macin tamamina yayiliyordu — artik hucre bazli
    fb = panel.fixture_fallback_columns(_uzun_fb([
        (1, "1x2", "H", 0), (1, "totals", "over2.5", 0),
        (1, "corners", "over9.5", 1), (1, "corners", "over8.5", 1),
        (2, "1x2", "H", 1), (2, "1x2", "D", 1), (2, "btts", "yes", 1),
        (3, "1x2", "H", 0)]))
    assert fb == {1: ["K9.5 Üst"], 2: ["P1", "PX", "KG Var"]}  # PROB_COLUMNS sirasi
    assert 3 not in fb


def test_fixture_fallback_columns_gorunmeyen_market_isaret_uretmez():
    # tabloda yeri olmayan market/cizgi (ht_ft; kart 3.5 — kolon 4.5) bayrak
    # tasisa da isaret yok: gorunmeyen kolon icin isaret basilamaz
    assert panel.fixture_fallback_columns(_uzun_fb([
        (1, "1x2", "H", 0), (1, "ht_ft", "1/1", 1), (1, "cards", "over3.5", 1)])) == {}
    assert panel.fixture_fallback_columns(_uzun_fb([
        (1, "cards", "over4.5", 1)])) == {1: ["Kart 4.5 Üst"]}
    assert panel.fixture_fallback_columns(pd.DataFrame()) == {}
    assert panel.fixture_fallback_columns(_uzun([("1x2", "H", 0.5)])) == {}  # kolon yoksa


def test_upcoming_fixture_predictions_satir_bazli_fallback_tasir(conn):
    # sorgu satir bazli `fallback` kolonunu getirir (market bazli uyarinin
    # kaynagi); `fb` (mac bazli MAX) geriye donuk uyum icin kalir
    now = datetime.now(timezone.utc)
    mid = db.upsert_match(conn, league="E0",
                          match_date=(now + timedelta(hours=3))
                          .strftime("%Y-%m-%dT%H:%M:%SZ"),
                          home_team="Ev", away_team="Dep",
                          status="scheduled", source="t")
    db.upsert_prediction(conn, mid, "1x2", "H", 0.5, model_name("E0"),
                         "2026-08-15T06:00:00Z")
    db.upsert_prediction(conn, mid, "corners", "over9.5", 0.5, model_name("E0"),
                         "2026-08-15T06:00:00Z", fallback=True)
    conn.commit()
    df = panel.upcoming_fixture_predictions(conn, "E0", model_name("E0"))
    assert dict(zip(df["market"], df["fallback"])) == {"1x2": 0, "corners": 1}
    assert set(df["fb"]) == {1}
    assert panel.fixture_fallback_columns(df) == {mid: ["K9.5 Üst"]}


def test_odds_data_version_yeni_oranda_degisir(conn):
    # Onbellek anahtari: fiyat GUNCELLENINCE de degismeli (satir sayisi ayni
    # kalabilir), yoksa bayat firsat listesi gosterilirdi.
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-15T18:00:00Z",
                          home_team="A", away_team="B", status="scheduled",
                          source="t")
    conn.commit()
    v0 = panel.odds_data_version(conn)
    db.insert_odds(conn, mid, "pinnacle", "1x2", "H", 1.80, "2026-08-14T09:00:00Z")
    conn.commit()
    v1 = panel.odds_data_version(conn)
    assert v1 != v0
    db.insert_odds(conn, mid, "pinnacle", "1x2", "H", 1.95, "2026-08-14T12:00:00Z")
    conn.commit()
    assert panel.odds_data_version(conn) != v1


def test_bugunun_maclari_kickoffu_gecmisi_saymaz(conn):
    # O-03 ile ayni kural: gun icinde oynanmis maci "bugunun maci" diye
    # saymak, kullaniciya yapilacak is varmis gibi gosterirdi.
    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"
    # bugun ama BASLAMIS
    db.upsert_match(conn, league="E0",
                    match_date=(now - timedelta(minutes=30)).strftime(fmt_),
                    home_team="Basladi", away_team="X",
                    status="scheduled", source="t")
    conn.commit()
    assert panel.bugunun_maclari(conn) == (0, 0)


def test_bugunun_maclari_lig_sayisiyla_doner(conn):
    from odds_sim import zaman

    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"
    # bugunun ilerleyen saatinde iki lig; YEREL gun sonuna 2 saatten az
    # kalmissa pencere kirilgan olur — atla (UI-05: sayac yerel gun sayar)
    hedef = now + timedelta(hours=2)
    if (hedef.astimezone(zaman.LOCAL_TZ).date()
            != now.astimezone(zaman.LOCAL_TZ).date()):
        return
    for lg, ad in (("E0", "A"), ("SP1", "B"), ("E0", "C")):
        db.upsert_match(conn, league=lg, match_date=hedef.strftime(fmt_),
                        home_team=ad, away_team=ad + "2",
                        status="scheduled", source="t")
    # baska GUN: sayilmamali
    db.upsert_match(conn, league="I1",
                    match_date=(now + timedelta(days=3)).strftime(fmt_),
                    home_team="Sonra", away_team="Z",
                    status="scheduled", source="t")
    conn.commit()
    assert panel.bugunun_maclari(conn) == (3, 2)


def test_bugunun_maclari_yerel_gun(conn):
    # UI-05 (2026-08-10, Hakan): 21:00Z sonrasi kickoff Istanbul'da ERTESI
    # gunun macidir — eski UTC-gun sayaci onu "bugun"e yazardi. now
    # enjeksiyonuyla deterministik: yerel yarinin 00:30'u bugune SAYILMAZ,
    # now bir gun kaydirilinca SAYILIR.
    from odds_sim import zaman

    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"
    yerel = now.astimezone(zaman.LOCAL_TZ)
    yarin_0030 = (yerel.replace(hour=0, minute=30, second=0, microsecond=0)
                  + timedelta(days=1))
    db.upsert_match(conn, league="E0",
                    match_date=yarin_0030.astimezone(timezone.utc)
                    .strftime(fmt_),
                    home_team="GeceYarisi", away_team="X",
                    source="t", status="scheduled")
    conn.commit()
    assert panel.bugunun_maclari(conn, now=now) == (0, 0)
    assert panel.bugunun_maclari(conn, now=now + timedelta(days=1)) == (1, 1)


# ---- mac detayi sorgulari (ARCH-01 dilim 1, 2026-08-10) --------------------
# Tahminler detayinin satir-ici sorgulari panel katmanina alindi (ADR-001
# 0. adim); bu testler tasinan davranisi kilitler.

def _yaklasan_mac(conn, league="E0", home="A", away="B"):
    now = datetime.now(timezone.utc)
    return db.upsert_match(conn, league=league,
                           match_date=(now + timedelta(hours=3))
                           .strftime("%Y-%m-%dT%H:%M:%SZ"),
                           home_team=home, away_team=away,
                           status="scheduled", source="t")


def test_market_preds_market_ve_etiket_filtreler(conn):
    mid = _yaklasan_mac(conn)
    ts = "2026-08-15T06:00:00Z"
    db.upsert_prediction(conn, mid, "ht_1x2", "H", 0.4, model_name("E0"), ts)
    db.upsert_prediction(conn, mid, "ht_1x2", "D", 0.3, model_name("E0"), ts)
    # eski surum etiketi ve komsu market sizmamali
    db.upsert_prediction(conn, mid, "ht_1x2", "H", 0.9, "dixon-coles-xi9.9", ts)
    db.upsert_prediction(conn, mid, "corners", "over9.5", 0.6,
                         model_name("E0"), ts)
    conn.commit()
    assert panel.market_preds(conn, mid, "ht_1x2", model_name("E0")) == \
        {"H": 0.4, "D": 0.3}
    assert panel.market_preds(conn, mid, "corners", model_name("E0")) == \
        {"over9.5": 0.6}
    assert panel.market_preds(conn, mid, "ht_1x2", "olmayan-etiket") == {}


def test_htft_preds_ilk_dolu_etiket_kazanir(conn):
    mid = _yaklasan_mac(conn)
    ts = "2026-08-15T06:00:00Z"
    db.upsert_prediction(conn, mid, "ht_ft", "1/1", 0.30, "yeni-etiket", ts)
    db.upsert_prediction(conn, mid, "ht_ft", "1/1", 0.20, "eski-etiket", ts)
    conn.commit()
    # yeni etiket doluysa eskisine hic bakilmaz
    assert panel.htft_preds(conn, mid, ("yeni-etiket", "eski-etiket")) == \
        {"1/1": 0.30}
    # yeni bos ise eskisine duser (gecis donemi davranisi)
    assert panel.htft_preds(conn, mid, ("bos-etiket", "eski-etiket")) == \
        {"1/1": 0.20}
    assert panel.htft_preds(conn, mid, ("bos-etiket",)) == {}


def test_form_points_puan_ve_taraf_hesabi(conn):
    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"

    def _sonuc(gun_once, lg, h, a, ftr):
        db.upsert_match(conn, league=lg,
                        match_date=(now - timedelta(days=gun_once))
                        .strftime(fmt_),
                        home_team=h, away_team=a, status="finished",
                        source="t", ftr=ftr, fthg=1, ftag=1)

    _sonuc(5, "E0", "Takim", "R1", "H")    # evde galibiyet  -> 3
    _sonuc(4, "E0", "R2", "Takim", "A")    # depte galibiyet -> 6
    _sonuc(3, "E0", "Takim", "R3", "A")    # evde maglubiyet -> 6
    _sonuc(2, "E0B", "R4", "Takim", "D")   # feeder'da beraberlik -> 7
    # sonucsuz (ftr'siz) mac seriye girmez
    db.upsert_match(conn, league="E0",
                    match_date=(now - timedelta(days=1)).strftime(fmt_),
                    home_team="Takim", away_team="R5",
                    status="scheduled", source="t")
    conn.commit()
    assert panel.form_points(conn, "Takim", ("E0", "E0B")) == [3, 6, 6, 7]
    # feeder listede degilse o mac sayilmaz (feeder'siz lig `(lig, lig)` gecer)
    assert panel.form_points(conn, "Takim", ("E0", "E0")) == [3, 6, 6]


def test_form_points_limit_en_yeni_maclari_tutar(conn):
    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"
    # 12 galibiyet; seri EN YENI 10 macla sinirli kalmali (eskiler duser),
    # sira eski -> yeni oldugu icin kumulatif toplam kesintisiz artar
    for i in range(12):
        db.upsert_match(conn, league="E0",
                        match_date=(now - timedelta(days=30 - i))
                        .strftime(fmt_),
                        home_team="Takim", away_team=f"R{i}",
                        status="finished", source="t", ftr="H",
                        fthg=2, ftag=0)
    conn.commit()
    assert panel.form_points(conn, "Takim", ("E0",)) == \
        [3 * n for n in range(1, 11)]


def test_odds_movement_kapanis_haric_en_iyi_fiyat(conn):
    mid = _yaklasan_mac(conn)
    # ayni cekim aninda iki sirket: sirketler arasi EN IYI (MAX) fiyat
    db.insert_odds(conn, mid, "b1", "1x2", "H", 1.80, "2026-08-14T09:00:00Z")
    db.insert_odds(conn, mid, "b2", "1x2", "H", 1.95, "2026-08-14T09:00:00Z")
    db.insert_odds(conn, mid, "b1", "1x2", "H", 1.70, "2026-08-14T12:00:00Z")
    # kapanis satiri ve komsu market seyre karismaz
    db.insert_odds(conn, mid, "pinnacle", "1x2", "H", 1.60, "closing")
    db.insert_odds(conn, mid, "b1", "totals", "over2.5", 2.00,
                   "2026-08-14T09:00:00Z")
    conn.commit()
    df = panel.odds_movement(conn, mid)
    assert sorted(df["fetched_at"].unique()) == \
        ["2026-08-14T09:00:00Z", "2026-08-14T12:00:00Z"]
    assert float(df[df["fetched_at"] == "2026-08-14T09:00:00Z"]
                 ["oran"].iloc[0]) == 1.95
    assert "closing" not in set(df["fetched_at"])


# ---- Kuponlarim sorgulari (ARCH-01 dilim 2, 2026-08-10) --------------------
# Dogrudan-INSERT fiksturu (test_butce/test_makas deseni): sorgu katmani
# testinde save_coupon kapilarina gerek yok — kayit sinirinin kendisi
# tests/test_coupon_save.py'de olculuyor.

def _kupon(conn, ad, status="open", price=2.0, match_ids=None, n_legs=1,
           created="2026-08-01T00:00:00Z"):
    if match_ids is None:
        ileri = (datetime.now(timezone.utc)
                 + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        match_ids = [db.upsert_match(conn, league="E0", match_date=ileri,
                                     home_team=f"{ad}{i}", away_team="X",
                                     source="t", status="scheduled")
                     for i in range(n_legs)]
    cur = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev,
                                status, source)
           VALUES (?, ?, ?, 0.5, 0.05, ?, 'test')""",
        (created, "single" if len(match_ids) == 1 else "combo", price, status))
    cid = cur.lastrowid
    leg_ids = [conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                    price, prob)
           VALUES (?, ?, '1x2', 'H', ?, 0.5)""",
        (cid, mid, price)).lastrowid for mid in match_ids]
    conn.commit()
    return cid, match_ids, leg_ids


def test_settled_profit_series_birim_defter(conn):
    assert panel.settled_profit_series(conn).empty
    _kupon(conn, "SPa", status="won", price=2.5,
           created="2026-08-01T00:00:00Z")
    _kupon(conn, "SPb", status="lost", price=3.0,
           created="2026-08-02T00:00:00Z")
    _kupon(conn, "SPc", status="open", price=2.0,
           created="2026-08-03T00:00:00Z")
    hist = panel.settled_profit_series(conn)
    # birim defter: kazanan total_price-1, kaybeden -1; acik kupon seride yok
    assert list(hist["status"]) == ["won", "lost"]
    assert list(hist["kar"]) == [1.5, -1.0]
    assert list(hist["kumulatif"]) == [1.5, 0.5]


def test_coupon_count_ve_list_filtre_limit(conn):
    for i, stt in enumerate(("open", "won", "lost", "open")):
        _kupon(conn, f"CL{i}", status=stt)
    assert panel.coupon_count(conn) == 4
    assert panel.coupon_count(conn, "open") == 2
    df = panel.coupon_list(conn, "open")
    assert list(df["status"].unique()) == ["open"]
    assert list(df["id"]) == sorted(df["id"], reverse=True)  # en yeni once
    # kirpma: liste LIMIT'e uyar, toplam coupon_count'tan okunur (gorunur
    # kirpma sozlesmesi)
    assert len(panel.coupon_list(conn, None, 3)) == 3


def test_coupon_list_ve_count_tarih_araligini_AYNI_evrende_suzer(conn):
    """Kayit tarihi penceresi (panel tarih filtresi).

    IKI SEY birden olculur: (1) suzgec gercekten calisiyor, (2) liste ile
    TOPLAM ayni evreni goruyor — toplam suzgecsiz sayilsaydi kirpma notu
    ("50 gosteriliyor, toplam N") pencerede olmayan kuponlari da sayar ve
    kullaniciya yanlis sayi basardi.

    Sinirlar zaman.local_day_bounds ciktisidir (yari acik): ust sinirin
    KENDISI disaridadir, o ana kadar olan her sey icerdedir.
    """
    for i, gun in enumerate(("2026-08-01", "2026-08-02", "2026-08-03")):
        _kupon(conn, f"TR{i}", created=f"{gun}T09:00:00Z")
    # 02 gununun tam basi ile 03 gununun tam basi arasi -> yalniz 02
    df = panel.coupon_list(conn, None, 50, "2026-08-02T00:00:00Z",
                           "2026-08-03T00:00:00Z")
    assert len(df) == 1 and df["created_at"].iloc[0].startswith("2026-08-02")
    assert panel.coupon_count(conn, None, "2026-08-02T00:00:00Z",
                              "2026-08-03T00:00:00Z") == 1
    # ust sinir HARIC: 03T00:00 damgali bir kupon o pencereye girmez
    _kupon(conn, "TRust", created="2026-08-03T00:00:00Z")
    assert panel.coupon_count(conn, None, "2026-08-02T00:00:00Z",
                              "2026-08-03T00:00:00Z") == 1
    # durum + tarih BIRLIKTE
    _kupon(conn, "TRw", status="won", created="2026-08-02T20:00:00Z")
    assert panel.coupon_count(conn, "won", "2026-08-02T00:00:00Z",
                              "2026-08-03T00:00:00Z") == 1
    assert panel.coupon_count(conn, "won") == 1
    # tek yonlu aralik ve suzgecsiz cagri (geriye donuk uyum)
    assert panel.coupon_count(conn, None, "2026-08-03T00:00:00Z", None) == 2
    assert panel.coupon_count(conn) == 5
    assert len(panel.coupon_list(conn)) == 5


def test_exposed_match_ids_yalniz_acik_cift(conn):
    _, mids, _ = _kupon(conn, "EXa")                      # acik
    _kupon(conn, "EXb", match_ids=mids)                   # ayni maca ikinci ACIK
    _, mids2, _ = _kupon(conn, "EXc")                     # acik ama tek kupon
    _kupon(conn, "EXd", match_ids=mids2, status="lost")   # ikincisi sonuclanmis
    assert panel.exposed_match_ids(conn) == set(mids)


def test_platform_quote_totals_tam_fiyat_ve_mbs(conn):
    # iki ayagi da fiyatli kombine: ayak carpimi yazilir
    c1, _, legs1 = _kupon(conn, "PQa", n_legs=2, price=4.0)
    makas.add_quote(conn, legs1[0], 1.90, mbs=1)
    makas.add_quote(conn, legs1[1], 1.80, mbs=2)
    # kismi fiyatli kombine: fise YAZILMAZ (yaniltici olurdu)
    _kupon(conn, "PQb", n_legs=2, price=4.0)
    c2, _, legs2 = _kupon(conn, "PQb2", n_legs=2, price=4.0)
    makas.add_quote(conn, legs2[0], 2.00)
    # tekli + MBS 3: tek ayak MBS'i karsilamaz -> fis o haliyle oynanamaz
    c3, _, legs3 = _kupon(conn, "PQc")
    makas.add_quote(conn, legs3[0], 1.95, mbs=3)
    totals, engelli = panel.platform_quote_totals(conn)
    assert totals == pytest.approx({c1: 1.90 * 1.80, c3: 1.95})
    assert engelli == {c3}


def test_coupon_legs_for_yalniz_verilen_kuponlar(conn):
    """Kirpilmis listede TUM defterin ayaklarini cekmek gereksiz tam
    taramadir; kolonlar coupon_legs_all ile AYNI kalmali (cagiran ikisini
    ayirt etmek zorunda degil)."""
    c1, m1, _ = _kupon(conn, "CLFa", n_legs=2)
    c2, _, _ = _kupon(conn, "CLFb")
    hepsi = panel.coupon_legs_all(conn)
    secili = panel.coupon_legs_for(conn, [c1])
    assert list(secili.columns) == list(hepsi.columns)
    assert set(secili["coupon_id"]) == {c1} and len(secili) == 2
    assert set(secili["match_id"]) == set(m1)
    assert len(panel.coupon_legs_for(conn, [c1, c2])) == 3


def test_coupon_legs_for_bos_listede_bos_cerceve(conn):
    """Bos listede SQL'e 'IN ()' yazilmaz; kolonlu bos cerceve doner ki
    cagiran kolon adiyla erisince patlamasin (bos defter yolu)."""
    _kupon(conn, "CLFc")
    bos = panel.coupon_legs_for(conn, [])
    assert bos.empty
    assert list(bos.columns) == list(panel.coupon_legs_all(conn).columns)


def test_open_coupons_brief_en_yeni_once(conn):
    c1, _, _ = _kupon(conn, "OBa", price=2.2)
    _kupon(conn, "OBb", status="won")
    c3, _, _ = _kupon(conn, "OBc", price=3.0)
    acik = panel.open_coupons_brief(conn)
    assert [r[0] for r in acik] == [c3, c1]
    assert acik[0][1] == 3.0 and acik[0][2] == 0.5


# ---- Takim Gucleri sorgulari (ARCH-01 dilim 3, 2026-08-10) -----------------

def _sonuclu_mac(conn, league, home, away, ftr, date, season=None,
                 fthg=1, ftag=0):
    return db.upsert_match(conn, league=league, match_date=date,
                           home_team=home, away_team=away, source="t",
                           status="finished", ftr=ftr, fthg=fthg, ftag=ftag,
                           season=season)


def test_rated_leagues_feeder_ve_esik(conn):
    for i in range(3):
        _sonuclu_mac(conn, "E0", f"RLa{i}", "X", "H", f"2025-09-0{i + 1}")
        _sonuclu_mac(conn, "E0B", f"RLb{i}", "Y", "H", f"2025-09-0{i + 1}")
    conn.commit()
    assert panel.rated_leagues(conn, min_matches=3) == ["E0"]  # feeder yok
    assert panel.rated_leagues(conn, min_matches=4) == []      # esik


def test_latest_season_kadro_ve_gol_ort(conn):
    _sonuclu_mac(conn, "E0", "Eski", "X", "H", "2025-01-10", season="2425")
    _sonuclu_mac(conn, "E0", "Yeni", "Y", "D", "2025-09-10", season="2526",
                 fthg=1, ftag=1)
    conn.commit()
    assert panel.latest_season(conn, "E0") == "2526"
    # Kadro yalniz EN YENI sezondan — kume dusen 'Eski' (ve rakibi 'X')
    # haritaya girmez. Kadro EV SAHIBI + DEPLASMAN: 'Y' de o sezonun
    # takimidir (bkz. test_season_teams_deplasmandaki_takimi_de_sayar).
    assert panel.season_teams(conn, "E0", "2526") == {"Yeni", "Y"}
    gol_ort, n = panel.league_goal_stats(conn, "E0")
    assert n == 2 and gol_ort == pytest.approx(1.5)  # (1+2)/2


def test_season_teams_deplasmandaki_takimi_de_sayar(conn):
    """SEZON BASI REGRESYONU: harita ligin YARISINI gosteriyordu.

    `season_teams` bir donem yalniz `home_team` okuyordu ("tam devirde
    herkes evinde oynar"). Varsayim sezon ortasinda dogru ama ilk
    haftalarda degil: 26-27'nin 1. haftasinda B1'de 9 mac oynanmisti ve
    Takim Gucleri haritasi 18 takim yerine 9 takim ciziyordu — lig lideri
    Union Saint-Gilloise dahil, yalnizca deplasmanda oynamis 9 takim
    gorunmuyordu.

    Bu test o gunun sekli: N mac, 2N ayri takim, hicbiri iki kez
    oynamamis. Home-only kural N takim doner ve test kirilir.
    """
    for i in range(4):
        _sonuclu_mac(conn, "B1", f"Ev{i}", f"Dep{i}", "H",
                     f"2026-08-0{i + 1}", season="2627")
    conn.commit()
    kadro = panel.season_teams(conn, "B1", "2627")
    assert len(kadro) == 8, "deplasman takimlari kadroya girmiyor"
    assert {f"Dep{i}" for i in range(4)} <= kadro
    # Sezon suzgeci hala isini goruyor: baska sezonun takimi girmez.
    _sonuclu_mac(conn, "B1", "GecenSezon", "Rakip", "H", "2025-08-01",
                 season="2526")
    conn.commit()
    assert "GecenSezon" not in panel.season_teams(conn, "B1", "2627")


def _fikstur(conn, lig, ev, dep, tarih):
    """Kickoff'u GELECEKTE olan scheduled satir (odds-api kalibi: season NULL)."""
    return db.upsert_match(conn, league=lig, match_date=tarih, home_team=ev,
                           away_team=dep, source="the-odds-api",
                           status="scheduled")


def _yarin(gun_sonra=1):
    return (datetime.now(timezone.utc)
            + timedelta(days=gun_sonra)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_current_squad_sezon_sinirinda_FIKSTURE_gecer(conn):
    """Yeni sezon baslamamisken harita GECEN SEZONUN ligini ciziyordu.

    Super Lig'de gorulendi (Hakan, 2026-08-13): kume dusen uc takim
    haritadaydi, terfi eden uc takim yoktu; KPI "25-26 sezonu" diyordu —
    yalan degil ama sorulan soru "su an kim guclu"dur.
    """
    for i in range(6):                      # gecen sezonun 12 takimi
        _sonuclu_mac(conn, "T1", f"Eski{i}", f"Kalan{i}", "H",
                     f"2025-09-0{i + 1}", season="2526")
    # Yeni sezon fiksturu: 6 mac / 12 takim, YARISI yeni (terfi edenler)
    for i in range(6):
        _fikstur(conn, "T1", f"Kalan{i}", f"Terfi{i}", _yarin(i + 1))
    conn.commit()

    known = ([f"Eski{i}" for i in range(6)] + [f"Kalan{i}" for i in range(6)]
             + [f"Terfi{i}" for i in range(6)])
    kadro, sezon, kaynak = panel.current_squad(conn, "T1", known)
    assert kaynak == "fikstur", "sezon sinirinda kadro fiksturden gelmeli"
    assert sezon == "2526"                  # xG/form sorgulari icin AYNEN kalir
    assert {f"Terfi{i}" for i in range(6)} <= kadro
    assert not any(f"Eski{i}" in kadro for i in range(6)), "kume dusen kaldi"


def test_current_squad_fikstur_adlarini_MODEL_evrenine_cevirir(conn):
    """CANLIDA GORULEN HATA (2026-08-14): Super Lig 18 yerine 7 takim cizdi.

    Fikstur adlari ODDS-API evrenindendir, model TARIHSEL evrende egitilir.
    Ceviri (teams.map_name) yapilmazsa (1) `strength_table` birebir
    kesistigi icin takimlar haritadan duser, (2) "fikstur alt kume mi"
    sorusu hep 'hayir' cikip kural sezon ICINDE de atesler.

    Burada gecmis evren 'Man City' yazar, fikstur 'Manchester City' —
    ALIASES bu cifti tasir.
    """
    _sonuclu_mac(conn, "E0", "Man City", "Arsenal", "H", "2025-09-01",
                 season="2526")
    _fikstur(conn, "E0", "Manchester City", "Arsenal", _yarin())
    conn.commit()

    known = ["Man City", "Arsenal"]
    kadro = panel.fixture_teams(conn, "E0", known)
    assert kadro == {"Man City", "Arsenal"}, "saglayici yazimi cevrilmedi"

    # Ceviri sayesinde fikstur artik sonuc kadrosunun ALT KUMESI: sezon
    # ICINDE oldugumuz anlasilir ve kural atesLEMEZ.
    _kadro, _sezon, kaynak = panel.current_squad(conn, "E0", known)
    assert kaynak == "sonuc"


def test_current_squad_sezon_ICINDE_fiksture_DUSMEZ(conn):
    """Sezon ortasinda fikstur yalniz yaklasan haftadir — kadro olarak
    kullanilirsa lig KIRPILIR (B1'de birebir bu sinif hata yasandi)."""
    for i in range(10):
        _sonuclu_mac(conn, "T1", f"A{i}", f"B{i}", "H", f"2026-08-0{i % 9 + 1}",
                     season="2627")
    _fikstur(conn, "T1", "A0", "B1", _yarin())      # ikisi de OYNAMIS
    conn.commit()

    known = [f"A{i}" for i in range(10)] + [f"B{i}" for i in range(10)]
    kadro, _sezon, kaynak = panel.current_squad(conn, "T1", known)
    assert kaynak == "sonuc"
    assert len(kadro) == 20, "sonuc kadrosu fikstura kirpildi"


def test_current_squad_SAGLAYICI_AD_HATASI_tanimi_cevirmez(conn):
    """2026-07-29 vakasi: odds-api bir maca 'Akhisar Belediyespor' yazdi
    (gercek rakip Corum FK) ve o ad bizim evrende YOK — tek basina 'yeni
    takim' gorunur. Taban (FIKSTUR_KADRO_TABANI) bunun kadro tanimini
    cevirmesini engeller."""
    for i in range(10):
        _sonuclu_mac(conn, "T1", f"A{i}", f"B{i}", "H", f"2026-08-0{i % 9 + 1}",
                     season="2627")
    _fikstur(conn, "T1", "A0", "Akhisar Belediyespor", _yarin())
    conn.commit()

    known = [f"A{i}" for i in range(10)] + [f"B{i}" for i in range(10)]
    kadro, _sezon, kaynak = panel.current_squad(conn, "T1", known)
    assert kaynak == "sonuc", "tek hatali ad kadro tanimini cevirdi"
    assert "Akhisar Belediyespor" not in kadro


def test_team_xg_summary_ev_dep_ayrimi(conn):
    # T evde: lehine xg_h; T deplasmanda: lehine xg_a — CASE tarafi
    m1 = _sonuclu_mac(conn, "E0", "T", "R1", "H", "2025-09-01", season="2526")
    m2 = _sonuclu_mac(conn, "E0", "R2", "T", "A", "2025-09-08", season="2526")
    _sonuclu_mac(conn, "E0", "T", "R3", "D", "2025-09-15", season="2526")
    conn.execute("UPDATE matches SET xg_h = 2.0, xg_a = 0.5 WHERE id = ?", (m1,))
    conn.execute("UPDATE matches SET xg_h = 1.0, xg_a = 1.5 WHERE id = ?", (m2,))
    conn.commit()  # m3 xG'siz: ornekleme girmez
    xg, xga, n = panel.team_xg_summary(conn, "T", "E0", "2526")
    assert n == 2
    assert xg == pytest.approx((2.0 + 1.5) / 2)
    assert xga == pytest.approx((0.5 + 1.0) / 2)
    assert panel.league_xg_mean(conn, "E0", "2526") == pytest.approx(1.25)
    assert panel.league_xg_mean(conn, "E0", "2425") is None


def test_recent_results_taraf_sira_ve_limit(conn):
    # eski -> yeni: w (evde H), l (depte H), d, l (evde A), w (depte A), w
    seq = [("T", "R1", "H"), ("R2", "T", "H"), ("T", "R3", "D"),
           ("T", "R4", "A"), ("R5", "T", "A"), ("T", "R6", "H")]
    for i, (h, a, ftr) in enumerate(seq):
        _sonuclu_mac(conn, "E0", h, a, ftr, f"2025-09-{i + 1:02d}")
    conn.commit()
    # limit 5: en eski mac (w) duser
    assert panel.recent_results(conn, "T", "E0") == ["l", "d", "l", "w", "w"]
    assert panel.recent_results(conn, "T", "E0", limit=6)[0] == "w"


# ---- Veri Yonetimi sorgulari (ARCH-01 dilim 4, 2026-08-10) -----------------

def test_upcoming_coverage_o03_ve_closing(conn):
    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"
    gelecek = (now + timedelta(hours=5)).strftime(fmt_)
    m1 = db.upsert_match(conn, league="E0", match_date=gelecek,
                         home_team="UCa", away_team="X", source="t",
                         status="scheduled")
    m2 = db.upsert_match(conn, league="E0", match_date=gelecek,
                         home_team="UCb", away_team="Y", source="t",
                         status="scheduled")
    # baslamis mac hicbir sayaca girmez (O-03)
    m3 = db.upsert_match(conn, league="E0",
                         match_date=(now - timedelta(hours=1)).strftime(fmt_),
                         home_team="UCc", away_team="Z", source="t",
                         status="scheduled")
    db.insert_odds(conn, m1, "b1", "1x2", "H", 2.0, "2026-08-14T09:00:00Z")
    db.insert_odds(conn, m1, "b2", "1x2", "H", 2.1, "2026-08-14T10:00:00Z")
    db.insert_odds(conn, m2, "p", "1x2", "H", 2.0, "closing")  # sayilmaz
    db.insert_odds(conn, m3, "b1", "1x2", "H", 2.0, "2026-08-14T09:00:00Z")
    ts = "2026-08-15T06:00:00Z"
    db.upsert_prediction(conn, m1, "1x2", "H", 0.5, "m", ts)
    db.upsert_prediction(conn, m1, "1x2", "D", 0.3, "m", ts)  # ayni mac: 1
    db.upsert_prediction(conn, m3, "1x2", "H", 0.5, "m", ts)
    conn.commit()
    bekleyen, oranli, tahminli = panel.upcoming_coverage(conn)
    assert bekleyen == {"E0": 2}
    assert oranli == {"E0": 1}    # m1; closing'li m2 ve baslamis m3 yok
    assert tahminli == {"E0": 1}  # m1; baslamis m3 sayilmaz


def test_league_coverage_ve_sayaclar(conn):
    _sonuclu_mac(conn, "E0", "LCa", "X", "H", "2025-09-01")
    db.upsert_match(conn, league="E0", match_date="2027-01-01T18:00:00Z",
                    home_team="LCb", away_team="Y", source="t",
                    status="scheduled")
    _sonuclu_mac(conn, "E0B", "LCc", "Z", "H", "2025-09-01")  # feeder haric
    conn.commit()
    cov = panel.league_coverage(conn)
    assert [r[0] for r in cov] == ["E0"]
    _, bitmis, planli, ilk, son = cov[0]
    assert (bitmis, planli) == (1, 1)
    assert ilk[:4] == "2025" and son[:4] == "2027"
    assert panel.main_league_count(conn) == 1
    assert panel.record_counts(conn) == (0, 0)


def test_overdue_scheduled_count(conn):
    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"
    db.upsert_match(conn, league="E0",
                    match_date=(now - timedelta(hours=2)).strftime(fmt_),
                    home_team="ODa", away_team="X", source="t",
                    status="scheduled")
    db.upsert_match(conn, league="E0",
                    match_date=(now + timedelta(hours=2)).strftime(fmt_),
                    home_team="ODb", away_team="Y", source="t",
                    status="scheduled")
    conn.commit()
    assert panel.overdue_scheduled_count(conn) == 1


def test_son_damgalar(conn):
    assert panel.last_odds_fetch(conn) is None
    assert panel.last_prediction_at(conn) is None
    assert panel.last_settled_kickoff(conn) is None
    mid = _yaklasan_mac(conn, home="SDa")
    db.insert_odds(conn, mid, "b1", "1x2", "H", 2.0, "2026-08-14T09:00:00Z")
    db.insert_odds(conn, mid, "p", "1x2", "H", 1.9, "closing")  # damga degil
    db.upsert_prediction(conn, mid, "1x2", "H", 0.5, "m", "2026-08-15T06:00:00Z")
    _sonuclu_mac(conn, "E0", "SDb", "X", "H", "2026-08-09T18:00:00Z")
    conn.commit()
    assert panel.last_odds_fetch(conn) == "2026-08-14T09:00:00Z"
    assert panel.last_prediction_at(conn) == "2026-08-15T06:00:00Z"
    assert panel.last_settled_kickoff(conn) == "2026-08-09T18:00:00Z"


# ---- UI-03 lig bazli tazelik (2026-08-10) ----------------------------------

def test_league_fetch_ages_evren(conn):
    # E0 taze cekim, SP1 bayat, I1 yaklasan var ama HIC cekim yok (None),
    # F1 yaklasani yok (sozlukte hic olmamali — tazelik yukumlulugu yok)
    now = datetime.now(timezone.utc)
    fmt_ = "%Y-%m-%dT%H:%M:%SZ"
    gelecek = (now + timedelta(hours=6)).strftime(fmt_)
    m_e0 = db.upsert_match(conn, league="E0", match_date=gelecek,
                           home_team="LFa", away_team="X", source="t",
                           status="scheduled")
    m_sp = db.upsert_match(conn, league="SP1", match_date=gelecek,
                           home_team="LFb", away_team="Y", source="t",
                           status="scheduled")
    db.upsert_match(conn, league="I1", match_date=gelecek,
                    home_team="LFc", away_team="Z", source="t",
                    status="scheduled")
    _sonuclu_mac(conn, "F1", "LFd", "W", "H", "2025-09-01")  # yaklasan degil
    db.insert_odds(conn, m_e0, "b1", "1x2", "H", 2.0,
                   (now - timedelta(hours=2)).strftime(fmt_))
    db.insert_odds(conn, m_sp, "b1", "1x2", "H", 2.0,
                   (now - timedelta(hours=40)).strftime(fmt_))
    conn.commit()
    ages = panel.league_fetch_ages(conn, ("E0", "SP1", "I1", "F1"))
    assert set(ages) == {"E0", "SP1", "I1"}
    assert 1.5 < ages["E0"] < 2.5
    assert ages["SP1"] > 36
    assert ages["I1"] is None


def test_freshness_status_karari():
    # tek taze lig sistemi YESIL gosteremez (Codex UI-03'un cekirdegi)
    assert panel.freshness_status({}, 36, "Güncel") == ("Fikstür yok", "muted")
    assert panel.freshness_status({"E0": 2.0, "T1": 30.0}, 36,
                                  "Güncel") == ("Güncel", "ok")
    m, k = panel.freshness_status({"E0": 2.0, "T1": 40.0}, 36, "Güncel")
    assert k == "warn" and "1/2 lig" in m and "40 sa" in m
    m, k = panel.freshness_status({"E0": None}, 36, "Güncel")
    assert k == "warn" and "hiç çekilmemiş" in m
    m, _ = panel.freshness_status({"E0": 2.0, "T1": 16 * 24.0}, 36, "Güncel")
    assert "16 gün" in m


def test_tazelik_kisaltmasi_UZUN_METINLE_CELISEMEZ():
    """Dar yuzeyler (240px kenar cubugu, §6 durum cipi) tam metni tasiyamaz.

    KISALTMA UYDURULMAZ: `freshness_short` cip TURUNDEN turer, yani renk
    neyse sozcuk odur ve ikisi ayrisamaz (§3.2 "renk tek basina anlam
    tasimaz" — bu sozcuk o rengin metin karsiligi). Test iki seyi birden
    kilitler:

    1. Uretilen HER cip icin kisa bicim UZUN metnin ICINDE gecer. Uzun
       metin yeniden yazilirsa (ornegin "Oranlar kısmen taze" ifadesi
       degisirse) kilit kirilir ve kisaltma sessizce yalan soylemez.
    2. Sozluk cip kelime dagarciginin TAMAMINI kapsar. Eksik anahtar
       "bilinmiyor" gosterirdi; kilitteki SESSIZ bosluk kilitsizlikten
       kotudur (ayni gerekce: test_docs._YER_ANAHTARLARI kapsam testi).

    Kisaltma bir donem SPA'da elle yaziliydi ("Kısmi tazelik", Veri.tsx)
    ve kenar cubugu ayni durumu baska sozcukle soyleyecekti.
    """
    ESIK = 36.0
    # freshness_status'un UC dali: fikstur yok / hepsi taze / kismen bayat
    vakalar = [{}, {"E0": 1.0}, {"E0": 1.0, "B1": 999.0}]
    goruldu = set()
    for yaslar in vakalar:
        # taze etiketi _tazelik_blok'un kullandigi metin (panel_api)
        metin, cip = panel.freshness_status(yaslar, ESIK, "Oranlar taze")
        goruldu.add(cip)
        kisa = panel.freshness_short(cip)
        assert kisa, cip
        assert kisa.lower() in metin.lower(), (cip, kisa, metin)
    assert goruldu == {"muted", "ok", "warn"}
    # 'bad' bugun uretilmiyor ama cip dagarciginda var (Ozet testi de o
    # kumeyi bekliyor) — kisaltmasi HAZIR olmali
    assert set(panel.FRESHNESS_SHORT) >= {"ok", "warn", "bad", "muted"}
    assert all(panel.FRESHNESS_SHORT.values())


# ---- Kupon Oner imza kumesi (ARCH-01 dilim 5, 2026-08-10) ------------------

def test_open_signatures_yalniz_acik_ve_ayni_bicim(conn):
    _, mids, _ = _kupon(conn, "OSa", n_legs=2)
    _kupon(conn, "OSb", status="lost")  # sonuclanmis kupon kumede yok
    sigs = coupon.open_signatures(conn)
    assert len(sigs) == 1
    # imza bicimi _leg_signature ile birebir ayni olmali — 'zaten kayitli'
    # kontrolu bu esitlige dayanir
    legs = [{"match_id": m, "market": "1x2", "outcome": "H"} for m in mids]
    assert coupon._leg_signature(legs) in sigs


# ---- CLV gosterim tekligi (2026-08-11, Hakan onayi) -----------------------

def test_clv_report_kaynak_filtresi_yok_readiness_var(conn):
    """KARAR DAYANAGI: iki fonksiyon FARKLI populasyon olcer.

    Panel bir donem ikisini de "CLV (kapanis farki)" etiketiyle gosteriyordu;
    okuyan hangisinin ne oldugunu ayirt edemezdi. Bu test iki populasyonun
    gercekten ayrildigini KILITLER — ayrilmasaydi karar dayanaksiz kalirdi.
    """
    from odds_sim import monitor

    mid = db.upsert_match(conn, league="E0", match_date="2026-08-01T18:00:00Z",
                          home_team="A", away_team="B", status="finished",
                          source="t", ftr="H", fthg=1, ftag=0)
    for kaynak in ("auto", "manual"):
        cid = conn.execute(
            """INSERT INTO coupons (created_at, kind, total_price, win_prob,
                                    ev, status, source)
               VALUES ('2026-08-01T10:00:00Z', 'single', 2.0, 0.5, 0.0,
                       'won', ?)""",
            (kaynak,)).lastrowid
        conn.execute(
            """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                        price, prob, result)
               VALUES (?, ?, '1x2', 'H', 2.0, 0.5, 'won')""", (cid, mid))
    # kapanis + kapanis-disi cekim (clv_report ikisini de ister)
    db.insert_odds(conn, mid, "b", "1x2", "H", 1.80, "closing")
    db.insert_odds(conn, mid, "b", "1x2", "H", 2.00, "2026-08-01T15:00:00Z")
    conn.commit()

    ham = monitor.clv_report(conn)
    assert set(ham["source"]) == {"auto", "manual"}, \
        "clv_report kaynak filtresi UYGULAMAMALI (karar bu ayrima dayaniyor)"
    assert len(ham) == 2
    # readiness AYNI veriden yalniz auto ayagi sayar
    hz = monitor.readiness(conn)
    assert hz["clv_n"] == 1, "readiness elle kuponu kanit defterine ALMAMALI"


# ---- Takim Gucleri saf fonksiyonlari (v2 turu, 2026-08-11) ----------------

class _SahteModel:
    """model.teams {ad: indis}, attack/defense dizi."""
    def __init__(self, teams, attack, defense):
        self.teams = teams
        self.attack = attack
        self.defense = defense


def test_strength_table_savunma_isaretini_tersler_ve_sirlar():
    """model.defense'te YUKSEK = KOTU savunma; harita 'sag-yukari = iyi'
    okunacagi icin isaret terslenir. Bu ters cevrilmezse iyi savunmali
    takimlar haritanin dibinde gorunurdu."""
    m = _SahteModel({"A": 0, "B": 1, "C": 2},
                    [0.2, 1.0, 0.6], [0.5, -0.3, 0.1])
    t = panel.strength_table(m, {"A", "B", "C"})
    assert [r["takim"] for r in t] == ["B", "C", "A"]      # hucum azalan
    assert [r["sira"] for r in t] == [1, 2, 3]
    assert t[0]["savunma"] == 0.3                          # -(-0.3)
    assert t[2]["savunma"] == -0.5                         # -(0.5)


def test_strength_table_sezon_disi_takimi_dislar():
    m = _SahteModel({"A": 0, "Kume_dusen": 1}, [0.2, 0.9], [0.1, 0.1])
    assert [r["takim"] for r in panel.strength_table(m, {"A"})] == ["A"]


def test_label_offsets_yakin_noktalari_alternatifler():
    rows = [{"takim": "A", "hucum": 1.0, "savunma": 0.50},
            {"takim": "B", "hucum": 1.001, "savunma": 0.501},   # A'ya cok yakin
            {"takim": "C", "hucum": 2.0, "savunma": 0.90}]
    o = panel.label_offsets(rows)
    assert o["A"] is False and o["B"] is True    # B alta alinir
    assert o["C"] is False


def test_label_offsets_ust_uste_ucluyu_zincirlemez():
    """Ard arda UC yakin nokta: alternatifleme ust-alt-ust gitmeli, yoksa
    ikinci ve ucuncu etiket yine cakisirdi.

    DIKKAT: esik ARALIGA GORELIDIR (%6/%10), yani kumeyi 'yakin' yapan sey
    uzaktaki bir noktanin araligi genisletmesidir. Esit araliga yayilmis
    noktalarda komsu mesafesi esigi asar ve alternatifleme hic calismaz —
    bu testin kurgusu o yuzden kume + uzak nokta.
    """
    rows = [{"takim": "T0", "hucum": 1.0000, "savunma": 0.5},
            {"takim": "T1", "hucum": 1.0001, "savunma": 0.5},
            {"takim": "T2", "hucum": 1.0002, "savunma": 0.5},
            {"takim": "Uzak", "hucum": 2.0, "savunma": 0.9}]
    o = panel.label_offsets(rows)
    assert [o["T0"], o["T1"], o["T2"]] == [False, True, False]
    assert o["Uzak"] is False


def test_label_offsets_dejenere_aralikta_cokmez():
    """'or 1' korumasi: ozdes ratingli ligde aralik 0 olur; esik 0'a duserse
    alternatifleme HIC calismazdi — tam da korunmak istenen vaka."""
    rows = [{"takim": "A", "hucum": 1.0, "savunma": 1.0},
            {"takim": "B", "hucum": 1.0, "savunma": 1.0}]
    o = panel.label_offsets(rows)
    assert o["B"] is True                       # ikincisi ALTA alinir
    assert panel.label_offsets([]) == {}


def test_league_recent_results_sezon_filtresi_YOK(conn):
    """recent_results sezon filtresi KOYMUYOR; toplu hali de koymamali.
    Ada bakip season=? eklemek sezon basinda TUM formlari bos dondururdu."""
    for i, (h, a, ftr) in enumerate([("A", "B", "H"), ("B", "A", "D"),
                                     ("A", "C", "A")]):
        db.upsert_match(conn, league="E0",
                        match_date=f"2026-05-{10 + i:02d}T18:00:00Z",
                        home_team=h, away_team=a, status="finished",
                        source="t", ftr=ftr, fthg=1, ftag=1, season="2526")
    conn.commit()
    f = panel.league_recent_results(conn, "E0")
    assert f["A"] == ["w", "d", "l"]     # eski -> yeni
    assert f["B"] == ["l", "d"]
    assert f["C"] == ["w"]


def test_league_recent_results_limit_ev_deplasman_BIRLIKTE(conn):
    """limit takim basina TOPLAM mac sayisidir, taraf basina DEGIL.

    Ilk yazimda ROW_NUMBER union'dan ONCE hesaplaniyordu (ev partition'i +
    deplasman partition'i ayri ayri) ve limit=5 isteyen cagiran takim
    basina 10 sonuc aliyordu — canli veride olculdu. Tek tarafli fikstur
    kullanan ilk test bunu GOREMEDI, o yuzden bu fikstur IKI TARAFLI.
    """
    for i in range(4):        # 4 ev maci
        db.upsert_match(conn, league="E0",
                        match_date=f"2026-05-{10 + i:02d}T18:00:00Z",
                        home_team="A", away_team=f"R{i}", status="finished",
                        source="t", ftr="H", fthg=1, ftag=0)
    for i in range(4):        # 4 deplasman maci
        db.upsert_match(conn, league="E0",
                        match_date=f"2026-05-{20 + i:02d}T18:00:00Z",
                        home_team=f"S{i}", away_team="A", status="finished",
                        source="t", ftr="H", fthg=1, ftag=0)
    conn.commit()
    seri = panel.league_recent_results(conn, "E0", limit=5)["A"]
    assert len(seri) == 5, f"limit taraf basina uygulanmis: {len(seri)}"
    # en yeni 5 mac deplasman agirlikli (4 deplasman + 1 ev) ve hepsi 'l'
    assert seri == ["w", "l", "l", "l", "l"]


def test_league_recent_results_tek_takim_sorgusuyla_AYNI(conn):
    """Toplu hal recent_results ile birebir ayni sonucu vermeli — ayrisirsa
    v1 ve v2 farkli form gosterirdi (I-05 sinifi drift)."""
    import random
    # S311 muaf: kriptografi degil, TOHUMLU test fiksturu (tekrarlanabilir
    # ev/deplasman karisimi uretiyor).
    rng = random.Random(7)  # noqa: S311
    takimlar = ["A", "B", "C", "D"]
    gun = 1
    for tur in range(6):
        rng.shuffle(takimlar)
        for ev, dep in ((takimlar[0], takimlar[1]), (takimlar[2], takimlar[3])):
            gun += 1
            db.upsert_match(conn, league="E0",
                            match_date=f"2026-04-{gun:02d}T18:00:00Z",
                            home_team=ev, away_team=dep, status="finished",
                            source="t", ftr=rng.choice(["H", "D", "A"]),
                            fthg=1, ftag=1)
    conn.commit()
    toplu = panel.league_recent_results(conn, "E0", limit=5)
    for takim in ("A", "B", "C", "D"):
        assert toplu[takim] == panel.recent_results(conn, takim, "E0", 5), takim


def test_season_xg_table_team_xg_summary_ile_ayni(conn):
    """Toplu sorgu tek-takim sorgusuyla AYNI sonucu vermeli — ayrisirsa
    v1 ve v2 farkli xG gosterirdi."""
    m1 = db.upsert_match(conn, league="E0", match_date="2026-05-10T18:00:00Z",
                         home_team="A", away_team="B", status="finished",
                         source="t", ftr="H", fthg=2, ftag=0, season="2526")
    m2 = db.upsert_match(conn, league="E0", match_date="2026-05-17T18:00:00Z",
                         home_team="B", away_team="A", status="finished",
                         source="t", ftr="D", fthg=1, ftag=1, season="2526")
    # xG upsert_match parametresi DEGILDIR; ayri UPDATE ile yazilir (xg.py)
    for mid, xh, xa in ((m1, 1.8, 0.7), (m2, 1.1, 1.5)):
        conn.execute("UPDATE matches SET xg_h = ?, xg_a = ? WHERE id = ?",
                     (xh, xa, mid))
    conn.commit()
    toplu = panel.season_xg_table(conn, "E0", "2526")
    for takim in ("A", "B"):
        tek = panel.team_xg_summary(conn, takim, "E0", "2526")
        assert toplu[takim][0] == pytest.approx(tek[0])
        assert toplu[takim][1] == pytest.approx(tek[1])
        assert toplu[takim][2] == tek[2]


def test_last_result_date_FEEDER_macini_da_sayar(conn):
    """Guc haritasinin "model tarihi" (DESIGN.md §8.7).

    Ratingler backtest.load_league'in HAVUZLADIGI evrenden gelir: ust lig
    + feeder tek egitim cercevesidir. Dolayisiyla feeder'da oynanan bir mac
    da ratingi tazeler; damga yalnizca ust lige bakarsa harita "eski"
    gorunur, oysa model o gun guncellenmistir.
    """
    from odds_sim import backtest

    ust = "D1"
    feeder = backtest.FEEDER_LEAGUE[ust]
    db.upsert_match(conn, league=ust, match_date="2026-05-01",
                    home_team="A", away_team="B", status="finished",
                    source="t", fthg=1, ftag=0, ftr="H")
    assert panel.last_result_date(conn, ust) == "2026-05-01"

    db.upsert_match(conn, league=feeder, match_date="2026-05-20",
                    home_team="C", away_team="D", status="finished",
                    source="t", fthg=2, ftag=2, ftr="D")
    assert panel.last_result_date(conn, ust) == "2026-05-20"

    # Sonucu OLMAYAN gelecek mac damgayi ileri TASIMAZ: rating egitim
    # verisinden gelir, fikstürden degil.
    db.upsert_match(conn, league=ust, match_date="2026-09-01",
                    home_team="A", away_team="C", status="scheduled",
                    source="t")
    assert panel.last_result_date(conn, ust) == "2026-05-20"


# --- IY/MS radari (2026-08-28) ------------------------------------------

_IYMS9 = {"1/1": 0.20, "1/X": 0.05, "1/2": 0.03, "X/1": 0.15, "X/X": 0.20,
          "X/2": 0.07, "2/1": 0.04, "2/X": 0.06, "2/2": 0.20}


def _radar_mac(conn, saat=6, lig="E0", ev="Ev", dep="Dep"):
    now = datetime.now(timezone.utc)
    return db.upsert_match(
        conn, league=lig,
        match_date=(now + timedelta(hours=saat)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        home_team=ev, away_team=dep, status="scheduled", source="t")


def test_htft_radar_etiket_market_basina_ve_suzgecler(conn):
    """Radar sorgusunun dort serti birden:
    (a) etiket secimi MARKET BASINA en son (created_at, model) — mac basina
        tek etiket secmek 8909 sinifi hatayi geri getirir: ht_ft'nin
        '+htft-c1' ek-son-ekli etiketi ht_score'un duz etiketini elerdi;
    (b) eski ht_ft etiketi Y-01 geregi okunmaz;
    (c) fallback'li mac DISLANIR;
    (d) kickoff'u gecmis mac listeye giremez."""
    et = model_name("E0")
    et_htft = et + "+htft-c1"

    m1 = _radar_mac(conn, ev="Yeni", dep="Etiket")
    for o, p in _IYMS9.items():  # eski etiket: daha erken damga, sisik prob
        db.upsert_prediction(conn, m1, "ht_ft", o, 0.9 if o == "2/1" else 0.01,
                             "dixon-eski", "2026-08-15T05:00:00Z")
    for o, p in _IYMS9.items():
        db.upsert_prediction(conn, m1, "ht_ft", o, p, et_htft,
                             "2026-08-15T06:00:00Z")
    for o, p in (("2-2", 0.05), ("diger", 0.12)):
        db.upsert_prediction(conn, m1, "ht_score", o, p, et,
                             "2026-08-15T06:00:00Z")

    m2 = _radar_mac(conn, ev="Fallback", dep="Takim")
    for o, p in _IYMS9.items():
        db.upsert_prediction(conn, m2, "ht_ft", o, p, et_htft,
                             "2026-08-15T06:00:00Z", fallback=True)

    m3 = _radar_mac(conn, saat=-2, ev="Basladi", dep="Takim")
    for o, p in _IYMS9.items():
        db.upsert_prediction(conn, m3, "ht_ft", o, p, et_htft,
                             "2026-08-15T06:00:00Z")

    m4 = _radar_mac(conn, ev="Yalniz", dep="Skor")  # iyms yok -> listede yok
    db.upsert_prediction(conn, m4, "ht_score", "2-2", 0.04, et,
                         "2026-08-15T06:00:00Z")
    conn.commit()

    radar = panel.htft_radar(conn)
    assert [m["match_id"] for m in radar] == [m1]
    mac = radar[0]
    assert mac["iyms"]["2/1"] == pytest.approx(0.04)   # eski 0.9 DEGIL (b)
    assert mac["iy_skor"] == {"2-2": 0.05, "diger": 0.12}  # (a)
    assert mac["ev"] == "Yeni" and mac["lig"] == "E0"


def test_htft_radar_iy_skor_yoksa_bos_sozluk(conn):
    et_htft = model_name("E0") + "+htft-c1"
    mid = _radar_mac(conn, ev="Eski", dep="Kosum")
    for o, p in _IYMS9.items():
        db.upsert_prediction(conn, mid, "ht_ft", o, p, et_htft,
                             "2026-08-15T06:00:00Z")
    conn.commit()
    radar = panel.htft_radar(conn)
    assert [m["match_id"] for m in radar] == [mid]
    assert radar[0]["iy_skor"] == {}  # ht_score henuz uretilmemis kosum
