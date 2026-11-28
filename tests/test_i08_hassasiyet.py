"""I-08 analitik hassasiyet: para akisinin sinir davranislari (2026-07-31).

KARAR KAYDI: para = float + KAYNAKTA kuantalama (stake asagi 5 TL katina,
min alti 0, meta yazimlari %.2f) — Decimal GEREKSIZ: tutarlar 5 TL katina
kuantalandigi icin float hatasi kuanta sinirini pratikte asamaz; kalici
biriken float defteri yok (rapor toplamlari her seferinde satirlardan
yeniden kurulur). Float birikim riski tasiyan tek sinif metrik toplamlari
(ROI/log-loss) ve onlar icin Decimal zaten yanlis aractir. Bu dosya karar
kaydinin SINIR testleridir: kuant siniri, void+slip bilesimi, taban.
"""

from datetime import datetime, timezone

import pytest

from odds_sim import bankroll, butce, db
from odds_sim.settle import SLIP_RATE


def test_stake_tl_kuant_siniri():
    # kayan nokta kil payi ALTI: 49.999999997 -> min alti -> 0 (oynanmaz)
    assert bankroll.stake_tl(0.0125, 3999.99999976) == 0.0
    # kil payi USTU: 50.0000001 -> tam 50 (asagi 5 TL katina)
    assert bankroll.stake_tl(0.0125, 4000.0000008) == 50.0
    # tam sinir: 50.0 -> 50
    assert bankroll.stake_tl(0.0125, 4000.0) == 50.0
    # ara deger asagi kirpilir, yukari yuvarlama YOK: 84.99... -> 80
    assert bankroll.stake_tl(0.0125, 6799.9999999) == 80.0


def test_stake_tl_celiskili_max_min_konfig():
    # max < min celiskisi: kirpilan tutar minimumun altina duserse 0 —
    # yukari yuvarlanip "oynanabilir" gorunmez (Kelly ustu yasak ilkesi)
    assert bankroll.stake_tl(0.0125, 8000.0, min_stake=50.0,
                             max_stake=40.0) == 0.0


def test_min_viable_bankroll_dokumante_deger():
    assert bankroll.min_viable_bankroll() == pytest.approx(4000.0)


def _kupon(conn, legs, stake_tl, status="won"):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    total = 1.0
    for price, _res in legs:
        total *= price
    cid = conn.execute(
        "INSERT INTO coupons (created_at, kind, total_price, win_prob, ev, "
        "status, stake_tl, stake_share) VALUES (?, 'combo', ?, 0.5, 0.05, ?, "
        "?, 0.01)", (now, total, status, stake_tl)).lastrowid
    for i, (price, res) in enumerate(legs):
        mid = db.upsert_match(conn, league="E0", match_date=f"2030-01-0{i+1}",
                              home_team=f"H{i}{cid}", away_team=f"A{i}{cid}",
                              status="scheduled", source="t")
        conn.execute(
            "INSERT INTO coupon_legs (coupon_id, match_id, market, outcome, "
            "price, prob, result) VALUES (?, ?, '1x2', 'H', ?, 0.5, ?)",
            (cid, mid, price, res))
    conn.commit()
    return cid


def test_void_slip_bilesimi_ay_defterinde(tmp_path):
    # kazanan kombinede VOID ayak carpima 1.00 girer (iade), slip yalniz
    # kalan ayaklara uygulanir; 1.01 tabani slip'in orani 1.00'in altina
    # cekmesini engeller — settle.report ile ayni kural (I-08 zincir kilidi)
    conn = db.connect(tmp_path / "t.db")
    db.init_db(conn)
    _kupon(conn, [(2.0, "won"), (3.0, "void")], stake_tl=100.0)
    r = butce.month_status(conn)
    # eff carpim: 2.0 (void haric) -> pnl = 100 * (2.0 - 1) = 100
    assert r["pnl"] == pytest.approx(100.0)
    # slip carpim: max(1.01, 2.0*(1-SLIP_RATE)) = 1.98 -> 98
    beklenen_slip = max(1.01, 2.0 * (1 - SLIP_RATE))
    assert r["pnl_slip"] == pytest.approx(100.0 * (beklenen_slip - 1))
    conn.close()


def test_slip_tabani_dusuk_oranda(tmp_path):
    # cok dusuk oranda slip fiyati 1.00'in altina cekemez: max(1.01, ...)
    conn = db.connect(tmp_path / "t.db")
    db.init_db(conn)
    _kupon(conn, [(1.01, "won")], stake_tl=100.0)
    r = butce.month_status(conn)
    assert r["pnl_slip"] == pytest.approx(100.0 * (1.01 - 1))  # taban
    conn.close()
