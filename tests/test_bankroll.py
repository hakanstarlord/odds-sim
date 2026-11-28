"""TL kasa katmani: pay -> TL cevirimi, platform minimumu filtresi,
kupon kaydinda anlik goruntu ve raporun TL bloku."""

import pytest
from conftest import stamp_odds

from odds_sim import bankroll, db, settle
from odds_sim.coupon import save_coupon


def _sv(conn, kind, legs, *args, **kw):
    """Ayaklari taze cekim olarak damgalayip kaydeder (RISK-01/2. tur)."""
    stamp_odds(conn, legs)
    return save_coupon(conn, kind, legs, *args, **kw)


def test_stake_tl_platform_minimum_filtresi():
    # %1.25 tavan payi bile 3.000 TL kasada 37.5 TL eder — 50 TL'ye ulasamaz
    assert bankroll.stake_tl(0.0125, 3000) == 0.0
    # tam esik: 4.000 TL kasada tavan pay tam 50 TL
    assert bankroll.stake_tl(0.0125, 4000) == 50.0
    # yuvarlama asagi dogru 5 TL'ye (71.2 -> 70), asla yukari degil
    assert bankroll.stake_tl(0.00712, 10000) == 70.0
    # bos/sifir girisler guvenli
    assert bankroll.stake_tl(0.0, 10000) == 0.0
    assert bankroll.stake_tl(0.01, 0) == 0.0
    assert bankroll.stake_tl(None, 10000) == 0.0


def test_min_viable_bankroll_esigi():
    assert bankroll.min_viable_bankroll() == pytest.approx(4000.0)
    assert bankroll.min_viable_bankroll(100.0) == pytest.approx(8000.0)


def test_stake_tl_max_limiti():
    # 8.000 TL'de tavan pay 100 TL; platform max 60 -> asagi kirpilir
    assert bankroll.stake_tl(0.0125, 8000, max_stake=60) == 60.0
    # kirpma 5 TL yuvarlamasindan once: max 63 -> 60
    assert bankroll.stake_tl(0.0125, 8000, max_stake=63) == 60.0
    # celiskili max < min: oynanmaz
    assert bankroll.stake_tl(0.0125, 8000, max_stake=30) == 0.0
    # min config yukselirse esik de yukselir
    assert bankroll.stake_tl(0.0125, 6000, min_stake=100.0) == 0.0


def test_platform_limits_config(conn):
    assert bankroll.platform_limits(conn) == (50.0, None)  # varsayilan
    bankroll.set_platform_limits(conn, min_tl=100, max_tl=500)
    assert bankroll.platform_limits(conn) == (100.0, 500.0)
    bankroll.set_platform_limits(conn, max_tl=0)  # gubbing kalkti: limitsiz
    assert bankroll.platform_limits(conn) == (100.0, None)


def test_combo_share_ayni_disiplin():
    # p=0.5, oran 3.0: kelly=(0.5*2-0.5)/2=0.25 -> /8=%3.125 -> tavan %1.25
    assert bankroll.combo_share(0.5, 3.0) == pytest.approx(0.0125)
    # negatif EV kombine pay almaz
    assert bankroll.combo_share(0.3, 3.0) == 0.0
    assert bankroll.combo_share(0.5, 1.0) == 0.0


def test_get_set_bankroll(conn):
    assert bankroll.get_bankroll(conn) == 0.0  # varsayilan: katman kapali
    bankroll.set_bankroll(conn, 6000)
    assert bankroll.get_bankroll(conn) == 6000.0


def _match(conn, home="A", away="B"):
    return db.upsert_match(conn, league="E0", match_date="2099-08-01",
                           home_team=home, away_team=away, source="test",
                           status="scheduled")


def test_save_coupon_pay_ve_tl_anlik_goruntusu(conn):
    # Pay kayit sinirinda KANONIK hesaplanir (Codex RISK-04): ayagin
    # tasidigi kelly8 alani okunmaz. price=2.0'da pay = (2p-1)/8.
    mid = _match(conn)
    leg = {"match_id": mid, "market": "1x2", "outcome": "H", "price": 2.0,
           "p_est": 0.54, "bookmaker": "bet365"}       # pay = 0.08/8 = 0.01
    # kasa tanimsizken: pay kaydedilir, TL bos kalir (bilinmiyor)
    cid = _sv(conn, "single", [leg], 2.0, 0.54, 0.08)
    share, tl = conn.execute(
        "SELECT stake_share, stake_tl FROM coupons WHERE id=?", (cid,)).fetchone()
    assert share == pytest.approx(0.01)
    assert tl is None

    # kasa 6.000 TL: %1 pay -> 60 TL
    bankroll.set_bankroll(conn, 6000)
    mid2 = _match(conn, "C", "D")
    cid2 = _sv(conn, "single", [dict(leg, match_id=mid2)],
                       2.0, 0.54, 0.08)
    share2, tl2 = conn.execute(
        "SELECT stake_share, stake_tl FROM coupons WHERE id=?", (cid2,)).fetchone()
    assert (share2, tl2) == (pytest.approx(0.01), 60.0)

    # pay minimuma yetmiyorsa 0 yazilir (canlida acilmazdi) — yukari
    # yuvarlama yok. p=0.52 -> pay 0.005 -> 30 TL < 50 TL minimum
    mid3 = _match(conn, "E", "F")
    cid3 = _sv(conn, "single",
                       [dict(leg, match_id=mid3, p_est=0.52)],
                       2.0, 0.52, 0.04)
    tl3 = conn.execute("SELECT stake_tl FROM coupons WHERE id=?",
                       (cid3,)).fetchone()[0]
    assert tl3 == 0.0


def test_report_tl_bloku(conn):
    # paylar kanonik: price=2.0'da pay=(2p-1)/8; p degerleri 80/65/0/70 TL
    # hedefleyecek sekilde secildi (5 TL asagi kuantalama dahil)
    bankroll.set_bankroll(conn, 8000)
    legs = [(_match(conn, f"H{i}", f"A{i}"), p)
            for i, p in enumerate([0.54, 0.533, 0.52, 0.536])]

    def _leg(mid, p):
        return {"match_id": mid, "market": "1x2", "outcome": "H", "price": 2.0,
                "p_est": p, "bookmaker": "bet365"}

    won = _sv(conn, "single", [_leg(*legs[0])], 2.0, 0.54, 0.08)    # 80 TL
    lost = _sv(conn, "single", [_leg(*legs[1])], 2.0, 0.533, 0.066)  # 65 TL
    skipped = _sv(conn, "single", [_leg(*legs[2])], 2.0, 0.52, 0.04)  # min alti
    _sv(conn, "single", [_leg(*legs[3])], 2.0, 0.536, 0.072)  # 70 TL acik
    for cid, status in ((won, "won"), (lost, "lost"), (skipped, "lost")):
        conn.execute("UPDATE coupons SET status=? WHERE id=?", (status, cid))
    conn.commit()

    tl = settle.report(conn)["tl"]
    assert tl["bankroll"] == 8000.0
    assert (tl["won"], tl["lost"], tl["skipped"]) == (1, 1, 1)
    assert tl["staked"] == pytest.approx(145.0)         # 80 + 65
    assert tl["returned"] == pytest.approx(160.0)       # 80 x 2.0
    assert tl["profit"] == pytest.approx(15.0)
    assert tl["open_risk"] == pytest.approx(70.0)
    # slippage golgesi: 2.0 -> 1.98, donen 80x1.98=158.4
    assert tl["profit_slip"] == pytest.approx(158.4 - 145.0)


def test_report_tl_kasasiz_sessiz(conn):
    # kasa tanimsizken TL bloku bos ama mevcut birim rapor alanlari ayni kalir
    r = settle.report(conn)
    assert r["tl"]["bankroll"] == 0.0
    assert set(r) >= {"open", "won", "lost", "profit", "roi", "profit_slip"}
