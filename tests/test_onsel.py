"""Onsel (MAP buzulmesi) mekanizmasi — SINAV yolu testleri.

Protokol: raporlar/onsel_protokol_2026-08-08.md. Canli akis prior=None ile
calisir; bu testler (1) varsayilanin BIREBIR eski davranis oldugunu,
(2) ince takimin capaya cekildigini, (3) ince takim yokken 2. gecisin hic
kosulmadigini, (4) capa referans kumesinin (ust lig) uygulanip
(5) bilinmeyen takimin capadan derecelendigini kilitler.
"""

import numpy as np
import pandas as pd
import pytest

from odds_sim.model import DixonColes


def _sentetik(ince_takim: bool = True) -> pd.DataFrame:
    """8 yerlesik takim x cift devre + istege bagli 1 mach'lik ince takim.

    Ince takimin tek maci 5-0'lik ezici galibiyet: serbest MLE'nin onu
    ust-sira takimi gibi derecelendirdigi (protokoldeki mali risk sinifi)
    bilinen patoloji.
    """
    rng = np.random.default_rng(20260808)
    teams = [f"Takim{i}" for i in range(8)]
    attack = np.linspace(0.4, -0.4, 8)
    rows = []
    dates = pd.date_range("2024-08-01", periods=8, freq="30D")
    for rnd in range(8):
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if i == j:
                    continue
                lh = np.exp(0.1 + 0.3 + attack[i] - attack[j] * 0.5)
                la = np.exp(0.1 + attack[j] - attack[i] * 0.5)
                rows.append({"home_team": h, "away_team": a,
                             "fthg": int(rng.poisson(lh)),
                             "ftag": int(rng.poisson(la)),
                             "match_date": dates[rnd]})
    if ince_takim:
        rows.append({"home_team": "YeniGelen", "away_team": "Takim7",
                     "fthg": 5, "ftag": 0, "match_date": dates[-1]})
    df = pd.DataFrame(rows)
    df["match_date"] = pd.to_datetime(df["match_date"])
    return df


PRIOR = {"kappa": 8.0, "n_prior": 10, "anchor_teams": None}


def test_prior_none_birebir_eski_davranis():
    df = _sentetik()
    a = DixonColes(xi=0.0).fit(df)
    b = DixonColes(xi=0.0).fit(df, prior=None)
    assert np.array_equal(a.attack, b.attack)
    assert np.array_equal(a.defense, b.defense)
    assert (a.mu, a.home_adv, a.rho) == (b.mu, b.home_adv, b.rho)
    assert a.prior_info is None


def test_ince_takim_capaya_cekilir():
    df = _sentetik()
    serbest = DixonColes(xi=0.0).fit(df)
    onselli = DixonColes(xi=0.0).fit(df, prior=PRIOR)
    i = serbest.teams["YeniGelen"]
    att0 = onselli.prior_info["att0"]
    # serbest MLE 5-0'i tam takip eder (sisirilmis hucum), onsel capaya ceker
    assert serbest.attack[i] > 0.5
    assert abs(onselli.attack[i] - att0) < abs(serbest.attack[i] - att0)
    # Yerlesik takimlarin GORELI konumu korunur. Mutlak degerler ince takimin
    # buyuk hareketinin merkezleme ofsetiyle TOPLUCA kayar (olculdu: att
    # +0.113 / def -0.419, tum yerlesiklerde ayni) — anlamli olan ikili
    # yayilim (olculen 0.008/0.016) ve tahmin degismezligidir.
    est = [serbest.teams[f"Takim{k}"] for k in range(8)]
    d_att = np.array([onselli.attack[j] - serbest.attack[j] for j in est])
    d_def = np.array([onselli.defense[j] - serbest.defense[j] for j in est])
    assert d_att.max() - d_att.min() < 0.05
    assert d_def.max() - d_def.min() < 0.05
    p1 = serbest.predict("Takim0", "Takim1")
    p2 = onselli.predict("Takim0", "Takim1")
    for k in ("home", "draw", "away"):
        assert abs(p1[k] - p2[k]) < 0.01


def test_ince_yoksa_ikinci_gecis_kosulmaz():
    df = _sentetik(ince_takim=False)
    serbest = DixonColes(xi=0.0).fit(df)
    onselli = DixonColes(xi=0.0).fit(df, prior=PRIOR)
    # ceza kumesi bos -> 1. gecis cozumu AYNEN (dizi esitligi, tolerans yok)
    assert np.array_equal(serbest.attack, onselli.attack)
    assert np.array_equal(serbest.defense, onselli.defense)
    assert onselli.prior_info["ince"] == 0


def test_capa_referans_kumesi_ust_lig():
    # feeder benzeri zayif blok capayi asagi cekmesin: anchor_teams yalniz
    # ust ligi gosterirse capa ust-lig q15'inden gelir (M2 duzeltmesi)
    df = _sentetik()
    hepsi = DixonColes(xi=0.0).fit(df, prior=PRIOR)
    ust = {f"Takim{k}" for k in range(4)}   # guclu yari
    dar = DixonColes(xi=0.0).fit(
        df, prior={**PRIOR, "anchor_teams": ust})
    assert dar.prior_info["att0"] > hepsi.prior_info["att0"]


def test_bilinmeyen_takim_capadan_derecelenir():
    df = _sentetik()
    onselli = DixonColes(xi=0.0).fit(df, prior=PRIOR)
    att, deff, bilinmiyor = onselli._rating("HicYok")
    assert bilinmiyor
    assert att == pytest.approx(onselli.prior_info["att0"])
    assert deff == pytest.approx(onselli.prior_info["def0"])
    # onselsizde eski (havuz q15/q85) yol
    serbest = DixonColes(xi=0.0).fit(df)
    att2, deff2, b2 = serbest._rating("HicYok")
    assert b2
    assert att2 == pytest.approx(float(np.quantile(serbest.attack, 0.15)))
    assert deff2 == pytest.approx(float(np.quantile(serbest.defense, 0.85)))
