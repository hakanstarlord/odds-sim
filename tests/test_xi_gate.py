"""O-05 tune-xi kalite kapisi (backtest.xi_gate, 2026-07-31).

Kapisiz izgara `min(scores)` gurultuye uyum secebiliyordu: δ esigi, ayri
dogrulama dilimi (son %30 gun — secim gormez) ve gun-kumeli bootstrap
alt siniri olmadan yerlesik ξ degistirilemez; esitlikte yerlesik kalir
(HTFT C1/C2 parsimoni emsali). Optuna (yol haritasi 4) bu kapinin uzerine
kurulmak zorundadir.
"""

import pandas as pd
import pytest

from odds_sim import backtest


def _frame(n_gun, p_dogru_secim, p_dogru_dogrulama, mac_gunde=3):
    """ftr hep 'H'; p_dogru_* ilgili dilimde dogru sonuca verilen olasilik.
    p_dogru_dogrulama LISTE olabilir: gun sirasina gore dongulenir (gun-arasi
    varyans senaryolari icin). Son %30 gun dogrulama dilimidir."""
    kesim = int(n_gun * 0.7)
    rows = []
    for d in range(n_gun):
        if d < kesim:
            p = p_dogru_secim
        elif isinstance(p_dogru_dogrulama, (list, tuple)):
            p = p_dogru_dogrulama[(d - kesim) % len(p_dogru_dogrulama)]
        else:
            p = p_dogru_dogrulama
        for i in range(mac_gunde):
            rows.append({
                "match_date": pd.Timestamp("2024-01-01") + pd.Timedelta(days=d),
                "home_team": f"T{i}", "away_team": f"U{i}",
                "pH": p, "pD": (1 - p) / 2, "pA": (1 - p) / 2, "ftr": "H",
            })
    return pd.DataFrame(rows)


def test_gercek_iyilesme_gecer():
    # aday her iki dilimde de belirgin iyi -> ADAY GECER
    sonuc = backtest.xi_gate(
        {0.001: _frame(40, 0.40, 0.40), 0.002: _frame(40, 0.46, 0.46)},
        incumbent=0.001)
    assert sonuc["karar"] == "ADAY GECER"
    assert sonuc["secilen"] == 0.002
    assert sonuc["dogrulama"]["iyilesme"] > backtest.XI_GATE_DELTA
    assert sonuc["dogrulama"]["alt"] > 0


def test_secime_uyan_dogrulamada_elenir():
    # aday SECIM diliminde daha iyi ama dogrulama diliminde daha kotu
    # (gurultuye uyum imitasyonu) -> YERLESIK KALIR. Kapisiz `min()` bu
    # adayi secerdi — kapinin kapattigi acik tam buydu.
    sonuc = backtest.xi_gate(
        {0.001: _frame(40, 0.40, 0.40), 0.002: _frame(40, 0.46, 0.34)},
        incumbent=0.001)
    assert sonuc["aday"] == 0.002          # secim dilimi onu secti
    assert sonuc["karar"] == "YERLESIK KALIR"
    assert sonuc["secilen"] == 0.001
    assert sonuc["dogrulama"]["iyilesme"] < 0


def test_yerlesik_zaten_en_iyiyse_sinav_yok():
    sonuc = backtest.xi_gate(
        {0.001: _frame(40, 0.46, 0.46), 0.002: _frame(40, 0.40, 0.40)},
        incumbent=0.001)
    assert sonuc["karar"] == "YERLESIK ZATEN EN IYI"
    assert sonuc["secilen"] == 0.001
    assert "dogrulama" not in sonuc


def test_kucuk_iyilesme_delta_esigine_takilir():
    # dogrulamada tutarli ama MINICIK iyilesme: alt sinir > 0 cikabilir,
    # δ=0.0005 esigi yine de durdurur (pratik anlamsiz kazanc kapi acmaz)
    sonuc = backtest.xi_gate(
        {0.001: _frame(40, 0.40, 0.4000), 0.002: _frame(40, 0.46, 0.4001)},
        incumbent=0.001)
    assert sonuc["karar"] == "YERLESIK KALIR"
    assert 0 < sonuc["dogrulama"]["iyilesme"] < backtest.XI_GATE_DELTA


def test_yerlesik_izgarada_yoksa_hata():
    with pytest.raises(ValueError, match="yerlesik"):
        backtest.xi_gate({0.002: _frame(40, 0.45, 0.45)}, incumbent=0.001)


def test_az_gun_veri_yetersiz():
    sonuc = backtest.xi_gate(
        {0.001: _frame(5, 0.40, 0.40), 0.002: _frame(5, 0.46, 0.46)},
        incumbent=0.001)
    assert sonuc["karar"] == "VERI-YETERSIZ"
    assert sonuc["secilen"] == 0.001


def test_deterministik():
    girdiler = {0.001: _frame(40, 0.40, 0.40), 0.002: _frame(40, 0.46, 0.46)}
    a = backtest.xi_gate(girdiler, incumbent=0.001)
    b = backtest.xi_gate(girdiler, incumbent=0.001)
    assert a["dogrulama"] == b["dogrulama"]  # tohumlu bootstrap


def test_gurultulu_aday_alt_sinira_takilir():
    # Kapinin TEK yeni istatistik mekanizmasi varyans reddi: ortalama
    # iyilesme δ'nin ustunde AMA gun-arasi varyans buyuk -> alt sinir <= 0
    # -> YERLESIK KALIR. (Inceleme bulgusu: sabit-p fiksturlerinde bootstrap
    # dejenereydi, percentile yonu ters cevrilse testler yesil kaliyordu —
    # bu senaryo o sabotaji tek basina yakalar.)
    sonuc = backtest.xi_gate(
        {0.001: _frame(40, 0.40, 0.40),
         0.002: _frame(40, 0.46, [0.46, 0.46, 0.46, 0.28])},
        incumbent=0.001)
    assert sonuc["karar"] == "YERLESIK KALIR"
    assert sonuc["dogrulama"]["iyilesme"] >= backtest.XI_GATE_DELTA
    assert sonuc["dogrulama"]["alt"] <= 0
    assert sonuc["dogrulama"]["alt"] < sonuc["dogrulama"]["iyilesme"]


def test_dogrulama_dilimi_gun_tabani():
    # Taban kanit ureten dilime konur: 20 toplam gun -> 6 dogrulama gunu
    # < 10 -> guclu pozitif aday bile GECEMEZ (3-4 kumeli bootstrap
    # dejenereligi; olculen yanlis-pozitif 10 toplam gunde %19'du)
    sonuc = backtest.xi_gate(
        {0.001: _frame(20, 0.40, 0.40), 0.002: _frame(20, 0.46, 0.46)},
        incumbent=0.001)
    assert sonuc["karar"].startswith("YERLESIK KALIR (dogrulama dilimi")
    assert sonuc["secilen"] == 0.001
