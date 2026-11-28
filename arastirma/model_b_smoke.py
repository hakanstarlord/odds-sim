"""Model B ilk kalibrasyon smoke'u — KARAR DEGIL, KESIF.

Uc aktif ligde (T1/B1/E0) rolling backtest: yalniz A ve alfa {0.25, 0.5, 1.0}
harmanlari. Ayni test maclari uzerinde log-loss/Brier karsilastirmasi +
harmanin fiilen aktif oldugu (w>0) altkumede eslesmis log-loss farki.

Veri: sunucudan indirilen guncel snapshot (data/odds_sim.db, 2026-07-25).
Alfa secimi BU tablodan yapilmaz — cift sinav cercevesi ayri is; bu koşum
yalnizca 'harman sinyal tasiyor mu' ilk kanitini toplar.
"""

import time

# repo kokunden calistirin: python arastirma/model_b_smoke.py

from odds_sim import backtest, db
from odds_sim.model import get_xi

LIGLER = ("T1", "B1", "E0")
ALFALAR = (None, 0.25, 0.5, 1.0)

conn = db.connect()
sonuclar = {}

for lig in LIGLER:
    df = backtest.load_league(conn, lig)
    xi = get_xi(lig)
    print(f"\n=== {lig} (n={len(df)}, xi={xi}) ===", flush=True)
    for alfa in ALFALAR:
        t0 = time.time()
        res = backtest.run_backtest(df, retrain_days=28, xi=xi,
                                    test_league=lig, blend_alpha=alfa)
        m = backtest.evaluate(res)
        pay = float((res["w"] > 0).mean()) if "w" in res else 0.0
        etiket = "A (salt gol)" if alfa is None else f"harman a={alfa}"
        print(f"  {etiket:16s} n={m['n']:4d} logloss={m['log_loss']:.4f} "
              f"brier={m['brier']:.4f} isabet={m['accuracy']:.3f} "
              f"w>0 pay={pay:.0%} ({time.time()-t0:.0f}s)", flush=True)
        sonuclar[(lig, alfa)] = res

    # eslesmis karsilastirma: harmanin fiilen degistirdigi maclarda dLL
    a_res = sonuclar[(lig, None)].set_index(["match_date", "home_team", "away_team"])
    import numpy as np
    for alfa in ALFALAR[1:]:
        h = sonuclar[(lig, alfa)].set_index(["match_date", "home_team", "away_team"])
        ortak = a_res.join(h, how="inner", rsuffix="_h")
        aktif = ortak[ortak["w"] > 0]
        if aktif.empty:
            print(f"  a={alfa}: harman hic aktif olmadi", flush=True)
            continue
        idx = aktif["ftr"].map({"H": "pH", "D": "pD", "A": "pA"})
        ll_a = -np.log(np.clip([aktif.at[i, c] for i, c in zip(aktif.index, idx)], 1e-12, None))
        ll_h = -np.log(np.clip([aktif.at[i, c + "_h"] for i, c in zip(aktif.index, idx)], 1e-12, None))
        d = ll_a - ll_h  # pozitif = harman daha iyi
        print(f"  eslesmis a={alfa}: n={len(aktif)} dLL={d.mean():+.4f} "
              f"(harman {'IYI' if d.mean() > 0 else 'KOTU'}; "
              f"kazandigi mac payi {float((d > 0).mean()):.0%})", flush=True)

print("\nSMOKE BITTI", flush=True)
