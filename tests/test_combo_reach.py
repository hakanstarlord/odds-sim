"""coupon.combo_reach — kombine bos donduyse NEDENINI olcer (2026-07-29).

Panelde ulasilamayan bir 'asgari toplam oran' girilince kombine bolumu
SESSIZCE kayboluyordu (app.py `if combos:`), kullanici arizadan mi ayardan
mi oldugunu anlayamiyordu. Bu fonksiyon farki olcup mesaji besler.
"""

import pandas as pd
import pytest

from odds_sim import coupon


_KOLONLAR = ["match_id", "league", "market", "outcome", "price", "p_est",
             "p_model", "p_market", "ev", "stake_kelly", "tradeable", "bookmaker"]


def _picks(fiyatlar, p_est=0.6):
    satirlar = [{
        "match_id": i, "league": "SP1", "market": "totals",
        "outcome": "over2.5", "price": f, "p_est": p_est, "p_model": p_est,
        "p_market": p_est - 0.05, "ev": 0.05, "stake_kelly": 1.0,
        "tradeable": True, "bookmaker": "bk",
    } for i, f in enumerate(fiyatlar)]
    # Bos listede de KOLONLAR dursun: value_picks bos cerceveyi kolonlariyla
    # dondurur ve app.py zaten picks.empty'yi once kontrol eder.
    return pd.DataFrame(satirlar, columns=_KOLONLAR)


def test_maks_en_buyuk_n_fiyatin_carpimi():
    """Toplam oran carpimsal ve fiyatlar pozitif -> en buyuk n fiyat optimaldir."""
    r = coupon.combo_reach(_picks([2.0, 1.5, 1.8, 1.2]), legs=2, target_odds=None)
    assert r["havuz"] == 4
    assert r["maks"] == pytest.approx(2.0 * 1.8)


def test_hedef_ulasilamiyorsa_gereken_ayak_bulunur():
    r = coupon.combo_reach(_picks([2.0, 1.9, 1.8, 1.7, 1.6]),
                           legs=2, target_odds=6.0)
    assert r["maks"] == pytest.approx(3.8)          # 2 macla en fazla 3.80
    assert r["gereken_ayak"] == 3                   # 2.0*1.9*1.8 = 6.84 >= 6
    assert r["gereken_maks"] == pytest.approx(6.84)
    assert 0 < r["gereken_prob"] < 1


def test_hedef_hicbir_ayakla_ulasilmiyorsa_none():
    r = coupon.combo_reach(_picks([1.3, 1.2, 1.2, 1.1, 1.1]),
                           legs=3, target_odds=30.0)
    assert r["gereken_ayak"] is None
    assert r["maks"] is not None


def test_havuz_yetersizse_maks_none():
    r = coupon.combo_reach(_picks([2.0, 1.5]), legs=4, target_odds=None)
    assert r["havuz"] == 2 and r["maks"] is None


def test_bos_havuz():
    r = coupon.combo_reach(_picks([]), legs=3, target_odds=10.0)
    assert r["havuz"] == 0 and r["maks"] is None and r["gereken_ayak"] is None


def test_kapi_disi_secim_havuza_girmez():
    """tradeable=False olan secim sayilmamali — build_combos da saymaz."""
    df = _picks([2.4, 2.3, 2.2])
    df.loc[0, "tradeable"] = False
    r = coupon.combo_reach(df, legs=2, target_odds=None)
    assert r["havuz"] == 2
    assert r["maks"] == pytest.approx(2.3 * 2.2)


def test_build_combos_ile_tutarli():
    """combo_reach 'ulasilamaz' diyorsa build_combos GERCEKTEN bos donmeli;
    'ulasilir' diyorsa bos DONMEMELI. Ikisi ayrisirsa mesaj yalan olur."""
    df = _picks([2.0, 1.9, 1.8, 1.7])
    for hedef in (3.0, 3.8, 3.9, 6.8, 6.9, 20.0):
        r = coupon.combo_reach(df, legs=2, target_odds=hedef)
        bos = not coupon.build_combos(df, legs=2, target_odds=hedef)
        assert bos == (r["maks"] < hedef), f"hedef={hedef} tutarsiz"


def test_ayni_mactan_tek_secim():
    """_pool mac basina tek secim alir; combo_reach de ayni havuzu kullanir."""
    df = _picks([2.0, 1.9])
    df.loc[1, "match_id"] = 0          # ikisi de ayni mac
    r = coupon.combo_reach(df, legs=2, target_odds=None)
    assert r["havuz"] == 1 and r["maks"] is None
