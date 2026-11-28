"""RISK-03: pencere tavanlari acik kuponlarla birlesir (Codex P1).

Uc katman birlikte sinanir: open_window_usage tohumu (DB'deki acik risk),
_allocate'in tohumla baslamasi (panel notu = rutin karari) ve kayit
sinirinda source='auto' icin sert WindowBudgetError. Elle kupon belgeli
urun durusuyla serbest kalir — testi de bunu kilitler.
"""

import pandas as pd
import pytest
from conftest import stamp_odds

from odds_sim import db
from odds_sim.coupon import (MAX_PER_WINDOW, WindowBudgetError,
                             allocate_singles, auto_save_daily,
                             open_window_usage, save_coupon, window_note)

# 18:00-19:59 dilimi -> pencere anahtari '2099-05-01-9'
PENCERE_ICI = ("2099-05-01T18:10Z", "2099-05-01T18:30Z", "2099-05-01T19:00Z",
               "2099-05-01T19:30Z", "2099-05-01T19:45Z")


def _mac(conn, ad, tarih):
    return db.upsert_match(conn, league="E0", match_date=tarih,
                           home_team=ad, away_team="X", status="scheduled",
                           source="t")


def _leg(mid, market="1x2"):
    return {"match_id": mid, "market": market, "outcome": "H",
            "price": 2.0, "p_est": 0.55}


def _auto_tekli(conn, ad, tarih, market="1x2"):
    leg = _leg(_mac(conn, ad, tarih), market=market)
    stamp_odds(conn, [leg])
    return save_coupon(conn, "single", [leg], leg["price"], leg["p_est"],
                       0.1, source="auto")


def test_open_window_usage_toplama(conn):
    _auto_tekli(conn, "OWa", PENCERE_ICI[0])
    _auto_tekli(conn, "OWb", PENCERE_ICI[1], market="totals")
    usage = open_window_usage(conn)
    assert list(usage) == ["2099-05-01-9"]
    s = usage["2099-05-01-9"]
    assert s["count"] == 2
    assert s["used"] == pytest.approx(0.025)  # 2 x Kelly/8 tavani (0.0125)
    assert s["groups"] == {("E0", "1x2"): 1, ("E0", "totals"): 1}


def test_kayit_siniri_auto_grup_ve_adet_tavani(conn):
    # ayni (lig, market) grubundan pencerede 2 acik varken 3.'su AUTO ile
    # giremez; ELLE kupon belgeli urun durusuyla serbest
    _auto_tekli(conn, "GRa", PENCERE_ICI[0])
    _auto_tekli(conn, "GRb", PENCERE_ICI[1])
    leg3 = _leg(_mac(conn, "GRc", PENCERE_ICI[2]))
    stamp_odds(conn, [leg3])
    with pytest.raises(WindowBudgetError, match="korele"):
        save_coupon(conn, "single", [leg3], 2.0, 0.55, 0.1, source="auto")
    # elle ayni kupon kaydedilebilir (panel yalniz soyler, engellemez)
    cid = save_coupon(conn, "single", [leg3], 2.0, 0.55, 0.1, source="manual")
    assert cid > 0

    # adet tavani: pencerede MAX_PER_WINDOW acik varken (gruplar farkli da
    # olsa) yeni AUTO giremez — elle yol yine acik
    assert MAX_PER_WINDOW == 3  # elle 3.'yu yukarida actik: pencere dolu
    leg4 = _leg(_mac(conn, "GRd", PENCERE_ICI[3]), market="btts")
    stamp_odds(conn, [leg4])
    with pytest.raises(WindowBudgetError, match="dolu"):
        save_coupon(conn, "single", [leg4], 2.0, 0.55, 0.1, source="auto")
    save_coupon(conn, "single", [leg4], 2.0, 0.55, 0.1, source="manual")


def test_allocator_tohumla_baslar_panel_notu_ayni(conn):
    # pencerede MAX_PER_WINDOW acik kupon -> havuzdaki aday tohumla
    # dagitima giremez ("count"); tohumsuz eski davranis girerdi
    for i, market in enumerate(("1x2", "totals", "btts")):
        _auto_tekli(conn, f"ALc{i}", PENCERE_ICI[i], market=market)
    aday = {"match_id": 999, "league": "E0", "market": "corners",
            "outcome": "over9.5", "date": "2099-05-01T19:45",
            "kelly8": 0.005, "price": 1.9, "p_est": 0.55, "ev": 0.05}
    seed = open_window_usage(conn)
    assert allocate_singles([aday]) == [aday]          # tohumsuz: girer
    assert allocate_singles([aday], seed=seed) == []   # tohumlu: giremez
    notlar = window_note([aday], seed=seed)
    assert notlar[(999, "corners", "over9.5")] == "count"


def test_auto_save_daily_dolu_pencerede_atlar_devam_eder(conn):
    for i, market in enumerate(("1x2", "totals", "btts")):
        _auto_tekli(conn, f"ADc{i}", PENCERE_ICI[i], market=market)
    mid = _mac(conn, "ADyeni", PENCERE_ICI[4])
    picks = pd.DataFrame([{
        "match_id": mid, "league": "E0", "date": "2099-05-01T19:45",
        "match": "ADyeni - X", "market": "corners", "outcome": "over9.5",
        "p_model": 0.55, "p_market": 0.50, "p_est": 0.55, "price": 2.0,
        "bookmaker": "b1", "odds_age_h": 1.0, "ev": 0.10, "kelly8": 0.0125,
        "tradeable": True,
    }])
    # pencere dolu: tekli tohumla elenir, rutin HATASIZ bos doner.
    # horizon_days=0 SART: 2099 tarihli fikstur varsayilan ufkun disindadir
    # ve test PENCERE BUTCESI yerine ufku olcmus olurdu (sessiz yesil).
    assert auto_save_daily(conn, picks, horizon_days=0) == []
    assert conn.execute(
        "SELECT COUNT(*) FROM coupons").fetchone()[0] == 3  # yeni kayit yok


def test_grup_sayaci_kombine_ayaklarindan(conn):
    # kombine tek bahistir ama grup sayaci AYAK basinadir: acik kombinede
    # ayni (lig, market) iki ayak varsa grup tavani (2) dolmustur
    m1 = _mac(conn, "KGa", PENCERE_ICI[0])
    m2 = _mac(conn, "KGb", PENCERE_ICI[1])
    legs = [_leg(m1), _leg(m2)]
    stamp_odds(conn, legs)
    save_coupon(conn, "combo", legs, 4.0, 0.3025, 0.21, source="manual")
    s = open_window_usage(conn)["2099-05-01-9"]
    assert s["count"] == 1                       # kombine = tek bahis
    assert s["groups"][("E0", "1x2")] == 2       # ama iki ayak
    leg3 = _leg(_mac(conn, "KGc", PENCERE_ICI[2]))
    stamp_odds(conn, [leg3])
    with pytest.raises(WindowBudgetError, match="korele"):
        save_coupon(conn, "single", [leg3], 2.0, 0.55, 0.1, source="auto")