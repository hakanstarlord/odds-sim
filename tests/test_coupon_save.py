"""save_coupon dogrulama kurallari (kod inceleme Y-12): bos/yarim kupon,
enum disi tur, sonsuz/aralik disi fiyat-olasilik deftere giremez; gecersiz
denemeler hicbir satir birakmaz (atomiklik).
"""

import pytest
from conftest import stamp_odds

from odds_sim import db
from odds_sim.coupon import save_coupon


def _mid(conn, h="VA"):
    return db.upsert_match(conn, league="E0", match_date="2099-05-01T18:00Z",
                           home_team=h, away_team="X", status="scheduled",
                           source="t")


def test_gecersiz_girdiler_reddedilir_ve_iz_birakmaz(conn):
    mid = _mid(conn)
    leg = {"match_id": mid, "market": "1x2", "outcome": "H",
           "price": 2.0, "p_est": 0.55}
    with pytest.raises(ValueError):   # bos bacak listesi
        save_coupon(conn, "single", [], 2.0, 0.5, 0.0)
    with pytest.raises(ValueError):   # tur enum disi
        save_coupon(conn, "cifte", [leg], 2.0, 0.5, 0.0)
    with pytest.raises(ValueError):   # kombine tek ayakla kurulamaz
        save_coupon(conn, "combo", [leg], 2.0, 0.5, 0.0)
    with pytest.raises(ValueError):   # tekli birden fazla ayak tasiyamaz
        save_coupon(conn, "single", [leg, dict(leg)], 4.0, 0.3, 0.0)
    with pytest.raises(ValueError):   # oran <= 1
        save_coupon(conn, "single", [dict(leg, price=0.9)], 0.9, 0.5, 0.0)
    with pytest.raises(ValueError):   # NaN olasilik
        save_coupon(conn, "single", [dict(leg, p_est=float("nan"))], 2.0, 0.5, 0.0)
    with pytest.raises(ValueError):   # olasilik > 1
        save_coupon(conn, "single", [dict(leg, p_est=1.5)], 2.0, 0.5, 0.0)
    with pytest.raises(ValueError):   # tutma olasiligi 0
        save_coupon(conn, "single", [leg], 2.0, 0.0, 0.0)
    with pytest.raises(ValueError):   # market bos
        save_coupon(conn, "single", [dict(leg, market="")], 2.0, 0.5, 0.0)

    # hicbir yarim kayit kalmadi
    assert conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM coupon_legs").fetchone()[0] == 0

    stamp_odds(conn, [leg])
    save_coupon(conn, "single", [leg], 2.0, 0.55, 0.1)  # gecerli girdi gecer
    assert conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 1


def test_eszamanli_kayit_yarisi_kilitle_engellenir(tmp_path):
    # Y-03 tam kapanis (karsi-degerlendirme): kontrol + insert yazma kilidi
    # (BEGIN IMMEDIATE) altinda kosar — iki baglantinin ayni anda kontrolu
    # gecip ayni maca iki acik kupon yazmasi imkansiz
    import sqlite3

    from odds_sim.coupon import ExposureError

    p = tmp_path / "yaris.db"
    c1 = db.connect(p)
    db.init_db(c1)
    mid = db.upsert_match(c1, league="E0", match_date="2099-06-01T18:00Z",
                          home_team="Yaris", away_team="Test",
                          status="scheduled", source="t")
    c1.commit()
    leg = {"match_id": mid, "market": "1x2", "outcome": "H",
           "price": 2.0, "p_est": 0.55}
    stamp_odds(c1, [leg])
    c2 = sqlite3.connect(p, timeout=0.2)
    c2.execute("PRAGMA foreign_keys = ON")

    c1.execute("BEGIN IMMEDIATE")            # 1. yazici kilidi tutuyor
    with pytest.raises(sqlite3.OperationalError):
        save_coupon(c2, "single", [leg], 2.0, 0.55, 0.1)  # 2. yazici giremez
    c1.rollback()

    save_coupon(c1, "single", [leg], 2.0, 0.55, 0.1)      # kilit serbest
    with pytest.raises(ExposureError):                     # kural yakalar
        save_coupon(c2, "single", [leg], 2.0, 0.55, 0.1)
    assert c1.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 1
    c1.close()
    c2.close()


def test_kayit_siniri_kickoff_ve_durum(conn):
    # Codex RISK-01: tarama/onbellek/oturum ne gosterirse gostersin,
    # baslamis ya da planli olmayan mac KAYIT SINIRINDA reddedilir
    from odds_sim.coupon import KickoffError

    gecmis = db.upsert_match(conn, league="E0", match_date="2020-01-01T18:00Z",
                             home_team="Gec", away_team="Mis",
                             status="scheduled", source="t")
    leg = {"match_id": gecmis, "market": "1x2", "outcome": "H",
           "price": 2.0, "p_est": 0.55}
    with pytest.raises(KickoffError):        # kickoff gecmis
        save_coupon(conn, "single", [leg], 2.0, 0.55, 0.1)
    bitti = db.upsert_match(conn, league="E0", match_date="2099-05-02T18:00Z",
                            home_team="Bit", away_team="Ti",
                            status="settled", source="t")
    with pytest.raises(KickoffError):        # gelecek tarihli ama planli degil
        save_coupon(conn, "single", [dict(leg, match_id=bitti)], 2.0, 0.55, 0.1)
    with pytest.raises(KickoffError):        # fiksturu olmayan match_id
        save_coupon(conn, "single", [dict(leg, match_id=99999)], 2.0, 0.55, 0.1)
    assert conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 0


def test_kayit_siniri_kanonik_ozet(conn):
    # Codex RISK-04: ozet alanlar dogrulanmis ayaklardan yeniden kurulur;
    # sisirilmis ozet reddedilir, elle yuvarlama kabul edilip deftere
    # KANONIK deger yazilir
    m1, m2 = _mid(conn, "K1"), _mid(conn, "K2")
    legs = [{"match_id": m1, "market": "1x2", "outcome": "H",
             "price": 2.0, "p_est": 0.55},
            {"match_id": m2, "market": "1x2", "outcome": "H",
             "price": 1.8, "p_est": 0.6}]
    with pytest.raises(ValueError):          # toplam oran sisirilmis
        save_coupon(conn, "combo", legs, 8.0, 0.33, 1.64)
    with pytest.raises(ValueError):          # olasilik sisirilmis
        save_coupon(conn, "combo", legs, 3.6, 0.9, 2.24)
    stamp_odds(conn, legs)
    cid = save_coupon(conn, "combo", legs, 3.6, 0.33, 0.19)  # yuvarlama gecer
    tp, wp, ev = conn.execute(
        "SELECT total_price, win_prob, ev FROM coupons WHERE id=?",
        (cid,)).fetchone()
    assert tp == pytest.approx(3.6)
    assert wp == pytest.approx(0.55 * 0.6)         # kanonik carpim
    assert ev == pytest.approx(0.55 * 0.6 * 3.6 - 1)


def test_kayit_siniri_pay_kanonik(conn):
    # Codex RISK-04: cagiranin kelly8 alani stake'i BELIRLEYEMEZ — pay
    # p/orandan Kelly/8 + tavan disipliniyle yeniden hesaplanir
    from odds_sim import bankroll

    bankroll.set_bankroll(conn, 8000)
    mid = _mid(conn, "PAY")
    leg = {"match_id": mid, "market": "1x2", "outcome": "H", "price": 2.0,
           "p_est": 0.55, "kelly8": 0.99}          # sisirilmis kelly8
    stamp_odds(conn, [leg])
    cid = save_coupon(conn, "single", [leg], 2.0, 0.55, 0.1)
    share, tl = conn.execute(
        "SELECT stake_share, stake_tl FROM coupons WHERE id=?",
        (cid,)).fetchone()
    assert share == pytest.approx(0.0125)          # (2x0.55-1)/8 = tavan
    assert tl == 100.0                             # 8000 x 0.0125


def test_kayit_siniri_carpim_tasmasi_tekrar_ve_tavan(conn):
    # 2. tur sinir deneyleri (Codex): sonlu ayaklarin carpimi inf'e tasarsa
    # kayit ACIK hatayla reddedilir (eski akis inf'i deftere yazabiliyordu —
    # inf > inf karsilastirmasi uyusmazlik testinden sessizce geciyordu);
    # ayni maca iki ayakli "kombine" ve ayak tavani da sinirda kesilir
    m1, m2 = _mid(conn, "T1"), _mid(conn, "T2")
    tasan = [{"match_id": m1, "market": "1x2", "outcome": "H",
              "price": 1e200, "p_est": 0.5},
             {"match_id": m2, "market": "1x2", "outcome": "H",
              "price": 1e200, "p_est": 0.5}]
    with pytest.raises(ValueError, match="Kanonik toplam oran"):
        save_coupon(conn, "combo", tasan, 1e300, 0.25, 0.1)
    dup = [{"match_id": m1, "market": "1x2", "outcome": "H",
            "price": 2.0, "p_est": 0.55},
           {"match_id": m1, "market": "totals", "outcome": "over2.5",
            "price": 1.8, "p_est": 0.6}]
    with pytest.raises(ValueError, match="birden fazla ayak"):
        save_coupon(conn, "combo", dup, 3.6, 0.33, 0.19)
    kalabalik = [{"match_id": 100 + i, "market": "1x2", "outcome": "H",
                  "price": 1.5, "p_est": 0.7} for i in range(9)]
    with pytest.raises(ValueError, match="Ayak tavani"):
        save_coupon(conn, "combo", kalabalik, 38.4, 0.04, 0.1)
    assert conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 0


def test_kayit_siniri_goreli_tolerans(conn):
    # 2. tur duzeltmesi: kucuk olasilikta tolerans GORELI — canon 0.100
    # icin 0.109 (%9 sapma) eski mutlak toleranstan geciyordu, artik gecmez
    m1, m2 = _mid(conn, "G1"), _mid(conn, "G2")
    legs = [{"match_id": m1, "market": "1x2", "outcome": "H",
             "price": 2.0, "p_est": 0.2},
            {"match_id": m2, "market": "1x2", "outcome": "H",
             "price": 2.0, "p_est": 0.5}]        # canon_prob = 0.100
    with pytest.raises(ValueError, match="Tutma olasiligi"):
        save_coupon(conn, "combo", legs, 4.0, 0.109, 0.0)


def test_kayit_siniri_oran_revizyonu(conn):
    # Codex RISK-01 kalani (2. tur): ayagin fiyati son (closing-disi)
    # cekimde birebir bulunmali ve cekim MAX_ODDS_AGE_H'den taze olmali —
    # bayat karttan gelen eski fiyat deftere giremez
    from odds_sim.coupon import StaleOddsError
    from odds_sim.zaman import utc_now_iso

    mid = _mid(conn, "OR")
    conn.commit()   # sinir reddindeki rollback ortuk transaction'i da
    leg = {"match_id": mid, "market": "1x2", "outcome": "H",  # geri alir
           "price": 2.0, "p_est": 0.55}
    with pytest.raises(StaleOddsError):        # hic cekim yok
        save_coupon(conn, "single", [leg], 2.0, 0.55, 0.1)

    db.insert_odds(conn, mid, "b", "1x2", "H", 2.0, "2020-01-01T00:00:00Z")
    conn.commit()
    with pytest.raises(StaleOddsError):        # cekim var ama bayat (>36h)
        save_coupon(conn, "single", [leg], 2.0, 0.55, 0.1)

    db.insert_odds(conn, mid, "b", "1x2", "H", 2.05, utc_now_iso())
    conn.commit()
    with pytest.raises(StaleOddsError):        # taze cekimde FARKLI fiyat
        save_coupon(conn, "single", [leg], 2.0, 0.55, 0.1)

    cid = save_coupon(conn, "single", [dict(leg, price=2.05)],
                      2.05, 0.55, 0.1275)      # guncel fiyatla gecer
    assert cid
