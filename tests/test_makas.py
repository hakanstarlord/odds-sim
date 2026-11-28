"""Turkiye makas olcumu: kayit, makas/taban matematigi, rapor."""

import pytest

from odds_sim import bankroll, db, makas


def _leg(conn, price, prob, market="1x2"):
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-15",
                          home_team=f"H{price}{prob}{market}", away_team="X",
                          source="test", status="scheduled")
    cur = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev)
           VALUES ('2026-08-10T00:00:00Z', 'single', ?, ?, 0.05)""",
        (price, prob))
    cur2 = conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome, price, prob)
           VALUES (?, ?, ?, 'H', ?, ?)""",
        (cur.lastrowid, mid, market, price, prob))
    conn.commit()
    return cur2.lastrowid


def test_floor_price():
    assert makas.floor_price(0.55) == pytest.approx(1 / 0.55)
    assert makas.floor_price(0.0) == float("inf")


def test_add_quote_ve_rapor(conn):
    # fis 2.00, taban 1/0.55=1.818; platform 1.90 -> makas -%5, oynanabilir
    l1 = _leg(conn, 2.00, 0.55)
    # fis 1.80, taban 1.818; platform 1.75 -> makas ~-%2.8, TABAN ALTI
    l2 = _leg(conn, 1.80, 0.55, market="totals")
    makas.add_quote(conn, l1, 1.90)
    makas.add_quote(conn, l2, 1.75)
    df = makas.quotes_df(conn)
    assert len(df) == 2
    r1 = df[df["leg_id"] == l1].iloc[0]
    assert r1["makas"] == pytest.approx(-0.05)
    assert bool(r1["oynanabilir"]) is True
    r2 = df[df["leg_id"] == l2].iloc[0]
    assert bool(r2["oynanabilir"]) is False       # 1.75 < 1.818

    rep = makas.report(conn)
    assert rep["n"] == 2
    assert rep["ort_makas"] == pytest.approx((-0.05 + (1.75 / 1.80 - 1)) / 2)
    assert rep["taban_alti"] == pytest.approx(0.5)
    assert set(rep["by_market"]) == {"1x2", "totals"}

    # ayni ayaga yeniden giris ezer (kayit cogalmaz)
    makas.add_quote(conn, l1, 1.95)
    df2 = makas.quotes_df(conn)
    assert len(df2) == 2
    assert df2[df2["leg_id"] == l1].iloc[0]["platform"] == 1.95


def test_add_quote_gecersiz_oran(conn):
    l1 = _leg(conn, 2.00, 0.55)
    with pytest.raises(ValueError):
        makas.add_quote(conn, l1, 0.95)


def test_log_execution_gercek_ayrimi(conn):
    # 2026-08-10 Hakan karari: kagit donemde ara sira gercek bahis var —
    # gunluk bunu ayrimsiz degil ACIKCA tasir ('oynandi-gercek');
    # execution_report gercek sayisini ayri verir
    l1 = _leg(conn, 2.00, 0.55)
    cid = conn.execute("SELECT coupon_id FROM coupon_legs WHERE id = ?",
                       (l1,)).fetchone()[0]
    makas.log_execution(conn, cid, "oynandi-gercek", 1.95)
    makas.log_execution(conn, cid, "oynandi", 1.93)
    with pytest.raises(ValueError):   # sozlesme disi yazim reddedilir
        makas.log_execution(conn, cid, "oynadim", 1.90)
    rep = makas.execution_report(conn)
    assert rep["n"] == 2 and rep["gercek_n"] == 1
    assert rep["iptal_orani"] == 0.0


def test_bos_rapor_patlamaz(conn):
    rep = makas.report(conn)
    assert rep["n"] == 0 and rep["ort_makas"] is None
    makas.print_report(conn)


def test_bos_raporun_sozluk_sekli_tam(conn):
    """SOZLUK SEKLI BOS DEFTERDE DE TAM: 'tekli_huni' eskiden yalnizca dolu
    defterde aciliyordu ve bos raporda anahtar HIC YOKTU. v1 kazara .get()
    ile okudugu icin patlamiyordu; sozlugu dogrudan okuyan yeni tuketici
    (v2 API) sezonun ILK gunlerinde KeyError alirdi."""
    rep = makas.report(conn)
    for anahtar in ("tekli_huni", "tekli_n", "tekli_mbs_engel", "tekli_mbs_n",
                    "by_market", "by_source", "by_band", "mbs_dagilimi"):
        assert anahtar in rep, anahtar
    assert rep["tekli_huni"] is None and rep["tekli_n"] == 0


def test_band_kirilimi_ve_mbs(conn):
    """6. tur: makas banta gore raporlanir; tekli MBS engeli sayilir."""
    l1 = _leg(conn, 1.30, 0.80)              # band <=1.50
    l2 = _leg(conn, 1.80, 0.55)              # band 1.50-2.00
    l3 = _leg(conn, 2.40, 0.42, market="totals")  # band >2.00
    makas.add_quote(conn, l1, 1.22, source="nesine", mbs=2)  # tekli MBS engeli
    makas.add_quote(conn, l2, 1.75, source="nesine", mbs=1)
    makas.add_quote(conn, l3, 2.30, source="nesine", mbs=1)
    r = makas.report(conn)
    assert set(r["by_band"]) == {"≤1.50", "1.50-2.00", ">2.00"}
    assert r["by_band"]["≤1.50"]["n"] == 1
    assert r["by_band"]["≤1.50"]["ort_makas"] == pytest.approx(1.22 / 1.30 - 1)
    assert r["mbs_dagilimi"] == {1: 2, 2: 1}
    assert r["tekli_mbs_engel"] == pytest.approx(1 / 3)  # 3 teklinin 1'i
    makas.print_report(conn)  # kirilimli cizim patlamamali


def test_birlesik_huni_yeniden_kalibre_pay(conn):
    """7. tur: huni = taban + MBS + NESINE ORANIYLA yeniden hesaplanan payin
    min tutari karsilamasi. Uluslararasi payla degil — dusuk oranda ayni
    payi basmak asiri bahistir."""
    bankroll.set_bankroll(conn, 10000)
    # taban gecer, MBS=1, nesine 1.85/p=0.55: k8=%0.26 -> 26 TL < 50 -> HUNI DISI
    l1 = _leg(conn, 2.00, 0.55)
    makas.add_quote(conn, l1, 1.85, source="nesine", mbs=1)
    # taban gecer, MBS=1, nesine 2.60/p=0.42: k8=%0.55 -> 55 TL -> GECER
    l2 = _leg(conn, 2.70, 0.42)
    makas.add_quote(conn, l2, 2.60, source="nesine", mbs=1)
    # MBS=2: tekli oynanamaz -> huni disi
    l3 = _leg(conn, 2.70, 0.42)
    makas.add_quote(conn, l3, 2.60, source="nesine", mbs=2)
    r = makas.report(conn)
    assert r["tekli_huni"] == pytest.approx(1 / 3)
    # kasa kapaliyken pay kapisi atlanir: l1 de gecer -> 2/3
    bankroll.set_bankroll(conn, 0)
    assert makas.report(conn)["tekli_huni"] == pytest.approx(2 / 3)


def test_unquoted_near_legs_yangin_merdiveni(conn):
    """Yedek form kosulu: yalnizca bulten ufkuna girmis (<=2 gun) olcumsuz
    acik ayaklar listelenir — normal isleyiste bos."""
    from datetime import date, timedelta

    yarin = (date.today() + timedelta(days=1)).isoformat()
    uzak = (date.today() + timedelta(days=10)).isoformat()

    def _leg_tarihli(gun, home):
        mid = db.upsert_match(conn, league="E0", match_date=gun,
                              home_team=home, away_team="X", source="t",
                              status="scheduled")
        cur = conn.execute(
            """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev)
               VALUES ('2026-08-01T06:00:00Z', 'single', 2.0, 0.5, 0.05)""")
        cur2 = conn.execute(
            """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome,
                                        price, prob)
               VALUES (?, ?, '1x2', 'H', 2.0, 0.5)""", (cur.lastrowid, mid))
        conn.commit()
        return cur2.lastrowid, cur.lastrowid

    l_yakin, _ = _leg_tarihli(yarin, "Yakin")
    _leg_tarihli(uzak, "Uzak")                       # ufuk disi: gorunmez
    l_olculu, _ = _leg_tarihli(yarin, "Olculu")
    makas.add_quote(conn, l_olculu, 1.9)             # olculmus: gorunmez
    _, cid_kapali = _leg_tarihli(yarin, "Kapali")
    conn.execute("UPDATE coupons SET status='lost' WHERE id=?", (cid_kapali,))
    conn.commit()                                    # kapali kupon: gorunmez

    kalan = makas.unquoted_near_legs(conn)
    assert [r[0] for r in kalan] == [l_yakin]


def test_islem_gunlugu(conn):
    """8. tur: iptal/oynandi kayitlari + kayma (sabah olcumu referansli)."""
    l1 = _leg(conn, 2.00, 0.55)
    cid = conn.execute("SELECT coupon_id FROM coupon_legs WHERE id=?",
                       (l1,)).fetchone()[0]
    makas.add_quote(conn, l1, 1.90, source="nesine")   # sabah olcumu
    makas.log_execution(conn, cid, "iptal", 1.71)      # aksam ekranda 1.71
    r = makas.execution_report(conn)
    assert r["n"] == 1 and r["iptal_orani"] == 1.0
    assert r["ort_kayma"] == pytest.approx(1.71 / 1.90 - 1)  # sabaha karsi
    # sabah olcumu olmayan kuponda referans fis oranidir
    l2 = _leg(conn, 3.00, 0.40)
    cid2 = conn.execute("SELECT coupon_id FROM coupon_legs WHERE id=?",
                        (l2,)).fetchone()[0]
    makas.log_execution(conn, cid2, "oynandi", 2.85)
    r2 = makas.execution_report(conn)
    assert r2["n"] == 2 and r2["iptal_orani"] == 0.5
    assert r2["iptal_ort_kayma"] == pytest.approx(1.71 / 1.90 - 1)
    with pytest.raises(ValueError):
        makas.log_execution(conn, cid, "beklemede", 2.0)
    makas.print_report(conn)  # gunluk satiri cizim patlamamali


def test_ayni_sabah_referansi(conn):
    """Fis eski fiyattan kesilmis olabilir; makas OLCUM anindaki uluslararasi
    en iyi fiyata karsi hesaplanir (oran hareketi makasa karismaz)."""
    l1 = _leg(conn, 2.00, 0.55)
    mid = conn.execute("SELECT match_id FROM coupon_legs WHERE id=?",
                       (l1,)).fetchone()[0]
    # fis 2.00'den kesildi; bugunku cekimde en iyi fiyat 1.90'a inmis
    db.insert_odds(conn, mid, "bet365", "1x2", "H", 1.85, "2026-08-14T09:00:00Z")
    db.insert_odds(conn, mid, "onexbet", "1x2", "H", 1.90, "2026-08-14T09:00:00Z")
    db.insert_odds(conn, mid, "bet365", "1x2", "H", 2.00, "2026-08-10T09:00:00Z")
    conn.commit()
    makas.add_quote(conn, l1, 1.85)
    r = makas.quotes_df(conn).iloc[0]
    assert r["ref_price"] == 1.90            # son cekimdeki max
    assert r["makas"] == pytest.approx(1.85 / 1.90 - 1)  # fis 2.00'e degil
