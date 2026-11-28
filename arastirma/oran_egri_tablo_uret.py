"""oran_egri.TABLO sabitini üretir (2026-08-30).

Üretim modülü `odds_sim/oran_egri.py` bu betiğin çıktısındaki sabitleri
GÖMÜLÜ taşır — data/ bağımlılığı yok (Matches_ext 43 MB ve ÖLÜ depo;
tablo donuk tarihsel artefakttır). Havuz, dış doğrulama sınavının
(arastirma/oran_egri_dis_sinav.py) doğruladığı havuzun TA KENDİSİDİR:
Matches_ext < 2023-08-01 (158.369 maç). Tam-havuz (230K) tazelemesi
AYRI karardır ve yeni sınav ister — sınanan neyse üretime o girer.

    python arastirma/oran_egri_tablo_uret.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VERI = Path(__file__).resolve().parent.parent / "data"
SINIFLAR = ["1/1", "1/X", "1/2", "X/1", "X/X", "X/2", "2/1", "2/X", "2/2"]
KESIM = "2023-08-01"
ALFA = 1.0
H2S = {"H": "1", "D": "X", "A": "2"}


def main() -> int:
    me = pd.read_csv(VERI / "Matches_ext.csv",
                     usecols=["MatchDate", "FTResult", "HTResult",
                              "OddHome", "OddDraw", "OddAway"])
    me = me.dropna().query("OddHome>1 and OddDraw>1 and OddAway>1")
    me = me[me.MatchDate < KESIM]
    me["iyms"] = me.HTResult.map(H2S) + "/" + me.FTResult.map(H2S)
    inv = 1 / me[["OddHome", "OddDraw", "OddAway"]].to_numpy()
    p = inv / inv.sum(axis=1)[:, None]
    me["pH"], me["pD"] = p[:, 0], p[:, 1]

    ph_ic = np.quantile(me.pH, np.linspace(0, 1, 9))[1:-1]   # 7 iç kenar
    pd_ic = np.quantile(me.pD, np.linspace(0, 1, 4))[1:-1]   # 2 iç kenar
    hi = np.searchsorted(ph_ic, me.pH, side="right")
    di = np.searchsorted(pd_ic, me.pD, side="right")
    me["hucre"] = hi * 3 + di

    print(f"# havuz: {len(me)} mac (< {KESIM}); Laplace alfa={ALFA}")
    print(f"PH_KENAR = {tuple(round(float(x), 6) for x in ph_ic)}")
    print(f"PD_KENAR = {tuple(round(float(x), 6) for x in pd_ic)}")
    print("TABLO = (")
    for h in range(24):
        g = me[me.hucre == h]
        s = g.iyms.value_counts().reindex(SINIFLAR).fillna(0).to_numpy()
        f = (s + ALFA) / (s.sum() + ALFA * 9)
        satir = ", ".join(f"{x:.5f}" for x in f)
        print(f"    ({satir}),  # h{h} n={len(g)}")
    print(")")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
