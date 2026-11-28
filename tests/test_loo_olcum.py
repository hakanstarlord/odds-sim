"""LOO paralel olcum defteri (2026-08-21 Hakan karari, 8. dis belge M2).

Karar akisina SIFIR etki serti burada kilitlenir: value_picks'in donusu
loo_topla verilse de verilmese de AYNIDIR; toplanan satirlar min_ev
suzgecinden ONCEKI tum konsensus satirlaridir (LOO'nun acacagi adaylar da
gorunsun); LOO konsensusu en-iyi-fiyat burosunu cikarir ve kalan katkici
MIN_BOOKMAKERS altina dusunce fail-closed None yazar.
"""

from datetime import datetime, timedelta, timezone

import pandas as pd

from odds_sim import db, value
from odds_sim.value import _market_consensus, _market_consensus_loo


def _group(rows):
    return pd.DataFrame(rows, columns=["bookmaker", "outcome", "price"])


def test_loo_en_iyi_buroyu_cikarir_ve_p_yukselir():
    # 4 tam-kumeli buro; H'nin en iyi fiyati b4'te (en dusuk implied) —
    # LOO onu cikarinca kalan ortalama YUKSELIR (gevseme yonu, olculen).
    rows = []
    for b, carpan in (("b1", 1.00), ("b2", 1.01), ("b3", 1.02), ("b4", 1.10)):
        for o, p in (("H", 2.0), ("D", 3.5), ("A", 4.0)):
            rows.append((b, o, p * (carpan if o == "H" else 1.0)))
    g = _group(rows)
    tam = _market_consensus(g)
    loo = _market_consensus_loo(g)
    assert loo is not None
    p_loo, n_kalan = loo["H"]
    assert n_kalan == 3
    assert p_loo is not None and p_loo > tam["H"][0]
    # D'nin en iyisi de b4'te DEGIL (H haric fiyatlar esit; idxmax ilkini
    # secer) — cikarilan buro outcome bazinda degisebilir, sozlesme bu.


def test_loo_kalan_katkici_esigin_altinda_none():
    # 3 buro: en iyisi cikinca 2 kalir < MIN_BOOKMAKERS -> fail-closed None,
    # ama oran (n_kalan) OLCULUR — "%kac satir duserdi" sorusunun verisi.
    rows = [(b, o, p) for b in ("b1", "b2", "b3")
            for o, p in (("H", 2.0), ("D", 3.5), ("A", 4.0))]
    loo = _market_consensus_loo(_group(rows))
    assert loo is not None
    p_loo, n_kalan = loo["H"]
    assert p_loo is None and n_kalan == 2


def _kur(conn):
    now = datetime.now(timezone.utc)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    mid = db.upsert_match(conn, league="E0",
                          match_date=(now + timedelta(hours=6)).strftime(fmt),
                          home_team="Ev", away_team="Dep",
                          status="scheduled", source="test")
    fetched = (now - timedelta(hours=1)).strftime(fmt)
    for b in ("b1", "b2", "b3", "b4"):
        for o, p in (("H", 2.0), ("D", 3.5), ("A", 4.0)):
            # b4, H'de acikca en iyi fiyat: LOO cikarmasi no-op olmasin
            # (ozdes fiyatlarla p_loo == p_market cikar ve yon olculemez)
            if b == "b4" and o == "H":
                p = 2.2
            db.insert_odds(conn, mid, b, "1x2", o, p, fetched)
    from odds_sim.model import model_name
    for o, p in (("H", 0.55), ("D", 0.25), ("A", 0.20)):
        db.upsert_prediction(conn, mid, "1x2", o, p, model_name("E0"),
                             now.strftime(fmt))
    conn.commit()
    return mid


def test_value_picks_loo_toplar_ve_donus_degismez(conn):
    mid = _kur(conn)
    duz = value.value_picks(conn, "E0", min_ev=-1.0)
    loo: list = []
    ile = value.value_picks(conn, "E0", min_ev=-1.0, loo_topla=loo)
    # KARAR AKISINA SIFIR ETKI: donus birebir ayni. TEK istisna
    # odds_age_h — o kolon cagri ANININ duvar saatinden hesaplanir ve iki
    # cagri arasinda saat ilerler (staging Linux'ta milisaniye farki
    # assert_frame_equal'i kirdi; zaman-bombasi dersinin ms versiyonu).
    # Kolon ayrica YAKINLIK ile dogrulanir — loo_topla onu etkilemiyor.
    pd.testing.assert_frame_equal(duz.drop(columns=["odds_age_h"]),
                                  ile.drop(columns=["odds_age_h"]))
    assert (ile["odds_age_h"] - duz["odds_age_h"]).abs().max() < 0.01
    assert len(loo) == 3 and {r["match_id"] for r in loo} == {mid}
    kayit = {r["outcome"]: r for r in loo}
    assert kayit["H"]["p_market_loo"] is not None
    assert kayit["H"]["n_loo"] == 3
    assert kayit["H"]["ev_loo"] > kayit["H"]["ev"]  # gevseme yonu


def test_loo_satirlari_min_ev_suzgecinden_bagimsiz(conn):
    # min_ev=0.99 ile picks BOS doner ama LOO defteri yine dolar —
    # LOO'nun ACACAGI yeni adaylar esik-gecenlerle sinirlanamaz.
    _kur(conn)
    loo: list = []
    picks = value.value_picks(conn, "E0", min_ev=0.99, loo_topla=loo)
    assert picks.empty
    assert len(loo) == 3


def test_loo_yaz_append_ve_baslik(tmp_path):
    yol = tmp_path / "loo.csv"
    n1 = value.loo_yaz([{"a": 1, "b": 2}], yol=yol)
    n2 = value.loo_yaz([{"a": 3, "b": 4}], yol=yol)
    assert (n1, n2) == (1, 1)
    df = pd.read_csv(yol)
    assert len(df) == 2 and "recorded_at" in df.columns
    assert value.loo_yaz([], yol=yol) == 0  # bos liste sessiz
    assert len(pd.read_csv(yol)) == 2
