import pandas as pd
import pytest
from conftest import stamp_odds

from odds_sim import coupon, db
from odds_sim.coupon import (allocate_singles, auto_save_daily, build_combos,
                             build_singles)


def _leg(match_id, date, p_est, price, kelly8, ev=None, league="E0",
         market="1x2"):
    return {"match_id": match_id, "date": date, "market": market,
            "outcome": "H", "league": league,
            "p_est": p_est, "price": price, "ev": ev if ev is not None
            else p_est * price - 1, "kelly8": kelly8}


def test_allocate_prefers_ev_per_variance_not_raw_ev():
    # A: EV daha yuksek ama varyansi cok buyuk; B: EV/varyans orani ustun.
    # Tavan ikisine yetmiyor -> butce B'ye gitmeli (eski EV-sirali mantik A'yi alirdi)
    a = _leg(1, "2099-01-01T18:00Z", p_est=0.32, price=3.50, kelly8=0.04)  # ev=%12
    b = _leg(2, "2099-01-01T18:30Z", p_est=0.60, price=1.80, kelly8=0.04)  # ev=%8
    chosen = allocate_singles([a, b], cap=0.07)
    assert [leg["match_id"] for leg in chosen] == [2]


def test_allocate_skips_and_continues():
    # sigmayan aday atlanir ama kucuk paylı sonraki aday butceyi doldurur
    legs = [_leg(1, "2099-01-01T18:00Z", 0.60, 1.70, kelly8=0.05),
            _leg(2, "2099-01-01T18:15Z", 0.58, 1.75, kelly8=0.04),
            _leg(3, "2099-01-01T19:00Z", 0.55, 1.80, kelly8=0.015)]
    chosen = allocate_singles(legs, cap=0.07)
    ids = {leg["match_id"] for leg in chosen}
    assert 1 in ids and 3 in ids and 2 not in ids


def test_allocate_windows_independent():
    # farkli 2 saatlik pencereler ayri butce kullanir
    legs = [_leg(1, "2099-01-01T14:00Z", 0.60, 1.80, kelly8=0.05),
            _leg(2, "2099-01-01T20:00Z", 0.60, 1.80, kelly8=0.05)]
    assert len(allocate_singles(legs, cap=0.07)) == 2


def test_allocate_max_per_window():
    # farkli liglerden adaylar: grup kisiti devreye girmez, pencere siniri sayar
    legs = [_leg(i, "2099-01-01T18:00Z", 0.60, 1.80, kelly8=0.01,
                 league=f"L{i}")
            for i in range(1, 6)]
    assert len(allocate_singles(legs, cap=0.07, max_per_window=3)) == 3


def test_allocate_diversification_same_league_market():
    # ayni pencerede ayni (lig, market) grubundan en fazla 2 aday; ucuncusu
    # yerine farkli marketten aday girer (gizli korelasyon siniri)
    legs = [_leg(1, "2099-01-01T18:00Z", 0.60, 1.80, kelly8=0.01),
            _leg(2, "2099-01-01T18:10Z", 0.59, 1.80, kelly8=0.01),
            _leg(3, "2099-01-01T18:20Z", 0.58, 1.80, kelly8=0.01),
            _leg(4, "2099-01-01T18:30Z", 0.52, 1.80, kelly8=0.01,
                 market="totals")]
    chosen = allocate_singles(legs, cap=0.07, max_per_window=3)
    ids = {leg["match_id"] for leg in chosen}
    assert ids == {1, 2, 4}  # 3. ayni-grup aday elendi, totals girdi


def _picks(rows):
    cols = ["match_id", "date", "match", "market", "outcome",
            "p_model", "p_market", "p_est", "price", "bookmaker", "ev", "kelly8"]
    df = pd.DataFrame(rows, columns=["match_id", "market", "outcome", "p_est", "price", "ev"])
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    return df[cols]


PICKS = _picks([
    (1, "1x2", "H", 0.50, 2.20, 0.10),
    (2, "1x2", "A", 0.35, 3.30, 0.155),
    (3, "totals", "over2.5", 0.55, 2.00, 0.10),
    (4, "1x2", "H", 0.04, 30.0, 0.20),   # uzun oran tuzagi: en yuksek EV ama dusuk olasilik
    (5, "1x2", "D", 0.28, 3.80, 0.064),
])


def test_min_prob_filters_longshots():
    singles = build_singles(PICKS, top=10)
    assert all(s["p_est"] >= 0.10 for s in singles)
    assert 4 not in [s["match_id"] for s in singles]


def test_combo_math():
    combos = build_combos(PICKS, legs=3, top=1)
    c = combos[0]
    assert len(c["legs"]) == 3
    price = 1.0
    prob = 1.0
    for leg in c["legs"]:
        price *= leg["price"]
        prob *= leg["p_est"]
    assert abs(c["total_price"] - price) < 1e-9
    assert abs(c["ev"] - (prob * price - 1)) < 1e-9


def test_one_pick_per_match():
    extra = _picks([(1, "totals", "over2.5", 0.60, 1.90, 0.14),
                    (1, "1x2", "H", 0.50, 2.20, 0.10),
                    (2, "1x2", "A", 0.35, 3.30, 0.155),
                    (3, "1x2", "H", 0.45, 2.40, 0.08)])
    combos = build_combos(extra, legs=2, top=10)
    for c in combos:
        match_ids = [leg["match_id"] for leg in c["legs"]]
        assert len(match_ids) == len(set(match_ids))


def test_open_match_ids_and_exposure_guard(conn):
    from odds_sim.coupon import open_match_ids, save_coupon
    m1 = db.upsert_match(conn, league="E0", match_date="2099-02-01T18:00Z",
                         home_team="X1", away_team="Y1",
                         status="scheduled", source="test")
    m2 = db.upsert_match(conn, league="E0", match_date="2099-02-01T20:00Z",
                         home_team="X2", away_team="Y2",
                         status="scheduled", source="test")
    assert open_match_ids(conn) == set()
    leg1 = {"match_id": m1, "market": "1x2", "outcome": "H",
            "price": 1.8, "p_est": 0.6}
    leg2 = {"match_id": m2, "market": "1x2", "outcome": "H",
            "price": 1.9, "p_est": 0.55}
    stamp_odds(conn, [leg1, leg2])
    save_coupon(conn, "single", [leg1], 1.8, 0.6, 0.08, source="test")
    assert open_match_ids(conn) == {m1}
    # kapali kupon maruziyet sayilmaz
    cid = save_coupon(conn, "single", [leg2], 1.9, 0.55, 0.05, source="test")
    conn.execute("UPDATE coupons SET status='won' WHERE id=?", (cid,))
    conn.commit()
    assert open_match_ids(conn) == {m1}

    # merkezi kural (Y-03): acik kuponlu maca HICBIR yoldan ikinci kupon
    # acilamaz — farkli market bile olsa kayit sinirinda reddedilir
    import pytest

    from odds_sim.coupon import ExposureError
    with pytest.raises(ExposureError):
        save_coupon(conn, "single",
                    [{"match_id": m1, "market": "totals", "outcome": "over2.5",
                      "price": 2.0, "p_est": 0.5}], 2.0, 0.5, 0.0)
    # kapali kuponun maci (m2) yeniden acilabilir
    save_coupon(conn, "single", [leg2], 1.9, 0.55, 0.05, source="test")


def test_auto_save_respects_exposure(conn):
    # acik kuponu olan maca otomatik rutin yeniden kupon acmamali
    from odds_sim.coupon import save_coupon
    for i in range(1, 6):
        db.upsert_match(conn, league="E0", match_date=f"2099-01-0{i}T12:00Z",
                        home_team=f"H{i}", away_team=f"A{i}",
                        status="scheduled", source="test")
    # mac 1'e onceden acilmis (farkli imzali) bir kupon var
    _manuel = {"match_id": 1, "market": "totals", "outcome": "under2.5",
               "price": 2.0, "p_est": 0.5}
    stamp_odds(conn, [_manuel])
    stamp_odds(conn, PICKS.to_dict("records"))  # oto kayitlar icin fiyatlar
    save_coupon(conn, "single", [_manuel], 2.0, 0.5, 0.0, source="test")
    # horizon_days=0: bu test MARUZIYETI olcer, ufku degil. PICKS'in 'date'
    # kolonu bos ve maclar 2099'da — varsayilan ufuk her sey dusurur ve test
    # SESSIZCE yesil gecerdi (olctugu seyi kaybederek).
    auto_save_daily(conn, PICKS, horizon_days=0)
    legs_matches = {r[0] for r in conn.execute(
        """SELECT DISTINCT l.match_id FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           WHERE c.source = 'auto'""")}
    assert 1 not in legs_matches  # mac 1 maruziyet nedeniyle atlandi


def test_delete_manual_coupon_kurallari(conn):
    """Silme yalnizca manuel + acik: oto akis ve sonuclanmislar kanittir."""
    import pytest

    from odds_sim import db, makas
    from odds_sim.coupon import delete_manual_coupon, save_coupon

    def _mid(h):
        return db.upsert_match(conn, league="E0", match_date="2099-08-15",
                               home_team=h, away_team="Test", source="t",
                               status="scheduled")

    def _leg(mid):
        leg = {"match_id": mid, "market": "1x2", "outcome": "H", "price": 2.0,
               "p_est": 0.55, "kelly8": 0.01}
        stamp_odds(conn, [leg])
        return leg

    mid = _mid("Sil")
    manuel = save_coupon(conn, "single", [_leg(mid)], 2.0, 0.55, 0.1)  # manual
    oto = save_coupon(conn, "single", [_leg(_mid("Sil2"))], 2.0, 0.55, 0.1,
                      source="auto")
    makas.add_quote(conn, conn.execute(
        "SELECT id FROM coupon_legs WHERE coupon_id=?", (manuel,)).fetchone()[0],
        1.9)

    with pytest.raises(ValueError):          # oto silinemez
        delete_manual_coupon(conn, oto)
    with pytest.raises(ValueError):          # olmayan kupon
        delete_manual_coupon(conn, 99999)

    kapali = save_coupon(conn, "single", [_leg(_mid("Sil3"))], 2.0, 0.55, 0.1)
    conn.execute("UPDATE coupons SET status='won' WHERE id=?", (kapali,))
    conn.commit()
    with pytest.raises(ValueError):          # sonuclanmis silinemez
        delete_manual_coupon(conn, kapali)

    delete_manual_coupon(conn, manuel)       # manuel + acik: silinir
    assert conn.execute("SELECT COUNT(*) FROM coupons WHERE id=?",
                        (manuel,)).fetchone()[0] == 0
    # ayaklar ve olcumler CASCADE ile gitti
    assert conn.execute("SELECT COUNT(*) FROM coupon_legs WHERE coupon_id=?",
                        (manuel,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM platform_quotes").fetchone()[0] == 0
    # silinen kuponun maci yeniden maruziyete ACILDI (Y-03 ile tutarli)
    save_coupon(conn, "single", [_leg(mid)], 2.0, 0.55, 0.1)


def test_delete_all_manual_open(conn):
    """Toplu silme de ayni kanit kurallarina uyar: yalnizca manuel + acik."""
    from odds_sim import db
    from odds_sim.coupon import delete_all_manual_open, save_coupon

    # kickoff'lar AYRI 2 saatlik pencerelere dagitilir: RISK-03 kayit siniri
    # auto kuponu dolu pencereye sokmaz — bu testin konusu silme, pencere
    # degil (saatsiz tarih tum gunu TEK pencere sayardi)
    def _leg(h, saat):
        mid = db.upsert_match(conn, league="E0",
                              match_date=f"2099-08-15T{saat}:00Z",
                              home_team=h, away_team="Sil", source="t",
                              status="scheduled")
        leg = {"match_id": mid, "market": "1x2", "outcome": "H", "price": 2.0,
               "p_est": 0.55, "kelly8": 0.01}
        stamp_odds(conn, [leg])
        return leg

    for i in range(3):
        save_coupon(conn, "single", [_leg(f"T{i}", 10 + 2 * i)],
                    2.0, 0.55, 0.1)                                # manuel acik
    save_coupon(conn, "single", [_leg("T3", 16)], 2.0, 0.55, 0.1, source="auto")
    kapali = save_coupon(conn, "single", [_leg("T4", 18)], 2.0, 0.55, 0.1)
    conn.execute("UPDATE coupons SET status='lost' WHERE id=?", (kapali,))
    conn.commit()

    assert delete_all_manual_open(conn) == 3
    kalanlar = {(s, st) for s, st in conn.execute(
        "SELECT source, status FROM coupons")}
    assert kalanlar == {("auto", "open"), ("manual", "lost")}  # dokunulmadi
    assert delete_all_manual_open(conn) == 0  # ikinci kosuda silecek sey yok


def test_report_slippage_column(conn):
    # kazanan 2 ayakli kombine: slip'li getiri ayak basina %1 kirpilmis
    # fiyatlarin carpimi olmali; kaybeden kuponda slip fark yaratmaz
    from odds_sim.coupon import save_coupon
    from odds_sim.settle import report
    m1 = db.upsert_match(conn, league="E0", match_date="2099-04-01T18:00Z",
                         home_team="S1", away_team="T1x",
                         status="scheduled", source="test")
    m2 = db.upsert_match(conn, league="E0", match_date="2099-04-01T20:00Z",
                         home_team="S2", away_team="T2x",
                         status="scheduled", source="test")
    legs = [{"match_id": m1, "market": "1x2", "outcome": "H",
             "price": 2.0, "p_est": 0.55},
            {"match_id": m2, "market": "1x2", "outcome": "H",
             "price": 2.0, "p_est": 0.55}]
    stamp_odds(conn, legs)
    cid = save_coupon(conn, "combo", legs, 4.0, 0.3, 0.2, source="test")
    conn.execute("UPDATE coupons SET status='won' WHERE id=?", (cid,))
    conn.commit()
    r = report(conn)
    assert r["returned"] == 4.0
    assert abs(r["returned_slip"] - 1.98 * 1.98) < 1e-9
    assert r["roi_slip"] < r["roi"]


def test_auto_save_dedup(conn):
    for i in range(1, 6):
        db.upsert_match(conn, league="E0", match_date=f"2099-01-0{i}T12:00Z",
                        home_team=f"H{i}", away_team=f"A{i}",
                        status="scheduled", source="test")
    stamp_odds(conn, PICKS.to_dict("records"))
    ids1 = auto_save_daily(conn, PICKS, horizon_days=0)   # bkz. ufuk notu
    assert len(ids1) > 0
    ids2 = auto_save_daily(conn, PICKS, horizon_days=0)  # ayni secimler tekrar kaydedilmemeli
    assert ids2 == []
    sources = {r[0] for r in conn.execute("SELECT source FROM coupons")}
    assert sources == {"auto"}


# ---- pencere butcesi gerekcesi (2026-07-27) --------------------------------
# Panelin gosterdigi gerekce ile rutinin uyguladigi kural AYRISAMAZ:
# allocate_singles ve window_note ayni gecisi paylasir.

def _ayak(mid, saat, kelly, lig="E0", mkt="1x2", oc="H", ev=0.05, p=0.55,
         price=1.9):
    return {"match_id": mid, "league": lig, "market": mkt, "outcome": oc,
            "date": f"2026-08-15T{saat:02d}:00:00Z", "kelly8": kelly,
            "ev": ev, "p_est": p, "price": price}


def test_window_note_adet_sinirini_soyler():
    # ayni 2 saatlik pencerede 4 aday, tavan bol -> 4.'su adet sinirina takilir
    pool = [_ayak(i, 18, 0.005, mkt=("1x2" if i % 2 else "totals"),
                 oc=("H" if i % 2 else "over2.5"), ev=0.09 - i * 0.01)
            for i in range(4)]
    secilen = coupon.allocate_singles(pool)
    notlar = coupon.window_note(pool)
    assert len(secilen) == 3
    assert len(notlar) == 1 and list(notlar.values()) == ["count"]


def test_window_note_grup_tavani():
    # ayni (lig, market) grubundan pencereye en fazla 2
    pool = [_ayak(i, 20, 0.004, ev=0.09 - i * 0.01) for i in range(3)]
    assert len(coupon.allocate_singles(pool)) == 2
    assert list(coupon.window_note(pool).values()) == ["group"]


def test_window_note_kasa_tavani():
    # iki aday tek basina %7 tavanini asiyor; ikincisi 'cap' alir
    pool = [_ayak(0, 14, 0.05, ev=0.09),
            _ayak(1, 14, 0.05, mkt="totals", oc="over2.5", ev=0.08)]
    assert len(coupon.allocate_singles(pool)) == 1
    assert list(coupon.window_note(pool).values()) == ["cap"]


def test_window_note_farkli_pencerede_hepsi_gecer():
    pool = [_ayak(0, 14, 0.01), _ayak(1, 18, 0.01), _ayak(2, 22, 0.01)]
    assert len(coupon.allocate_singles(pool)) == 3
    assert coupon.window_note(pool) == {}


def test_window_note_allocate_ile_tutarli():
    # giren adayin notu YOK, girmeyenin notu VAR — ikisi ayrisamaz
    pool = [_ayak(i, 18 + (i % 2) * 4, 0.02,
                 lig=("E0" if i < 4 else "SP1"),
                 mkt=("1x2" if i % 3 else "totals"),
                 oc=("H" if i % 3 else "over2.5"), ev=0.12 - i * 0.01)
            for i in range(8)]
    secilen = {coupon._note_key(leg) for leg in coupon.allocate_singles(pool)}
    notlar = coupon.window_note(pool)
    for leg in pool:
        k = coupon._note_key(leg)
        assert (k in secilen) == (k not in notlar), k
    assert set(notlar.values()) <= set(coupon.WINDOW_NOTES)


def test_bookmark_key_icerikten():
    # Codex UI-01: yer imi anahtari sira numarasi degil ICERIK — yeni
    # uretimde eski isaret baska kupona tasinamaz
    legs = [{"match_id": 5, "market": "1x2", "outcome": "H", "price": 2.05}]
    k1 = coupon.bookmark_key("single", legs)
    assert k1.startswith("bm_single_")
    assert k1 == coupon.bookmark_key("single", [dict(legs[0])])  # deterministik
    # fiyat anahtara dahil: ayni secimin farkli fiyatli uretimi yeni anahtar
    assert k1 != coupon.bookmark_key("single", [dict(legs[0], price=2.10)])
    assert k1 != coupon.bookmark_key("combo", legs)  # tur da ayirt eder


def test_any_started_kart_suzgeci():
    # 2. tur (Codex RISK-01): Kupon Oner kartlari oturum durumundan cizilir,
    # tarama suzgecinden gecmez — bu yardimci her cizimde uygulanir
    now = pd.Timestamp("2026-08-08T12:00:00Z")
    gecmis = {"match_id": 1, "date": "2026-08-08T11:00"}
    gelecek = {"match_id": 2, "date": "2026-08-08T13:00"}
    assert coupon.any_started([gelecek], now) is False
    assert coupon.any_started([gecmis], now) is True
    assert coupon.any_started([gelecek, gecmis], now) is True  # tek ayak yeter
    # cozulmeyen tarih karti DUSURMEZ (gosterim fail-open; asil savunma
    # kayit sinirinda)
    assert coupon.any_started([{"match_id": 3, "date": ""}], now) is False


# ---- rutin ufku (Hakan karari, 2026-08-14) --------------------------------
# Gunluk otomatik kagit kupon YALNIZ MAX_HORIZON_DAYS takvim gunu icindeki
# maclardan acilir. Gerekce kolaylik degil KANIT KALITESI: Turkiye
# platformlarinin bulten ufku ~2-3 gun, yani 28 gun once "acilan" kupon o gun
# canlida ACILAMAZDI; ustelik cok erken alinan fiyat kapanisi dogal olarak
# daha cok yener ve ufuksuz defter CLV'yi iyimser tarafa kaydirir.


def _ufuk_picks(gun_sonra_listesi):
    """Her aday icin kickoff = simdi + N gun (yerel gun ekseninde olculur)."""
    import pandas as pd
    from odds_sim import zaman

    simdi = pd.Timestamp.now(tz="UTC")
    satirlar = []
    for i, gun in enumerate(gun_sonra_listesi, start=1):
        # yerel gunun ORTASI: gun sinirina yakin kosumda test kaymasin
        yerel = (simdi.tz_convert(zaman.LOCAL_TZ) + pd.Timedelta(days=gun)
                 ).normalize() + pd.Timedelta(hours=12)
        satirlar.append({
            "match_id": i, "league": "E0",
            "date": yerel.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),
            "match": f"M{i} - X", "market": "1x2", "outcome": "H",
            "p_model": 0.55, "p_market": 0.50, "p_est": 0.55, "price": 2.0,
            "bookmaker": "b1", "odds_age_h": 1.0, "ev": 0.10, "kelly8": 0.0125,
            "tradeable": True,
        })
    return pd.DataFrame(satirlar)


def test_within_horizon_bugun_dahil_N_takvim_gunu():
    """Sinir YEREL GUN eksenindedir (panelin '3 gün' cipiyle AYNI kaynak:
    zaman.local_day_bounds), 'simdi + 72 saat' DEGIL."""
    picks = _ufuk_picks([0, 1, 2, 3, 10])
    kalan = coupon.within_horizon(picks, days=3)
    assert list(kalan["match_id"]) == [1, 2, 3]        # bugun + 2 gun
    # days<=0 => sinir yok (mevcut cagiranlar ve elle akis icin)
    assert len(coupon.within_horizon(picks, days=0)) == 5


def test_within_horizon_cozulemeyen_tarihi_DUSURUR():
    """Fail-closed, value.drop_started ile ayni yon: tarihi bilinmeyen mac
    'belki uyar' diye pencereye alinmaz."""
    picks = _ufuk_picks([0])
    picks.loc[0, "date"] = ""
    assert coupon.within_horizon(picks, days=3).empty


def test_auto_save_daily_UFUK_DISINDAKI_maci_kupona_almaz(conn):
    """Rutinin varsayilani MAX_HORIZON_DAYS'tir — cagiran parametre
    vermese de sinir uygulanir (cli.py `daily` boyle cagiriyor).

    picks'teki match_id GERCEK satir id'sidir: upsert_match'in dondurdugu
    id kullanilir, yoksa kupon ayaklari baska bir maca baglanir ve test
    dogru seyi olcmez.
    """
    picks = _ufuk_picks([1, 20])
    gercek = [db.upsert_match(conn, league="E0", match_date=r.date,
                              home_team=f"M{r.match_id}", away_team="X",
                              status="scheduled", source="test")
              for r in picks.itertuples()]
    picks["match_id"] = gercek
    stamp_odds(conn, picks.to_dict("records"))

    ids = auto_save_daily(conn, picks)
    assert ids, "yakin mactan kupon acilmaliydi"
    kupon_maclari = {r[0] for r in conn.execute(
        "SELECT DISTINCT match_id FROM coupon_legs")}
    yakin, uzak = gercek
    assert yakin in kupon_maclari       # 1 gun sonraki mac girer
    assert uzak not in kupon_maclari    # 20 gun sonraki mac GIRMEZ

    # ufuk KAPATILINCA ayni cagri uzak maci da alir (sinirin gercekten
    # ufuktan geldigini gosterir — baska bir kapiya takilmiyor)
    auto_save_daily(conn, picks, horizon_days=0)
    assert uzak in {r[0] for r in conn.execute(
        "SELECT DISTINCT match_id FROM coupon_legs")}


# --------------------------------------------------------------------------
# M8 (5. bagimsiz kod incelemesi, 2026-08-14): kayit kapisinin BEKLENEN
# reddi partiyi VE gunun kalan islerini dusuruyordu.
# --------------------------------------------------------------------------

def _m8_ortam(conn):
    """Ucu de gecerli, ucu de AYRI pencerede uc tekli aday."""
    picks = _ufuk_picks([0, 1, 2])
    gercek = [db.upsert_match(conn, league="E0", match_date=r.date,
                              home_team=f"M8-{r.match_id}", away_team="X",
                              status="scheduled", source="test")
              for r in picks.itertuples()]
    picks["match_id"] = gercek
    stamp_odds(conn, picks.to_dict("records"))
    return picks, gercek


@pytest.mark.parametrize("hata", [
    coupon.WindowBudgetError("pencere dolu"),
    coupon.ExposureError("acik kuponlu mac"),
    coupon.KickoffError("kickoff gecti"),
    coupon.StaleOddsError("fiyat son cekimde yok"),
])
def test_m8_kapi_reddi_PARTIYI_dusurmez(conn, monkeypatch, capsys, hata):
    """Raporun olctugu senaryonun birebir kendisi: 3 gecerli adayin
    ILKINE hata enjekte edilir.

    Eskiden yalniz WindowBudgetError yakalaniyordu; digerlerinde dongu
    kiriliyor ve istisna cli.cmd_daily'e kadar sizip settle.report /
    monitor / xG dilimi / makas olcumunu de dusuruyordu. Olcum: 3 cagri
    yerine 1 cagri.
    """
    picks, gercek = _m8_ortam(conn)
    cagrilar = []
    orijinal = coupon.save_coupon

    def sahte(conn_, kind, legs_, *a, **kw):
        cagrilar.append(int(legs_[0]["match_id"]))
        if len(cagrilar) == 1:
            raise hata
        return orijinal(conn_, kind, legs_, *a, **kw)

    monkeypatch.setattr(coupon, "save_coupon", sahte)
    ids = coupon.auto_save_daily(conn, picks, top_combos=0)

    assert len(cagrilar) == 3, "ilk red kalan adaylari da dusurdu"
    assert len(ids) == 2, "reddedilmeyen iki aday kaydedilmeliydi"
    # ATLAMA SESSIZ DEGIL (ufuk kirpmasiyla ayni ilke): hem gerekce hem ozet
    cikti = capsys.readouterr().out
    assert coupon.gate_reason(hata) in cikti
    assert "kayit kapisinda elendi" in cikti


def test_m8_BEKLENMEYEN_hata_akisi_durdurmaya_devam_eder(conn, monkeypatch):
    """Kapi listesi genisletildi diye 'her hatayi yut'a donusmedi.

    _validate_coupon'un ciplak ValueError'lari cagiran/uretim hatasidir;
    sessizce yutulursa bozuk aday uretimi gorunmez olurdu. DIKKAT:
    WindowBudgetError bir ValueError ALT SINIFIDIR — bu test `except
    ValueError` genellemesini de yakalar.
    """
    picks, _ = _m8_ortam(conn)

    def sahte(*_a, **_kw):
        raise ValueError("Bos bacak listesi — kupon en az bir ayak icerir")

    monkeypatch.setattr(coupon, "save_coupon", sahte)
    with pytest.raises(ValueError, match="Bos bacak listesi"):
        coupon.auto_save_daily(conn, picks, top_combos=0)


def test_m8_atlanan_kombinenin_ETIKETI_gercek_gerekceyi_tasir(capsys):
    """print_combos her reddi 'macinda acik kupon var' diye etiketliyordu —
    tek sebep yakalandigi surece dogruydu, artik yanlis bilgi olurdu."""
    combos = [{"legs": [], "total_price": 2.0, "win_prob": 0.5, "ev": 0.0}]
    coupon.print_combos(combos, [None], ["bayat fiyat"])
    assert "[atlandi: bayat fiyat]" in capsys.readouterr().out
    coupon.print_combos(combos, [None])          # gerekce verilmediyse
    assert "[atlandi: kayit kapisi]" in capsys.readouterr().out
