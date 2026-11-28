"""A0 TABAN OLCUMU: mevcut halves.py 9 sinifli IY/MS'de ne kadar iyi? (2026-07-29)

Codex'in HTFT-State plani (raporlar/matrix_esinli_tahmin_modeli_plan_raporu
_2026-07-28.pdf) F1 fazinda "A0 yeniden uretim / referans metrik paketi"
istiyor. Mevcut `backtest-ht` YALNIZ ilk yari 1X2'yi puanliyor; 9 sinifli
IY/MS olasiliklari uretiliyor ama HIC OLCULMUYOR. Bu betik o boslugu kapatir.

Ayni rolling semasi (sezon[2:] test, 28 gunde bir yeniden egitim) ile
karsilastirilanlar:
  A0        — mevcut model (bagimsiz Poisson yarilar, sabit rho)
  frekans   — ex-post 9 sinif frekansi (ust sinir: gelecegi gormus taban)
  bagimsiz  — IY 1X2 ve MS 1X2 marjinallerinin CARPIMI (yarilarin
              bagimsizligini varsayan naif taban; A0'in ustune ne
              kattigini gosterir)

Cikti: sinif bazli log-loss, Brier, ve nadir siniflarda (2/1, 1/2) kalibrasyon.
"""

import numpy as np
import pandas as pd

from odds_sim import backtest, db, halves
from odds_sim.model import DixonColes, get_xi
from odds_sim.value import ACTIVE_LEAGUES

EPS = 1e-12
SIGN = {1: "1", 0: "X", -1: "2"}


def sinif(hg, ag, fhg, fag) -> str:
    return SIGN[np.sign(hg - ag)] + "/" + SIGN[np.sign(fhg - fag)]


def kosul(conn, lg: str, retrain_days: int = 28) -> pd.DataFrame:
    ht_df = halves.load_ht_data(conn, lg)
    goals_df = backtest.load_league(conn, lg)
    if len(ht_df) < halves.MIN_HT_MATCHES:
        return pd.DataFrame()
    seasons = sorted(ht_df["season"].dropna().unique())
    test_df = ht_df[ht_df["season"].isin(seasons[2:])]
    xi = get_xi(lg)

    kayit = []
    t0 = test_df["match_date"].min()
    son = test_df["match_date"].max()
    while t0 <= son:
        t1 = t0 + pd.Timedelta(days=retrain_days)
        chunk = test_df[(test_df["match_date"] >= t0) & (test_df["match_date"] < t1)]
        if len(chunk):
            train = goals_df[goals_df["match_date"] < t0]
            model = DixonColes(xi=xi).fit(train, as_of=t0)
            rho = halves.half_share(ht_df[ht_df["match_date"] < t0])
            for r in chunk.itertuples():
                p = halves.predict_halves(model, r.home_team, r.away_team, rho)
                gercek = sinif(r.hthg, r.htag, r.fthg, r.ftag)
                sat = {"lig": lg, "tarih": r.match_date, "gercek": gercek}
                for k in halves.IYMS_OUTCOMES:
                    sat[f"p_{k}"] = p["iyms"][k]
                # bagimsiz taban: IY 1X2 x MS 1X2 marjinalleri
                ht = p["ht"]
                ms = model.predict(r.home_team, r.away_team)
                ms_m = {"1": ms["home"], "X": ms["draw"], "2": ms["away"]}
                ht_m = {"1": ht["H"], "X": ht["D"], "2": ht["A"]}
                for a in "1X2":
                    for b in "1X2":
                        sat[f"b_{a}/{b}"] = ht_m[a] * ms_m[b]
                kayit.append(sat)
        t0 = t1
    return pd.DataFrame(kayit)


def ll(df: pd.DataFrame, on: str) -> float:
    p = np.array([df.loc[i, f"{on}{df.loc[i, 'gercek']}"] for i in df.index])
    return float(-np.log(np.clip(p, EPS, 1)).mean())


def brier(df: pd.DataFrame, on: str) -> float:
    tot = 0.0
    for k in halves.IYMS_OUTCOMES:
        y = (df["gercek"] == k).astype(float)
        tot += ((df[f"{on}{k}"] - y) ** 2).sum()
    return float(tot / len(df))


def main() -> None:
    conn = db.connect()
    parcalar = []
    for lg in ACTIVE_LEAGUES:
        d = kosul(conn, lg)
        if not d.empty:
            parcalar.append(d)
            print(f"  {lg}: {len(d)} test maci", flush=True)
    df = pd.concat(parcalar, ignore_index=True)

    # ex-post frekans tabani (gelecegi gormus — ust sinir)
    frek = df["gercek"].value_counts(normalize=True)
    for k in halves.IYMS_OUTCOMES:
        df[f"f_{k}"] = frek.get(k, EPS)

    print(f"\n=== 9 SINIFLI IY/MS — {len(df)} test maci (aktif ligler) ===")
    print(f"{'model':<24}{'log-loss':>10}{'Brier':>9}")
    for ad, on in (("A0 (mevcut halves)", "p_"),
                   ("bagimsiz IYx MS", "b_"),
                   ("ex-post frekans", "f_")):
        print(f"{ad:<24}{ll(df, on):>10.4f}{brier(df, on):>9.4f}")

    print("\n=== LIG BAZINDA (A0 - frekans; negatif = A0 iyi) ===")
    for lg, g in df.groupby("lig"):
        print(f"  {lg:4s} n={len(g):5d}  dLL {ll(g,'p_')-ll(g,'f_'):+.4f}")

    print("\n=== NADIR SINIFLAR ===")
    for k in ("2/1", "1/2"):
        y = (df["gercek"] == k)
        print(f"  {k}: gercek %{100*y.mean():.2f} | A0 ort tahmin "
              f"%{100*df[f'p_{k}'].mean():.2f} | frekans %{100*frek.get(k,0):.2f}"
              f" | olay {int(y.sum())}")
        ust = df[f"p_{k}"] >= df[f"p_{k}"].quantile(0.90)
        print(f"      A0'in en emin %10'unda gerceklesme: %{100*y[ust].mean():.2f}"
              f" (n={int(ust.sum())}) — ayirt etme {'VAR' if y[ust].mean() > y.mean() else 'YOK'}")


if __name__ == "__main__":
    main()
