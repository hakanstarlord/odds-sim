"""B1B FEEDER MINI SINAVI (2026-08-08) — onsel protokolu §4.

B1, feeder'i olmayan TEK takip ligiydi (FEEDER_LEAGUE'de girdi yok); terfi
eden takimlar (canli vaka: SK Beveren) lig sonu varsayilanina dusuyordu.
Challenger Pro League api-football'da kimlik 145 (2026-08-08 /leagues
dogrulamasi); 2223-2526 sezonlari (939 mac) gecici sunucu DB'sinden yerel
DB'ye alindi.

SONUC KAYDI: ayni gun Hakan onayiyla B1B KALICI eklendi (FEEDER_LEAGUE'de
artik varsayilan; as-run RED + boyutlama kusuru tartismasi
raporlar/b1b_mini_sinav_2026-08-08.md). Betik yeniden kosulabilir kalsin
diye toggle'i TERSINE cevirdik: feeder'siz kolu, kalici girdiyi gecici
KALDIRARAK olcer ve finally'de geri koyar — ilk kosumdaki olcumun birebir
aynisi, yalniz varsayilanin yonu degisti.

KABUL (protokol §4, kosumdan once): B1 kalibrasyonu non-inferior —
hizali ortalama LL farkinin (feeder'siz − feeder'li; >0 feeder iyi)
gun-kumeli tek yonlu %95 ALT siniri ≥ −0.0005 — VE yeni-gelen kapsamasi
artar (sayiyla raporlanir). Motivasyon iyilesme degil KAPSAMA: ustunluk
sart degil, zarar vermeme sart.

Kanit: data/b1b_mini_sinav.csv. Kosum: python arastirma/b1b_mini_sinav.py
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import numpy as np

from odds_sim import backtest, db
from odds_sim.model import get_xi
from odds_sim.roi import _gun_kumeli_oran

DELTA = 0.0005
BOOT_N = 10_000
SEED = 20260808


def main() -> None:
    conn = db.connect()
    xi = get_xi("B1")

    feederli_df = backtest.load_league(conn, "B1")
    assert "B1B" in set(feederli_df["league"]), \
        "B1B havuzda yok — FEEDER_LEAGUE girdisi mi silindi? (2026-08-08 karari)"
    onceki = backtest.FEEDER_LEAGUE.pop("B1")     # runtime, yalniz bu kosum
    try:
        feedersiz_df = backtest.load_league(conn, "B1")
    finally:
        backtest.FEEDER_LEAGUE["B1"] = onceki
    assert "B1B" not in set(feedersiz_df["league"])
    n_b1b = int((feederli_df["league"] == "B1B").sum())
    print(f"cerceve: feeder'siz {len(feedersiz_df)} mac, "
          f"feeder'li {len(feederli_df)} (+{n_b1b} B1B)", flush=True)

    r0 = backtest.run_backtest(feedersiz_df, retrain_days=28, xi=xi,
                               test_league="B1")
    r1 = backtest.run_backtest(feederli_df, retrain_days=28, xi=xi,
                               test_league="B1")

    key = ["match_date", "home_team", "away_team"]
    a = r0[key].copy()
    a["ll_yok"] = backtest._match_ll(r0)
    a["fb_yok"] = r0["fallback"].astype(int)
    b = r1[key].copy()
    b["ll_var"] = backtest._match_ll(r1)
    b["fb_var"] = r1["fallback"].astype(int)
    m = a.merge(b, on=key)
    m["fark"] = m["ll_yok"] - m["ll_var"]   # >0: feeder'li daha iyi
    m.to_csv("data/b1b_mini_sinav.csv", index=False)

    g = m.groupby(m["match_date"].dt.normalize()).agg(
        pay=("fark", "sum"), payda=("fark", "size"))
    rng = np.random.default_rng([SEED])
    orn = _gun_kumeli_oran(g["pay"].to_numpy(),
                           g["payda"].to_numpy(dtype=float), rng, BOOT_N)
    ort = float(g["pay"].sum() / g["payda"].sum())
    alt = float(np.percentile(orn, 5))

    fb_kurtulan = int(((m["fb_yok"] == 1) & (m["fb_var"] == 0)).sum())
    print(f"\nhizali {len(m)} mac / {len(g)} gun")
    print(f"ort LL farki (feeder lehine +): {ort:+.5f}")
    print(f"tek yonlu %95 alt sinir       : {alt:+.5f}  (esik >= {-DELTA})")
    print(f"fallback'ten kurtulan mac      : {fb_kurtulan} "
          f"(feeder'siz fallback {int(m['fb_yok'].sum())} -> "
          f"feeder'li {int(m['fb_var'].sum())})")

    non_inf = alt >= -DELTA
    kapsama = fb_kurtulan > 0 or n_b1b > 0
    print(f"\nKARAR: non-inferiority {'OK' if non_inf else 'RED'} | "
          f"kapsama {'OK' if kapsama else 'RED'} -> "
          f"{'KABUL (FEEDER_LEAGUE + LEAGUE_IDS kalici degisikligi acilir)' if non_inf and kapsama else 'RED (feeder eklenmez)'}",
          flush=True)


if __name__ == "__main__":
    main()
