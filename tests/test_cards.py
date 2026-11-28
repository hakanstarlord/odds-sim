"""Kart modeli (2026-08-28): CornerModel mekanigi + kart veri sozlesmesi.

Kilitler: cizgi tutarliligi (3.5/4.5/5.5), bilinmeyen takim lig ortalamasi,
load_card_data'nin DORT kolonu birden istemesi (FD _stat hucre bazinda
calisir — eksik bilesenli toplam sessizce dusuk sayardi), 0'in GECERLI
olcum olmasi (truthiness tuzagi) ve cift-evren tek sayim politikasi.
"""

import numpy as np
import pandas as pd
import pytest

from odds_sim import db
from odds_sim.cards import LINES, CardModel, load_card_data


@pytest.fixture(scope="module")
def fitted():
    """Bilinen kart guclerinde sentetik veri uret, modeli egit."""
    rng = np.random.default_rng(11)
    teams = [f"T{i}" for i in range(8)]
    attack = rng.normal(0, 0.25, 8)
    rows = []
    dates = pd.date_range("2024-08-01", periods=8, freq="90D")
    for rnd in range(8):
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if i == j:
                    continue
                lh = np.exp(0.8 + 0.05 + attack[i])   # ort ~2.3 ev karti
                la = np.exp(0.8 + attack[j])
                rows.append({"home_team": h, "away_team": a,
                             "h_kart": rng.poisson(lh),
                             "a_kart": rng.poisson(la),
                             "match_date": dates[rnd]})
    return CardModel(xi=0.0).fit(pd.DataFrame(rows)), attack


def test_olasiliklar_tutarli(fitted):
    model, _ = fitted
    p = model.predict_total("T0", "T1")
    for line in LINES:
        assert abs(p[f"over{line}"] + p[f"under{line}"] - 1) < 1e-9
    assert p["over3.5"] >= p["over4.5"] >= p["over5.5"]
    assert p["lambda_total"] > 0
    # kart cizgileri uretilir, KORNER cizgileri uretilmez — sinif cizgisi
    # override'i calismasaydi predict_total 8.5/9.5/10.5 basardi
    assert "over8.5" not in p


def test_attack_siralamasi_geri_kazanilir(fitted):
    model, attack = fitted
    best, worst = int(np.argmax(attack)), int(np.argmin(attack))
    assert (model.attack[model.teams[f"T{best}"]]
            > model.attack[model.teams[f"T{worst}"]])


def test_bilinmeyen_takim_lig_ortalamasi(fitted):
    model, _ = fitted
    p = model.predict_total("T0", "Hayalet")
    assert p["unknown"] == ["Hayalet"]


def _mac(conn, league="T1", status="finished", source="football-data.co.uk",
         **kart):
    return db.upsert_match(conn, league=league, match_date="2026-08-20",
                           home_team=f"Ev{kart.get('hy', 0)}{status}",
                           away_team="Dep", fthg=1, ftag=0, ftr="H",
                           status=status, source=source, **kart)


def test_load_card_data_dort_kolon_birden_ister(conn):
    _mac(conn, hy=2, ay=3, hr=0, ar=1)          # tam satir
    _mac(conn, hy=4, ay=2, hr=None, ar=0)       # hr eksik -> DISLANIR
    conn.commit()
    df = load_card_data(conn, "T1")
    assert len(df) == 1
    assert df.iloc[0]["h_kart"] == 2 and df.iloc[0]["a_kart"] == 4


def test_load_card_data_puan_hedefi_sari1_kirmizi2(conn):
    # 2026-09-06: piyasa (Nesine MTID 301, Odds API cards/bookings) PUAN
    # sayar — sari 1 / kirmizi 2. Varsayilan ADET degismedi (uretim);
    # 'puan' yalniz arastirma icin, bilinmeyen hedef fail-closed.
    _mac(conn, hy=2, ay=3, hr=1, ar=1)
    conn.commit()
    adet = load_card_data(conn, "T1")
    puan = load_card_data(conn, "T1", hedef="puan")
    assert (adet.iloc[0]["h_kart"], adet.iloc[0]["a_kart"]) == (3, 4)
    assert (puan.iloc[0]["h_kart"], puan.iloc[0]["a_kart"]) == (4, 5)
    with pytest.raises(ValueError):
        load_card_data(conn, "T1", hedef="booking")


def test_load_card_data_sifir_gecerli_olcum(conn):
    # kartsiz mac (0/0/0/0) GECERLIDIR — IS NOT NULL suzgeci truthiness'e
    # kayarsa bu test kirilir (deponun belgeli sifir tuzagi)
    _mac(conn, hy=0, ay=0, hr=0, ar=0)
    conn.commit()
    df = load_card_data(conn, "T1")
    assert len(df) == 1
    assert df.iloc[0]["h_kart"] == 0 and df.iloc[0]["a_kart"] == 0


def test_load_card_data_cift_evren_tek_sayim(conn):
    # FD kapsamli ligde 'settled' (odds-api kopyasi) egitime GIRMEZ (Y-02)
    _mac(conn, league="E0", status="finished", hy=1, ay=1, hr=0, ar=0)
    _mac(conn, league="E0", status="settled", source="the-odds-api",
         hy=1, ay=1, hr=0, ar=0)
    conn.commit()
    df = load_card_data(conn, "E0")
    assert len(df) == 1
