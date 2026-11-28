"""Kart modeli M (odds_sim/kart_model.py) — uretim ureticisi kilitleri.

- cikti sozlesmesi cards.CardModel.predict_total ile AYNI (predict.py iki
  ureticiyi ayni dongude kullanir);
- 'unknown' = egitimde HIC gorulmemis takim (takim etkisinin kapali olmasi
  DEGIL — fallback semantigi);
- kalibrasyon olcegi: 1 = ham, <1 = carpimsal sapmayi buzer, sinir disi hata;
- sabitler on-kayitli sinav betigiyle (arastirma/kart_model_sinavi.py,
  cipa cb9a198) BIREBIR — iki tanim ayrisamaz;
- veri yukleyici puan hedefi + denge; denge_yaklasan son cekim + pinnacle.
"""

import numpy as np
import pandas as pd
import pytest

from odds_sim import db, kart_model


def _sentetik(seed: int = 5, sezon: int = 3, takim: int = 10) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    adlar = [f"T{i}" for i in range(takim)]
    yat = rng.normal(0, 0.25, takim)
    rows = []
    for s in range(sezon):
        yil = 2022 + s
        kod = f"{yil % 100:02d}{(yil + 1) % 100:02d}"
        maclar = [(h, a) for h in range(takim) for a in range(takim) if h != a]
        rng.shuffle(maclar)
        for j, (h, a) in enumerate(maclar):
            d = float(abs(rng.normal(0.25, 0.15)))
            lam_h = np.exp(np.log(2.0) + yat[h] - 0.6 * (d - 0.25))
            lam_a = np.exp(np.log(2.3) + yat[a] - 0.6 * (d - 0.25))
            rows.append({"season": kod,
                         "match_date": pd.Timestamp(f"{yil}-08-05") + pd.Timedelta(days=int(j * 270 / len(maclar))),
                         "home_team": adlar[h], "away_team": adlar[a],
                         "y_h": float(rng.poisson(lam_h)), "y_a": float(rng.poisson(lam_a)), "d": d})
    return pd.DataFrame(rows)


def test_sabitler_sinav_betigiyle_birebir():
    from arastirma import kart_model_sinavi as s

    assert kart_model.KART_M_LEAGUES == ("SP1", "F1", "P1")
    assert (kart_model.YARI_OMUR_SEVIYE, kart_model.YARI_OMUR_TAKIM) == (s.YARI_OMUR_SEVIYE, s.YARI_OMUR_TAKIM)
    assert kart_model.FAZ_MIN_AGIRLIK == s.FAZ_MIN_AGIRLIK
    assert kart_model.GUVENILIRLIK_TABANI == s.GUVENILIRLIK_TABANI
    assert kart_model.BETA_SINIR == s.BETA_SINIR and kart_model.TAM_SEZON_MAC == s.TAM_SEZON_MAC
    assert kart_model.LINES == s.LINES
    for lig, g in kart_model.KALIBRASYON_OLCEK.items():
        assert lig in kart_model.KART_M_LEAGUES
        assert kart_model.OLCEK_SINIR[0] <= g <= kart_model.OLCEK_SINIR[1]


def test_cikti_sozlesmesi_cardmodel_ile_ayni_ve_tutarli():
    df = _sentetik()
    m = kart_model.KartModelM().fit(df, as_of=pd.Timestamp("2025-06-01"))
    p = m.predict_total("T0", "T1", d=0.2, ay=9)
    for line in kart_model.LINES:
        assert abs(p[f"over{line}"] + p[f"under{line}"] - 1) < 1e-9
    assert p["over3.5"] >= p["over4.5"] >= p["over5.5"]
    assert p["lambda_total"] > 0 and p["unknown"] == []
    assert kart_model.BETA_SINIR[0] <= m.beta <= kart_model.BETA_SINIR[1]
    assert m.beta < 0  # sentetik veride denge etkisi negatif kuruldu
    assert set(m.gamma) == {"erken", "orta", "gec"}


def test_unknown_yalniz_gorulmemis_takim():
    df = _sentetik()
    m = kart_model.KartModelM().fit(df, as_of=pd.Timestamp("2025-06-01"))
    assert m.predict_total("T0", "Hayalet", ay=10)["unknown"] == ["Hayalet"]
    # takim etkisi KAPALI olsa da (r <= taban) gorulmus takim unknown DEGILDIR
    kapali = kart_model.KartModelM().fit(df, as_of=pd.Timestamp("2025-06-01"))
    kapali.rec, kapali.prov = {}, {}
    assert kapali.predict_total("T0", "T1", ay=10)["unknown"] == []


def test_kalibrasyon_olcegi():
    df = _sentetik()
    ham = kart_model.KartModelM(olcek=1.0).fit(df, as_of=pd.Timestamp("2025-06-01"))
    buz = kart_model.KartModelM(olcek=0.5).fit(df, as_of=pd.Timestamp("2025-06-01"))
    ph = ham.predict_total("T0", "T1", d=0.6, ay=9)
    pb = buz.predict_total("T0", "T1", d=0.6, ay=9)
    assert abs(ph["lambda_total"] - ph["mu_ham"]) < 1e-9
    # buzulmus mu, base ile ham arasinda
    lo, hi = sorted([pb["mu_base"], pb["mu_ham"]])
    assert lo - 1e-9 <= pb["lambda_total"] <= hi + 1e-9
    with pytest.raises(ValueError):
        kart_model.KartModelM(olcek=1.2)
    with pytest.raises(ValueError):
        kart_model.KartModelM(olcek=0.1)


def test_denge_yoksa_d_bar_kullanilir_ve_ay_yoksa_faz_sifir():
    df = _sentetik()
    m = kart_model.KartModelM().fit(df, as_of=pd.Timestamp("2025-06-01"))
    a = m.predict_total("T0", "T1", d=None, ay=9)
    b = m.predict_total("T0", "T1", d=m.d_bar, ay=9)
    assert abs(a["lambda_total"] - b["lambda_total"]) < 1e-9
    c = m.predict_total("T0", "T1", d=0.2)  # ay yok -> faz carpani 0
    assert abs(c["mu_base"] - m.mu_l) < 1e-9


def _mac(conn, mid_gun, hy, ay, hr, ar, league="SP1", season="2526", status="finished",
         source="football-data.co.uk"):
    return db.upsert_match(conn, league=league, season=season, match_date=mid_gun,
                           home_team="Ev", away_team="Dep", fthg=1, ftag=0, ftr="H",
                           status=status, source=source, hy=hy, ay=ay, hr=hr, ar=ar)


def test_load_kart_verisi_puan_ve_denge(conn):
    mid = _mac(conn, "2025-09-01", hy=2, ay=3, hr=1, ar=0)
    for outcome, price in (("H", 2.0), ("D", 3.5), ("A", 4.0)):
        db.insert_odds(conn, mid, "avg", "1x2", outcome, price, "closing")
    for outcome, price in (("H", 1.9), ("D", 3.6), ("A", 4.4)):
        db.insert_odds(conn, mid, "pinnacle", "1x2", outcome, price, "closing")
    mid2 = db.upsert_match(conn, league="SP1", season=None, match_date="2026-08-20",
                           home_team="Ev", away_team="Dep", fthg=0, ftag=0, ftr="D",
                           status="finished", source="football-data.co.uk",
                           hy=0, ay=0, hr=0, ar=0)
    conn.commit()
    df = kart_model.load_kart_verisi(conn, "SP1")
    assert len(df) == 2
    r = df[df["id"] == mid].iloc[0]
    assert (r["y_h"], r["y_a"]) == (4, 3)          # sari 1 / kirmizi 2
    inv = np.array([1 / 1.9, 1 / 3.6, 1 / 4.4])
    p = inv / inv.sum()
    assert abs(r["d"] - abs(p[0] - p[2])) < 1e-9   # pinnacle oncelikli
    r2 = df[df["id"] == mid2].iloc[0]
    assert r2["season"] == "2627" and np.isnan(r2["d"])  # sezon turetildi, denge yok


def test_denge_yaklasan_son_cekim_ve_pinnacle(conn):
    mid = db.upsert_match(conn, league="SP1", match_date="2026-09-10T18:00:00Z",
                          home_team="Ev", away_team="Dep", status="scheduled", source="t")
    assert kart_model.denge_yaklasan(conn, mid) is None
    for fa, buro, fiyat in (("2026-09-08T10:00:00Z", "unibet", (1.5, 4.0, 6.0)),
                            ("2026-09-09T10:00:00Z", "unibet", (2.0, 3.4, 3.6)),
                            ("2026-09-09T10:00:00Z", "pinnacle", (2.1, 3.4, 3.4))):
        for outcome, price in zip(("H", "D", "A"), fiyat):
            db.insert_odds(conn, mid, buro, "1x2", outcome, price, fa)
    db.insert_odds(conn, mid, "eksik", "1x2", "H", 1.8, "2026-09-09T10:00:00Z")  # tam kume degil
    conn.commit()
    d = kart_model.denge_yaklasan(conn, mid)
    inv = np.array([1 / 2.1, 1 / 3.4, 1 / 3.4])
    p = inv / inv.sum()
    assert abs(d - abs(p[0] - p[2])) < 1e-9        # son cekim + pinnacle


def test_uretici_adi():
    assert kart_model.uretici_adi("SP1") == "M1" and kart_model.uretici_adi("E0") == "CardModel"
