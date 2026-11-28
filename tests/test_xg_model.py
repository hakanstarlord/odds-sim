"""Model B (xG) ve A+B harmani: standardizasyon, fit, graceful degradation."""

import numpy as np
import pandas as pd
import pytest

from odds_sim import xg_model
from odds_sim.model import DixonColes


def _mac_satiri(day, home, away, hg, ag, xg_h=None, xg_a=None, src=None,
                season="2425", league="TT"):
    return {"league": league, "season": season, "match_date": day,
            "home_team": home, "away_team": away, "fthg": hg, "ftag": ag,
            "ftr": "H" if hg > ag else ("A" if ag > hg else "D"),
            "xg_h": xg_h, "xg_a": xg_a, "xg_source": src}


def _sentetik_lig(teams, n_tur, start="2024-08-01", season="2425",
                  xg_kaynak="understat", seed=7):
    """Cift devreli sentetik lig: guc orani Poisson golu, xG = lambda + gurultu."""
    rng = np.random.default_rng(seed)
    guc = {t: g for t, g in zip(teams, np.linspace(1.6, 0.6, len(teams)))}
    rows, day = [], pd.Timestamp(start)
    for _ in range(n_tur):
        for i, h in enumerate(teams):
            for a in teams[i + 1:]:
                lh = 1.3 * guc[h] / guc[a]
                la = 0.9 * guc[a] / guc[h]
                hg, ag = rng.poisson(lh), rng.poisson(la)
                xh = max(0.05, lh + rng.normal(0, 0.15))
                xa = max(0.05, la + rng.normal(0, 0.15))
                rows.append(_mac_satiri(day, h, a, hg, ag, xh, xa,
                                        xg_kaynak, season=season))
                day += pd.Timedelta(hours=8)
    df = pd.DataFrame(rows)
    df["match_date"] = pd.to_datetime(df["match_date"])
    return df


def test_source_scales_kaynak_basina():
    # s1: xG = gol/2 -> carpan 2; s2: xG = gol*2 -> carpan 0.5
    rows = []
    day = pd.Timestamp("2024-09-01")
    for k in range(6):
        rows.append(_mac_satiri(day, f"E{k}", f"D{k}", 2, 1, 1.0, 0.5, "s1"))
        rows.append(_mac_satiri(day, f"G{k}", f"H{k}", 1, 1, 2.0, 2.0, "s2"))
        rows.append(_mac_satiri(day, f"I{k}", f"J{k}", 3, 0, None, None, None))
    df = pd.DataFrame(rows)
    df["match_date"] = pd.to_datetime(df["match_date"])
    s = xg_model.source_scales(df)
    assert s["s1"] == pytest.approx(2.0)
    assert s["s2"] == pytest.approx(0.5)
    assert set(s) == {"s1", "s2"}  # xG'siz satirlar kaynak uretmez


def test_xg_training_frame_golu_olceger():
    # standardizasyon sonrasi kaynak ici toplam hedef == toplam gol;
    # xG'siz satirlar egitim cercevesine girmez
    rows = [_mac_satiri(pd.Timestamp("2024-09-01"), "A", "B", 2, 0, 0.8, 0.2, "u"),
            _mac_satiri(pd.Timestamp("2024-09-02"), "C", "D", 1, 1, 0.6, 0.4, "u"),
            _mac_satiri(pd.Timestamp("2024-09-03"), "E", "F", 5, 0, None, None, None)]
    df = pd.DataFrame(rows)
    df["match_date"] = pd.to_datetime(df["match_date"])
    ok, scales = xg_model.xg_training_frame(df)
    assert len(ok) == 2
    assert (ok["yh"] + ok["ya"]).sum() == pytest.approx(4.0)  # 2+0+1+1
    assert scales["u"] == pytest.approx(4.0 / 2.0)


def test_fit_model_b_esik_alti_none():
    df = _sentetik_lig([f"T{i}" for i in range(6)], n_tur=2)  # 30 mac < 200
    assert xg_model.fit_model_b(df, xi=0.001) is None


def test_model_b_fit_ve_guc_siralamasi():
    teams = [f"T{i:02d}" for i in range(12)]
    df = _sentetik_lig(teams, n_tur=4)  # 264 mac >= 200
    b = xg_model.fit_model_b(df, xi=0.001)
    assert b is not None
    assert b.scales  # kaynak carpani kaydedildi
    # en guclu takimin hucumu en zayifinkinden buyuk
    assert b.attack[b.teams["T00"]] > b.attack[b.teams["T11"]]
    grid = b.score_matrix("T00", "T11")
    assert grid.sum() == pytest.approx(1.0)
    guclu_ev = np.tril(grid, -1).sum()
    zayif_ev = np.tril(b.score_matrix("T11", "T00"), -1).sum()
    assert guclu_ev > zayif_ev


def test_ensemble_degradation_ve_harman():
    teams = [f"T{i:02d}" for i in range(12)]
    df = _sentetik_lig(teams, n_tur=4)
    a = DixonColes(xi=0.001).fit(df)
    b = xg_model.fit_model_b(df, xi=0.001)

    # B yok -> w=0, harman matrisi A ile ayni
    e0 = xg_model.Ensemble(a, None, 0.7)
    assert e0.effective_alpha("T00", "T01") == 0.0
    assert np.allclose(e0.score_matrix("T00", "T01"), a.score_matrix("T00", "T01"))

    # B taraflardan birini tanimiyor -> w=0 (graceful degradation)
    e1 = xg_model.Ensemble(a, b, 0.7)
    assert e1.effective_alpha("T00", "Bilinmeyen") == 0.0

    # aktif harman: matris dogrusal karisim, olasiliklar tutarli
    w = 0.4
    e2 = xg_model.Ensemble(a, b, w)
    beklenen = (1 - w) * a.score_matrix("T00", "T05") + w * b.score_matrix("T00", "T05")
    assert np.allclose(e2.score_matrix("T00", "T05"), beklenen)
    p = e2.predict("T00", "T05")
    assert p["w"] == pytest.approx(w)
    assert p["home"] + p["draw"] + p["away"] == pytest.approx(1.0)
    assert p["over25"] + p["under25"] == pytest.approx(1.0)
    assert not p["unknown"]

    # alpha=0 -> saf A ile ayni olasiliklar
    e3 = xg_model.Ensemble(a, b, 0.0)
    pa = a.predict("T00", "T05")
    p3 = e3.predict("T00", "T05")
    assert p3["home"] == pytest.approx(pa["home"])
    assert p3["w"] == 0.0


def test_run_backtest_harman_yolu():
    # 3 sezon (2 burn-in + 1 test); egitim penceresi >= 200 xG'li mac oldugundan
    # test sezonunda harman aktif olmali ve w kolonu dolmali
    from odds_sim import backtest

    teams = [f"T{i:02d}" for i in range(12)]
    parcalar = []
    for sezon, yil in (("2223", 2022), ("2324", 2023), ("2425", 2024)):
        parcalar.append(_sentetik_lig(teams, n_tur=2, start=f"{yil}-08-01",
                                      season=sezon, seed=yil))
    df = pd.concat(parcalar, ignore_index=True)
    res = backtest.run_backtest(df, retrain_days=10_000, xi=0.001,
                                blend_alpha=0.5)
    assert len(res) > 0
    assert "w" in res.columns
    assert (res["w"] == 0.5).all()  # tum takimlar xG evreninde -> hep aktif
    assert np.isfinite(res[["pH", "pD", "pA"]].to_numpy()).all()
    m = backtest.evaluate(res)
    assert 0 < m["log_loss"] < 2.0
