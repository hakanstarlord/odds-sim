"""Ilk yari modeli: Dixon-Coles gol beklentilerinin iki yariya bolunmesi.

Takimlarin mac geneli gol beklentisi (lambda) veriden ogrenilen bir yari
bolusum orani (rho ~ 0.45: gollerin ilk yarida atilan payi) ile ikiye ayrilir.
Iki yarinin skor dagilimlari bagimsiz Poisson kabul edilir; bunlardan:

- Ilk yari 1X2 olasiliklari (market: ht_1x2, oran karsiligi h2h_h1)
- IY/MS 9-sonuc olasiliklari (market: ht_ft — panelde bilgi amacli)

turetilir. Dusuk skor duzeltmesi (tau) tam mac dagiliminda kalir; yarilarda
uygulanmaz (v1 sadeligi).
"""

from datetime import timedelta

import numpy as np
import pandas as pd
from scipy.special import gammaln

from .model import DixonColes

HALF_GOALS = 6          # yari basina skor izgarasi ust siniri
DEFAULT_RHO = 0.45      # veri yoksa: gollerin ~%45'i ilk yarida
MIN_HT_MATCHES = 200

IYMS_OUTCOMES = [f"{a}/{b}" for a in "1X2" for b in "1X2"]  # 1/1, 1/X, ...
_SIGN = {1: "1", 0: "X", -1: "2"}


def half_share(df: pd.DataFrame) -> float:
    """Gollerin ilk yarida atilan payi (rho). df: hthg/htag/fthg/ftag kolonlu."""
    d = df.dropna(subset=["hthg", "htag"])
    total = d["fthg"].sum() + d["ftag"].sum()
    if len(d) < MIN_HT_MATCHES or total == 0:
        return DEFAULT_RHO
    return float((d["hthg"].sum() + d["htag"].sum()) / total)


def _half_grid(lam_h: float, lam_a: float) -> np.ndarray:
    goals = np.arange(HALF_GOALS + 1)
    ph = np.exp(goals * np.log(lam_h) - lam_h - gammaln(goals + 1))
    pa = np.exp(goals * np.log(lam_a) - lam_a - gammaln(goals + 1))
    grid = np.outer(ph, pa)
    return grid / grid.sum()


def predict_halves(model: DixonColes, home: str, away: str,
                   rho: float = DEFAULT_RHO) -> dict:
    """Ilk yari 1X2 + IY/MS olasiliklari. 'unknown' gol modelinden gelir."""
    att_h, def_h, unk_h = model._rating(home)
    att_a, def_a, unk_a = model._rating(away)
    lh = float(np.exp(model.mu + model.home_adv + att_h + def_a))
    la = float(np.exp(model.mu + att_a + def_h))

    g1 = _half_grid(lh * rho, la * rho)              # ilk yari
    g2 = _half_grid(lh * (1 - rho), la * (1 - rho))  # ikinci yari

    ht = {"H": float(np.tril(g1, -1).sum()),
          "D": float(np.trace(g1)),
          "A": float(np.triu(g1, 1).sum())}

    # IY/MS: ilk yari skoru (a1, b1) + ikinci yari skoru (a2, b2) birlesimi
    iyms = {o: 0.0 for o in IYMS_OUTCOMES}
    idx = np.arange(HALF_GOALS + 1)
    for a1 in idx:
        for b1 in idx:
            p1 = g1[a1, b1]
            if p1 < 1e-9:
                continue
            iy = _SIGN[int(np.sign(a1 - b1))]
            for a2 in idx:
                for b2 in idx:
                    p2 = g2[a2, b2]
                    if p2 < 1e-9:
                        continue
                    ms = _SIGN[int(np.sign((a1 + a2) - (b1 + b2)))]
                    iyms[f"{iy}/{ms}"] += float(p1 * p2)
    total = sum(iyms.values())
    iyms = {k: v / total for k, v in iyms.items()}

    return {"ht": ht, "iyms": iyms,
            "unknown": [t for t, u in ((home, unk_h), (away, unk_a)) if u]}


def load_ht_data(conn, league: str) -> pd.DataFrame:
    # Cift-evren tek sayim (kod inceleme Y-02): sync_match_stats IY sonucunu
    # odds-api 'settled' ikizine de kopyalar; FD kapsamli liglerde egitim
    # yalniz 'finished' kaynagi alir — 1X2'deki load_league politikasi.
    from .backtest import FOOTBALL_DATA_COVERED

    statuses = ("finished",) if league in FOOTBALL_DATA_COVERED \
        else ("finished", "settled")
    df = pd.read_sql_query(
        f"""SELECT season, match_date, home_team, away_team,
                   fthg, ftag, hthg, htag, htr
            FROM matches WHERE league = ? AND htr IS NOT NULL
                  AND status IN ({','.join('?' * len(statuses))})
            ORDER BY match_date""",
        conn, params=(league, *statuses),
    )
    df["match_date"] = pd.to_datetime(df["match_date"].str[:10])
    return df


def run_backtest(goals_df: pd.DataFrame, ht_df: pd.DataFrame, league: str,
                 retrain_days: int = 28, xi: float = 0.001) -> pd.DataFrame:
    """Ilk yari 1X2 backtesti: gol modeli + rho ile IY tahmini vs gercek htr.

    goals_df: backtest.load_league ciktisi (alt lig dahil, egitim icin).
    ht_df: ilk yari sonuclu maclar (test kumesi bu ligden secilir).
    """
    seasons = sorted(ht_df["season"].dropna().unique())
    if len(seasons) < 3:
        raise ValueError("IY backtesti icin en az 3 sezon ilk yari verisi gerekli.")
    test_df = ht_df[ht_df["season"].isin(seasons[2:])]

    records = []
    chunk_start = test_df["match_date"].min()
    last = test_df["match_date"].max()
    while chunk_start <= last:
        chunk_end = chunk_start + timedelta(days=retrain_days)
        chunk = test_df[(test_df["match_date"] >= chunk_start)
                        & (test_df["match_date"] < chunk_end)]
        if len(chunk):
            train_goals = goals_df[goals_df["match_date"] < chunk_start]
            model = DixonColes(xi=xi).fit(train_goals, as_of=chunk_start)
            rho = half_share(ht_df[ht_df["match_date"] < chunk_start])
            for row in chunk.itertuples():
                p = predict_halves(model, row.home_team, row.away_team, rho)
                records.append({"match_date": row.match_date, "htr": row.htr,
                                "pH": p["ht"]["H"], "pD": p["ht"]["D"],
                                "pA": p["ht"]["A"]})
        chunk_start = chunk_end
    return pd.DataFrame(records)


def print_report(league: str, results: pd.DataFrame) -> None:
    from .backtest import calibration_table, evaluate

    results = results.rename(columns={"htr": "ftr"})  # evaluate ftr bekliyor
    m = evaluate(results)
    print(f"\n=== {league} ilk yari 1X2 — {m['n']} test maci ===")
    print(f"  log-loss : model {m['log_loss']:.4f}  |  "
          f"frekans bazi (ex-post) {m['baseline_log_loss']:.4f}")
    print(f"  isabet   : {m['accuracy']:.1%}  (IY dagilimi: ev {m['home_rate']:.0%} / "
          f"beraberlik {m['draw_rate']:.0%} / dep {m['away_rate']:.0%})")
    verdict = "katki VAR" if m["log_loss"] < m["baseline_log_loss"] else "baz gecilemedi"
    print(f"  sonuc    : {verdict}")
    print("  Kalibrasyon:")
    for r in calibration_table(results).itertuples():
        print(f"    {r.aralik:>9s}  tahmin {r.tahmin_ort:.3f}  "
              f"gerceklesen {r.gerceklesen:.3f}  (n={r.adet})")
