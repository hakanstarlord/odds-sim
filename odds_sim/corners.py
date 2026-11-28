"""Korner modeli: Dixon-Coles yapisinin korner ikizi.

Her takima "korner uretme" (attack) ve "korner yaptirma" (defense) gucu atanir;
ev avantaji ve ustel zaman agirligi gol modeliyle aynidir, dusuk skor duzeltmesi
(tau) yoktur. Toplam korner dagilimi iki Poisson'un toplamidir; korner sayilari
Poisson'dan daha sacilimli oldugu icin egitim verisinden moment eslemeyle bir
Negatif Binom sacilim parametresi (k) turetilir ve asiri sacilim varsa alt/ust
olasiliklari NB dagilimiyla hesaplanir.
"""

from datetime import timedelta

from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import gammaln
from scipy.stats import nbinom, poisson

LINES = (8.5, 9.5, 10.5)  # desteklenen toplam korner cizgileri
MIN_MATCHES = 300         # egitim icin asgari kornerli mac sayisi


class CornerModel:
    # cizgiler SINIF uyesi (2026-08-28): CardModel ayni mekanigi farkli
    # cizgilerle kullanir — module-global LINES'i predict_total icinde sabit
    # okumak alt sinifa cizgi override'i imkansiz kiliyordu. Davranis ayni.
    LINES = LINES

    def __init__(self, xi: float = 0.001):
        self.xi = xi
        self.teams: dict[str, int] = {}
        # fit() sonrasi dolan alanlar: Any anotasyonu (H4 kalibi — model.py /
        # xg_model.py ile ayni; None baslangici tip olarak "None" cikarilmasin)
        self.attack: Any = None
        self.defense: Any = None
        self.mu: Any = None
        self.home_adv: Any = None
        self.k: float | None = None  # NB sacilim; None = Poisson yeterli

    def fit(self, df: pd.DataFrame, as_of=None,
            cols: tuple[str, str] = ("hc", "ac")) -> "CornerModel":
        """df kolonlari: home_team, away_team, cols[0], cols[1], match_date.

        cols varsayilani korner sozlesmesidir (hc/ac); CardModel ayni
        olabilirligi kart kolonlariyla cagirir (2026-08-28).
        """
        hkol, akol = cols
        df = df.dropna(subset=[hkol, akol])
        team_list = sorted(set(df["home_team"]) | set(df["away_team"]))
        self.teams = {t: i for i, t in enumerate(team_list)}
        n = len(team_list)

        h = df["home_team"].map(self.teams).to_numpy()
        a = df["away_team"].map(self.teams).to_numpy()
        hcv = df[hkol].to_numpy(dtype=float)
        acv = df[akol].to_numpy(dtype=float)
        as_of = as_of or df["match_date"].max()
        days = (as_of - df["match_date"]).dt.days.to_numpy(dtype=float)
        w = np.exp(-self.xi * np.clip(days, 0, None))

        x0 = np.zeros(2 * n + 2)
        x0[2 * n] = np.log(max(df[hkol].mean(), 1.0))

        def nll(params):
            att = params[:n] - params[:n].mean()
            deff = params[n:2 * n] - params[n:2 * n].mean()
            mu, home_adv = params[2 * n], params[2 * n + 1]
            lh = np.exp(mu + home_adv + att[h] + deff[a])
            la = np.exp(mu + att[a] + deff[h])
            ll = (hcv * np.log(lh) - lh - gammaln(hcv + 1)
                  + acv * np.log(la) - la - gammaln(acv + 1))
            return -(w * ll).sum()

        bounds = [(-2, 2)] * (2 * n) + [(-1, 3), (-1, 1)]
        res = minimize(nll, x0, method="L-BFGS-B", bounds=bounds,
                       options={"maxfun": 200_000, "maxiter": 2000, "ftol": 1e-8})
        # sonlanma-mesaji politikasi dahil tum denetim check_fit'te (O-05)
        from .model import check_fit
        check_fit(res, nll, x0, "Korner modeli", weight_total=w.sum(),
                  bounds=bounds)
        p = res.x
        self.attack = p[:n] - p[:n].mean()
        self.defense = p[n:2 * n] - p[n:2 * n].mean()
        self.mu, self.home_adv = p[2 * n], p[2 * n + 1]

        # asiri sacilim: toplam kornerin gozlenen varyansi Poisson'u asiyorsa
        # moment eslemeyle NB k parametresi (var = m + m^2/k)
        totals = hcv + acv
        m, v = totals.mean(), totals.var()
        self.k = float(m * m / (v - m)) if v > m * 1.05 else None
        return self

    def _rating(self, team: str) -> tuple[float, float, bool]:
        i = self.teams.get(team)
        if i is not None:
            return self.attack[i], self.defense[i], False
        return 0.0, 0.0, True  # bilinmeyen takim: lig ortalamasi

    def predict_total(self, home: str, away: str) -> dict:
        """Toplam korner beklentisi ve cizgi alt/ust olasiliklari."""
        att_h, def_h, unk_h = self._rating(home)
        att_a, def_a, unk_a = self._rating(away)
        lh = np.exp(self.mu + self.home_adv + att_h + def_a)
        la = np.exp(self.mu + att_a + def_h)
        lam = lh + la

        def p_over(line: float) -> float:
            if self.k:
                p = self.k / (self.k + lam)
                return float(1 - nbinom.cdf(int(line), self.k, p))
            return float(1 - poisson.cdf(int(line), lam))

        out = {"lambda_total": float(lam), "lambda_home": float(lh),
               "lambda_away": float(la),
               "unknown": [t for t, u in ((home, unk_h), (away, unk_a)) if u]}
        for line in self.LINES:
            over = p_over(line)
            out[f"over{line}"] = over
            out[f"under{line}"] = 1 - over
        return out


def load_corner_data(conn, league: str) -> pd.DataFrame:
    # Cift-evren tek sayim (kod inceleme Y-02): sync_match_stats korneri
    # odds-api 'settled' ikizine de kopyalar; FD kapsamli liglerde egitim
    # yalniz 'finished' kaynagi alir — 1X2'deki load_league politikasi.
    from .backtest import FOOTBALL_DATA_COVERED

    statuses = ("finished",) if league in FOOTBALL_DATA_COVERED \
        else ("finished", "settled")
    df = pd.read_sql_query(
        f"""SELECT season, match_date, home_team, away_team, hc, ac
            FROM matches WHERE league = ? AND hc IS NOT NULL AND ac IS NOT NULL
                  AND status IN ({','.join('?' * len(statuses))})
            ORDER BY match_date""",
        conn, params=(league, *statuses),
    )
    df["match_date"] = pd.to_datetime(df["match_date"].str[:10])
    return df


def run_backtest(df: pd.DataFrame, retrain_days: int = 28,
                 xi: float = 0.001) -> pd.DataFrame:
    """Her test maci icin cizgi olasiliklari + gercek toplam korner."""
    seasons = sorted(df["season"].dropna().unique())
    if len(seasons) < 3:
        raise ValueError("Korner backtesti icin en az 3 sezon veri gerekli.")
    test_df = df[df["season"].isin(seasons[2:])]

    records = []
    chunk_start = test_df["match_date"].min()
    last = test_df["match_date"].max()
    while chunk_start <= last:
        chunk_end = chunk_start + timedelta(days=retrain_days)
        chunk = test_df[(test_df["match_date"] >= chunk_start)
                        & (test_df["match_date"] < chunk_end)]
        if len(chunk):
            train = df[df["match_date"] < chunk_start]
            model = CornerModel(xi=xi).fit(train, as_of=chunk_start)
            for row in chunk.itertuples():
                p = model.predict_total(row.home_team, row.away_team)
                rec = {"match_date": row.match_date, "total": row.hc + row.ac,
                       "lambda": p["lambda_total"]}
                for line in LINES:
                    rec[f"p_over{line}"] = p[f"over{line}"]
                records.append(rec)
        chunk_start = chunk_end
    return pd.DataFrame(records)


def evaluate(results: pd.DataFrame, train_over_rates: dict | None = None) -> dict:
    out: dict[str, Any] = {"n": len(results),
           "mae": float((results["lambda"] - results["total"]).abs().mean()),
           "mean_total": float(results["total"].mean()),
           "lines": {}}
    for line in LINES:
        p = results[f"p_over{line}"].to_numpy().clip(1e-12, 1 - 1e-12)
        y = (results["total"] > line).to_numpy().astype(float)
        base = y.mean()
        base_ll = -(base * np.log(max(base, 1e-12))
                    + (1 - base) * np.log(max(1 - base, 1e-12)))
        out["lines"][line] = {
            "log_loss": float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()),
            "baseline_log_loss": float(base_ll),
            "over_rate": float(base),
        }
    return out


def calibration_table(results: pd.DataFrame, line: float = 9.5,
                      n_bins: int = 5) -> pd.DataFrame:
    p = results[f"p_over{line}"].to_numpy()
    y = (results["total"] > line).to_numpy().astype(float)
    bins = np.minimum((p * n_bins).astype(int), n_bins - 1)
    rows = []
    for b in range(n_bins):
        mask = bins == b
        if mask.sum() == 0:
            continue
        rows.append({"aralik": f"{b / n_bins:.0%}-{(b + 1) / n_bins:.0%}",
                     "tahmin_ort": float(p[mask].mean()),
                     "gerceklesen": float(y[mask].mean()),
                     "adet": int(mask.sum())})
    return pd.DataFrame(rows)


def print_report(league: str, results: pd.DataFrame) -> None:
    m = evaluate(results)
    print(f"\n=== {league} korner — {m['n']} test maci ===")
    print(f"  ortalama toplam korner: {m['mean_total']:.2f}  |  "
          f"beklenti MAE: {m['mae']:.2f}")
    for line, s in m["lines"].items():
        verdict = "katki VAR" if s["log_loss"] < s["baseline_log_loss"] else "baz gecilemedi"
        print(f"  {line} ust: log-loss {s['log_loss']:.4f} | "
              f"ex-post baz {s['baseline_log_loss']:.4f} "
              f"(ust orani {s['over_rate']:.0%}) — {verdict}")
    print("  Kalibrasyon (9.5 ust):")
    for r in calibration_table(results).itertuples():
        print(f"    {r.aralik:>9s}  tahmin {r.tahmin_ort:.3f}  "
              f"gerceklesen {r.gerceklesen:.3f}  (n={r.adet})")
