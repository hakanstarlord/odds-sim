"""Canli tahmin yolu: A+B ensemble baglantisi (cift sinav + onay 2026-07-25).

predict_league artik harman etiketiyle yazar; xG'li ligde w=0.5, xG'siz ligde
kendiliginden w=0 (salt A) — akis hicbir kosulda kirilmaz.
"""

import numpy as np
import pandas as pd

from odds_sim import db, predict
from odds_sim.model import model_name


def _lig_kur(conn, league, xg_var=True, seed=5):
    rng = np.random.default_rng(seed)
    teams = [f"{league}T{i:02d}" for i in range(12)]
    guc = dict(zip(teams, np.linspace(1.5, 0.7, len(teams))))
    for season, yil in (("2223", 2022), ("2324", 2023), ("2425", 2024)):
        day = pd.Timestamp(f"{yil}-08-01")
        ciftler = [(h, a) for i, h in enumerate(teams) for a in teams[i + 1:]]
        for h, a in ciftler + [(a, h) for h, a in ciftler]:
            lh, la = 1.3 * guc[h] / guc[a], 0.9 * guc[a] / guc[h]
            hg, ag = int(rng.poisson(lh)), int(rng.poisson(la))
            mid = db.upsert_match(
                conn, league=league, season=season,
                match_date=day.strftime("%Y-%m-%d"), home_team=h,
                away_team=a, fthg=hg, ftag=ag,
                ftr="H" if hg > ag else ("A" if ag > hg else "D"),
                status="finished", source="test")
            if xg_var:
                conn.execute(
                    "UPDATE matches SET xg_h=?, xg_a=?, xg_source='understat' "
                    "WHERE id=?",
                    (max(0.05, lh + rng.normal(0, 0.1)),
                     max(0.05, la + rng.normal(0, 0.1)), mid))
            day += pd.Timedelta(hours=10)
    # gelecekteki planli mac (tahmin adayi). Tarih DINAMIK: sabit
    # "2026-09-01" o gun gecince datetime('now') filtresine takilip tum
    # dosyayi kirardi (Codex TEST-01 — duvar saatine bagli saatli bomba)
    _gelecek = (pd.Timestamp.now(tz="UTC")
                + pd.Timedelta(days=30)).strftime("%Y-%m-%dT18:00:00Z")
    db.upsert_match(conn, league=league, match_date=_gelecek,
                    home_team=teams[0], away_team=teams[1],
                    status="scheduled", source="test")
    conn.commit()
    return teams


def test_predict_league_harman_etiketi_ve_w(conn):
    _lig_kur(conn, "TT", xg_var=True)
    sonuc = predict.predict_league(conn, "TT")
    assert len(sonuc) == 1
    r = sonuc[0]
    assert r["w"] == 0.5  # iki takim da B evreninde -> harman aktif
    assert abs(r["pH"] + r["pD"] + r["pA"] - 1.0) < 1e-6
    # etiket tek kaynaktan (model_name) ve harmani tasiyor
    satirlar = conn.execute(
        "SELECT DISTINCT model FROM predictions WHERE market='1x2'").fetchall()
    assert satirlar == [(model_name("TT"),)]
    assert satirlar[0][0].endswith("+xgb-a0.5")
    # veri soyu (inceleme P1): kayit yalniz kendinden yeniden kurulabilmeli —
    # prob == (1-w)*p_a + w*p_b butun harmanli satirlarda tutmali
    import pytest as _pt
    for prob, w, pa_v, pb_v in conn.execute(
            "SELECT prob, w_eff, p_a, p_b FROM predictions WHERE market='1x2'"):
        assert w == 0.5 and pa_v is not None and pb_v is not None
        assert prob == _pt.approx((1 - w) * pa_v + w * pb_v, abs=1e-9)


def test_predict_league_xgsiz_ligde_salt_a(conn):
    # xG'si olmayan lig: B egitilemez, w=0 — tahmin yine ayni etiketle yazilir
    _lig_kur(conn, "UU", xg_var=False)
    sonuc = predict.predict_league(conn, "UU")
    assert len(sonuc) == 1
    assert sonuc[0]["w"] == 0.0
    n = conn.execute(
        "SELECT COUNT(*) FROM predictions p JOIN matches m ON m.id=p.match_id "
        "WHERE m.league='UU' AND p.market='1x2' AND p.model=?",
        (model_name("UU"),)).fetchone()[0]
    assert n == 3  # H/D/A yazildi
