"""Nesine bulten eslestirmesi: secim haritalari, akil sagligi, otomatik olcum.

Secim haritalari (MS_N, TOTALS_N) 24.07.2026'da site goruntusuyle dogrulandi
— buradaki testler o dogrulamayi sabitler; format kayarsa gurultuyle kirilir.
"""

import pytest

from odds_sim import db, makas, nesine


def _ms(h, x, a, mbs=1):
    return {"MTID": 1, "SOV": 0.0, "MBS": mbs,
            "OCA": [{"N": 1, "O": h}, {"N": 2, "O": x}, {"N": 3, "O": a}]}


def _au(line, alt, ust, mbs=1):
    return {"MTID": 12, "SOV": line, "MBS": mbs,
            "OCA": [{"N": 1, "O": alt}, {"N": 2, "O": ust}]}


def _event(hn, an, d="15.08.2026", markets=None):
    return {"TYPE": 1, "GT": 1, "HN": hn, "AN": an, "D": d,
            "MA": markets if markets is not None else
            [_ms(2.0, 3.4, 3.6), _au(2.5, 1.85, 1.95)]}


def _bulletin(events):
    # akil sagligi 20 mac istiyor: dolgu maclari makul marjli
    dolgu = [_event(f"Ev{i}", f"Dep{i}") for i in range(25)]
    return {"sg": {"EA": events + dolgu}}


def _leg(conn, home, away, market, outcome, price=2.0, status="open"):
    mid = db.upsert_match(conn, league="E0", match_date="2026-08-15",
                          home_team=home, away_team=away, source="test",
                          status="scheduled")
    cur = conn.execute(
        """INSERT INTO coupons (created_at, kind, total_price, win_prob, ev, status)
           VALUES ('2026-08-15T06:00:00Z', 'single', ?, 0.5, 0.05, ?)""",
        (price, status))
    cur2 = conn.execute(
        """INSERT INTO coupon_legs (coupon_id, match_id, market, outcome, price, prob)
           VALUES (?, ?, ?, ?, ?, 0.5)""",
        (cur.lastrowid, mid, market, outcome, price))
    conn.commit()
    return cur2.lastrowid


def test_leg_quote_secim_haritalari_ve_mbs():
    e = _event("A", "B", markets=[_ms(1.33, 3.68, 5.59, mbs=2),
                                  _au(2.5, 1.62, 1.70, mbs=3)])
    # site dogrulamasi (Corinthians): MS 1/X/2 = N 1/2/3; A/U: N1=Alt, N2=Ust
    assert nesine._leg_quote(e, "1x2", "H") == (1.33, 2)
    assert nesine._leg_quote(e, "1x2", "D") == (3.68, 2)
    assert nesine._leg_quote(e, "1x2", "A") == (5.59, 2)
    assert nesine._leg_quote(e, "totals", "under2.5") == (1.62, 3)
    assert nesine._leg_quote(e, "totals", "over2.5") == (1.70, 3)
    assert nesine._leg_quote(e, "totals", "over3.5") is None  # cizgi yok
    assert nesine._leg_quote(e, "corners", "over9.5") is None  # kapsam disi
    # MBS alani olmayan eski format: 1 varsayilir
    e2 = _event("A", "B", markets=[{"MTID": 1, "SOV": 0.0,
                                    "OCA": [{"N": 1, "O": 2.0}]}])
    assert nesine._leg_quote(e2, "1x2", "H") == (2.0, 1)


def test_belirsiz_eslesme_yazilmaz(conn):
    # O-11: ayni pencerede ayni adlara uyan IKI bulten maci varsa ilk adayi
    # almak yanlis maca oran yazabilir — belirsizlikte ESLESMEME (xG
    # eslestirici ilkesi); ayak fiyatsiz kalir, elle form devreye girer
    _leg(conn, "Arsenal", "Chelsea", "1x2", "H")
    b = _bulletin([_event("Arsenal", "Chelsea"),
                   _event("Arsenal", "Chelsea", d="16.08.2026")])
    s = nesine.quote_open_legs(conn, b)
    assert s["belirsiz"] == 1 and s["quoted"] == 0
    assert makas.report(conn)["n"] == 0


def test_ms_margin_ve_sigorta(conn):
    assert nesine._ms_margin(_event("A", "B")) == pytest.approx(
        1 / 2.0 + 1 / 3.4 + 1 / 3.6)
    lo, hi = nesine.MARGIN_BAND
    assert lo < 1.09 < hi and lo < 1.30 < hi     # tipik marjlar bantta
    # marj banti disindaki mac (ornek: %297 — yanlis kolon) YAZILMAZ
    _leg(conn, "Arsenal", "Chelsea", "1x2", "H")
    bozuk_ms = _ms(1.01, 1.01, 1.01)             # marj ~2.97
    b = _bulletin([_event("Arsenal", "Chelsea", markets=[bozuk_ms])])
    s = nesine.quote_open_legs(conn, b)
    assert s["marj_disi"] == 1 and s["quoted"] == 0
    assert makas.report(conn)["n"] == 0


def test_quote_open_legs_esler_ve_yazar(conn):
    l1 = _leg(conn, "Arsenal", "Chelsea", "1x2", "H")
    l2 = _leg(conn, "Everton", "Fulham", "totals", "under2.5")
    l3 = _leg(conn, "Bilinmeyen FC", "Yok SK", "1x2", "H")   # bultende yok
    l4 = _leg(conn, "Arsenal", "Chelsea", "corners", "over9.5")  # kapsam disi
    b = _bulletin([
        _event("Arsenal", "Chelsea", markets=[_ms(1.90, 3.5, 4.0),
                                              _au(2.5, 2.05, 1.75)]),
        # UTC/TR gun kaymasi: mac 16.08'de listelense de +-1 gun esler
        _event("Everton", "Fulham", d="16.08.2026",
               markets=[_ms(2.4, 3.2, 3.1), _au(2.5, 1.80, 1.98)]),
    ])
    stats = nesine.quote_open_legs(conn, b)
    assert stats["sanity"] is True
    assert (stats["quoted"], stats["unmatched"], stats["out_of_scope"]) == (2, 1, 1)
    df = makas.quotes_df(conn)
    assert df[df["leg_id"] == l1].iloc[0]["platform"] == 1.90
    assert df[df["leg_id"] == l2].iloc[0]["platform"] == 1.80  # under -> Alt (N1)
    assert set(df["source"]) == {"nesine"}
    assert df[df["leg_id"] == l1].iloc[0]["mbs"] == 1  # MBS de kaydedilir
    assert l3 not in set(df["leg_id"]) and l4 not in set(df["leg_id"])
    # ikinci kosuda ayni ayaklar yeniden fiyatlanmaz (ilk sabah sabit kalir)
    stats2 = nesine.quote_open_legs(conn, b)
    assert stats2["quoted"] == 0


def test_sanity_bozuk_formatta_yazmaz(conn):
    _leg(conn, "Arsenal", "Chelsea", "1x2", "H")
    bozuk = {"sg": {"EA": [_event("Arsenal", "Chelsea",
                                  markets=[_ms(1.01, 1.01, 1.01)])] * 30}}
    stats = nesine.quote_open_legs(conn, bozuk)  # marj ~2.97: bant disi
    assert stats["sanity"] is False
    assert makas.report(conn)["n"] == 0


def test_sanity_az_mac(conn):
    assert nesine.quote_open_legs(conn, {"sg": {"EA": []}})["sanity"] is False


def test_nesine_ad_koprusu_provasi():
    # Sezon oncesi prova (2026-07-24): Nesine kisa/Turkce adlari kupon
    # ayagindaki odds-api adina eslesmeli — quote_open_legs'in cagri bicimi
    from odds_sim.teams import map_name

    ciftler = [
        ("Mechelen", "KV Mechelen"), ("Kortrijk", "KV Kortrijk"),
        ("R. Union Saint-Gilloise", "Union Saint-Gilloise"),
        ("Fenerbahçe", "Fenerbahce"), ("Beşiktaş", "Besiktas"),
        ("Başakşehir FK", "Istanbul Basaksehir"),  # 'fk' noise + alias
        ("Gaziantep FK", "Gaziantep"),
    ]
    for nesine_ad, oddsapi_ad in ciftler:
        assert map_name(nesine_ad, [oddsapi_ad]) == oddsapi_ad, nesine_ad
