"""H2: fikstur baglami kovaryatli Dixon-Coles (ARASTIRMA MODULU).

BU MODUL CANLI AKISTA KULLANILMAZ. xg_model.py ile ayni statudedir: once
rolling backtest CIFT SINAVI (kalibrasyon VE kapili ROI), kapi gecilmeden
predict/value yoluna baglanmaz. Protokol:
raporlar/h2_fikstur_baglami_protokol_2026-07-28.md (DONDURULDU).

Hipotez: maclar arasi dinlenme, fikstur yogunlugu ve hafta ici oynama,
takim gucu + ev avantajinin aciklayamadigi bir gol-orani etkisi tasir.

Model — Dixon-Coles olabilirligi takim-mac kovaryatlariyla genisletilir:

    lambda_ev  = exp(mu + home_adv + att_ev + def_dep + beta . x_ev)
    lambda_dep = exp(mu           + att_dep + def_ev  + beta . x_dep)

beta LIG ICINDE ORTAKTIR (lig bazli katsayi yok — lig bazli piyasa-blend
alfasinin ROI reddi emsal). rho/tau duzeltmesi model.py'deki gibi korunur.

Dinlenme verisi TUM resmi maclardan gelir (lig + kupa + Avrupa,
data/h2_fixtures.db; arastirma/h2_fikstur_cek.py). YALNIZ lig maclarindan
hesaplanan dinlenme, Avrupa oynayan takimlarda sistematik olarak fazla
gorunur ve hata takim gucuyle korele oldugundan sahte sinyal uretir.

Veri yoksa (takim fikstur tablosunda yoksa, sezonun ilk maci) kovaryat 0'dir
— xg_model'deki w=0 graceful degradation ile ayni ruh: ozellik yoksa model
sessizce tabana doner, satir atilmaz.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import gammaln

from .model import MAX_GOALS, _tau, check_fit

# --- DONDURULMUS spesifikasyonlar (protokol §4; sonradan eklenemez) ---
SPECS: dict[str, tuple[str, ...]] = {
    "S1": ("rest",),
    "S2": ("rest", "midweek"),
    "S3": ("rest", "midweek", "congestion"),
}

REST_LO, REST_HI, REST_REF = 2.0, 14.0, 7.0
CONGESTION_WINDOW = 14          # gun
CONGESTION_REF = 2.0            # 14 gunde tipik mac sayisi (merkezleme)
PLACEBO_SEED = 2026_07_28

FIXTURES_DB = Path(__file__).resolve().parent.parent / "data" / "h2_fixtures.db"

# Protokol §2 "onceki RESMI mac" der. Hazirlik/gosteri maclari dinlenmeyi
# tuketmez (rotasyonlu kadro) ve sayilsa rest'i sistematik olarak KISALTIR:
# ornek Galatasaray'da 34 hazirlik maci var. api-football /fixtures ucunda
# league.type alani bos donuyor, bu yuzden ad bazli dislama. 27.989 satirin
# 3.362'si (%12) bu listeye giriyor.
FRIENDLY_COMPS = {
    "Friendlies Clubs", "Friendlies", "Premier League - Summer Series",
    "Emirates Cup", "MLS All-Star",
}


def x_rest(rest: float | None) -> float:
    """log(clip(rest, 2, 14) / 7). 7 gun -> 0; kisa dinlenme negatif."""
    if rest is None or not np.isfinite(rest):
        return 0.0
    return float(np.log(min(max(rest, REST_LO), REST_HI) / REST_REF))


class FixtureContext:
    """Takim-tarih -> (rest, congestion). Tum resmi maclardan."""

    def __init__(self, db_path: Path | str = FIXTURES_DB):
        self.dates: dict[str, np.ndarray] = {}
        p = Path(db_path)
        if not p.exists():
            raise FileNotFoundError(
                f"{p} yok — once: PYTHONPATH=. python arastirma/h2_fikstur_cek.py")
        conn = sqlite3.connect(p)
        df = pd.read_sql_query(
            "SELECT our_team, match_date, comp_name FROM team_fixtures", conn)
        conn.close()
        self.n_ham = len(df)
        df = df[~df["comp_name"].isin(FRIENDLY_COMPS)]
        self.n_resmi = len(df)
        # DIKKAT: datetime64[D] dizisi pandas KOLONUNA yazilirsa pandas onu
        # [ns]'e geri cevirir; sonra gun farki nanosaniye olarak cikar ve
        # x_rest sessizce sabitlenir (2026-07-28'de duman testinde yakalandi).
        # Bu yuzden [D]'ye ancak to_numpy()'den SONRA, numpy duzeyinde inilir.
        df["_d"] = pd.to_datetime(df["match_date"])
        for team, grp in df.groupby("our_team"):
            self.dates[team] = np.unique(
                grp["_d"].to_numpy().astype("datetime64[D]"))

    def known(self, team: str) -> bool:
        return team in self.dates

    def rest(self, team: str, date) -> float | None:
        arr = self.dates.get(team)
        if arr is None:
            return None
        d = np.datetime64(pd.Timestamp(date).date(), "D")
        i = int(np.searchsorted(arr, d, side="left"))   # kesin ONCEKI mac
        if i == 0:
            return None
        return float((d - arr[i - 1]).astype(int))

    def congestion(self, team: str, date) -> float | None:
        arr = self.dates.get(team)
        if arr is None:
            return None
        d = np.datetime64(pd.Timestamp(date).date(), "D")
        lo = d - np.timedelta64(CONGESTION_WINDOW, "D")
        # numpy stub'i datetime64 dizisinde timedelta aramasini
        # overload'da tanimiyor; calisma zamaninda dogru (H4).
        i = int(np.searchsorted(arr, d, side="left"))   # type: ignore[call-overload]
        j = int(np.searchsorted(arr, lo, side="left"))  # type: ignore[call-overload]
        return float(i - j)

    def features(self, team: str, date, spec: tuple[str, ...]) -> list[float]:
        out = []
        for name in spec:
            if name == "rest":
                out.append(x_rest(self.rest(team, date)))
            elif name == "midweek":
                out.append(1.0 if pd.Timestamp(date).dayofweek in (1, 2, 3) else 0.0)
            elif name == "congestion":
                c = self.congestion(team, date)
                out.append(0.0 if c is None else float(c) - CONGESTION_REF)
            else:
                raise ValueError(f"bilinmeyen kovaryat: {name}")
        return out


class PlaceboContext(FixtureContext):
    """P0: rest degerleri takvim haftasi icinde PERMUTE edilir.

    Dagilim ve mevsimsellik korunur, maca ozgu bilgi yok edilir. Bu varyant
    kalibrasyon kapisini GECERSE sinav duzenegi bozuktur ve tum sonuclar
    iptal edilir (protokol §7.3)."""

    def __init__(self, base: FixtureContext, universe: pd.DataFrame):
        self.dates = base.dates
        rng = np.random.default_rng(PLACEBO_SEED)
        u = universe.copy()
        u["gercek"] = [base.rest(t, d) for t, d in zip(u["team"], u["date"])]
        ts = pd.to_datetime(u["date"])
        u["kova"] = (ts.dt.isocalendar().year.astype(str) + "-"
                     + ts.dt.isocalendar().week.astype(str))
        karisik = u["gercek"].to_numpy(dtype=object).copy()
        for _, idx in u.groupby("kova").groups.items():
            pos = u.index.get_indexer(idx)
            karisik[pos] = rng.permutation(karisik[pos])
        self._shuffled = {
            (t, pd.Timestamp(d).date()): v
            for t, d, v in zip(u["team"], u["date"], karisik)
        }

    def rest(self, team: str, date):
        return self._shuffled.get((team, pd.Timestamp(date).date()))


def universe_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Egitim+test maclarindan (takim, tarih) evreni — plasebo permutasyonu icin."""
    ev = pd.DataFrame({"team": df["home_team"], "date": df["match_date"]})
    dep = pd.DataFrame({"team": df["away_team"], "date": df["match_date"]})
    return (pd.concat([ev, dep], ignore_index=True)
            .drop_duplicates().reset_index(drop=True))


def design_matrices(df: pd.DataFrame, ctx: FixtureContext,
                    spec: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray]:
    """(x_ev, x_dep) tasarim matrisleri — satir sirasi df ile ayni."""
    xe = np.array([ctx.features(t, d, spec)
                   for t, d in zip(df["home_team"], df["match_date"])], dtype=float)
    xa = np.array([ctx.features(t, d, spec)
                   for t, d in zip(df["away_team"], df["match_date"])], dtype=float)
    return xe, xa


class FixtureDixonColes:
    """Model A + fikstur kovaryatlari. model.DixonColes ile ayni arayuz,
    ek olarak tahmin oncesi set_match_date() cagrilir."""

    def __init__(self, xi: float, spec: tuple[str, ...], ctx: FixtureContext):
        self.xi = xi
        self.spec = spec
        self.ctx = ctx
        self.teams: dict[str, int] = {}
        # H4 anotasyonlari: bu alanlar fit() ile dolar (np.ndarray / float).
        # Anotasyonsuz halde mypy tipi None sanip fit SONRASI her kullanimi
        # hata sayiyordu. Any, "kullanmadan once fit()" sozlesmesinin
        # bugunku dogru ifadesi; gercek daraltma (Optional + narrowing)
        # modelin yasam dongusunu degistirir ve AYRI bir istir.
        self.attack: Any = None
        self.defense: Any = None
        self.mu: Any = None
        self.home_adv: Any = None
        self.rho: Any = None
        self.beta: np.ndarray | None = None
        self._date = None

    def set_match_date(self, date) -> None:
        self._date = date

    def fit(self, df: pd.DataFrame, as_of=None) -> "FixtureDixonColes":
        team_list = sorted(set(df["home_team"]) | set(df["away_team"]))
        self.teams = {t: i for i, t in enumerate(team_list)}
        n = len(team_list)
        k = len(self.spec)

        h = df["home_team"].map(self.teams).to_numpy()
        a = df["away_team"].map(self.teams).to_numpy()
        hg = df["fthg"].to_numpy(dtype=float)
        ag = df["ftag"].to_numpy(dtype=float)
        as_of = as_of or df["match_date"].max()
        days = (as_of - df["match_date"]).dt.days.to_numpy(dtype=float)
        w = np.exp(-self.xi * np.clip(days, 0, None))
        xe, xa = design_matrices(df, self.ctx, self.spec)

        x0 = np.zeros(2 * n + 3 + k)
        x0[2 * n] = 0.1
        x0[2 * n + 1] = 0.25

        def nll(params):
            att = params[:n] - params[:n].mean()
            deff = params[n:2 * n] - params[n:2 * n].mean()
            mu, home_adv, rho = params[2 * n], params[2 * n + 1], params[2 * n + 2]
            beta = params[2 * n + 3:]
            lh = np.exp(mu + home_adv + att[h] + deff[a] + xe @ beta)
            la = np.exp(mu + att[a] + deff[h] + xa @ beta)
            ll = (hg * np.log(lh) - lh - gammaln(hg + 1)
                  + ag * np.log(la) - la - gammaln(ag + 1)
                  + np.log(_tau(hg, ag, lh, la, rho)))
            return -(w * ll).sum()

        bounds = ([(-3, 3)] * (2 * n) + [(-2, 2), (-1, 1), (-0.15, 0.15)]
                  + [(-0.5, 0.5)] * k)
        res = minimize(nll, x0, method="L-BFGS-B", bounds=bounds,
                       options={"maxfun": 200_000, "maxiter": 2000, "ftol": 1e-8})
        # sonlanma-mesaji politikasi dahil tum denetim check_fit'te (O-05)
        check_fit(res, nll, x0, "Fikstur modeli", weight_total=w.sum(),
                  bounds=bounds)

        p = res.x
        self.attack = p[:n] - p[:n].mean()
        self.defense = p[n:2 * n] - p[n:2 * n].mean()
        self.mu, self.home_adv, self.rho = p[2 * n], p[2 * n + 1], p[2 * n + 2]
        self.beta = p[2 * n + 3:]
        return self

    def _rating(self, team: str) -> tuple[float, float, bool]:
        i = self.teams.get(team)
        if i is not None:
            return self.attack[i], self.defense[i], False
        return (float(np.quantile(self.attack, 0.15)),
                float(np.quantile(self.defense, 0.85)), True)

    def _lambdas(self, home: str, away: str) -> tuple[float, float]:
        att_h, def_h, _ = self._rating(home)
        att_a, def_a, _ = self._rating(away)
        xe = np.array(self.ctx.features(home, self._date, self.spec))
        xa = np.array(self.ctx.features(away, self._date, self.spec))
        lh = float(np.exp(self.mu + self.home_adv + att_h + def_a + xe @ self.beta))
        la = float(np.exp(self.mu + att_a + def_h + xa @ self.beta))
        return lh, la

    def score_matrix(self, home: str, away: str) -> np.ndarray:
        if self._date is None:
            raise RuntimeError("set_match_date() cagrilmadan tahmin uretilemez")
        lh, la = self._lambdas(home, away)
        goals = np.arange(MAX_GOALS + 1)
        ph = np.exp(goals * np.log(lh) - lh - gammaln(goals + 1))
        pa = np.exp(goals * np.log(la) - la - gammaln(goals + 1))
        grid = np.outer(ph, pa)
        gh, ga = np.meshgrid(goals, goals, indexing="ij")
        grid = grid * _tau(gh.astype(float), ga.astype(float),
                           np.full_like(grid, lh), np.full_like(grid, la), self.rho)
        return grid / grid.sum()

    def predict(self, home: str, away: str) -> dict:
        _, _, unk_h = self._rating(home)
        _, _, unk_a = self._rating(away)
        lh, la = self._lambdas(home, away)
        grid = self.score_matrix(home, away)
        goals = np.arange(MAX_GOALS + 1)
        gh, ga = np.meshgrid(goals, goals, indexing="ij")
        total = gh + ga
        return {
            "home": float(np.tril(grid, -1).sum()),
            "draw": float(np.trace(grid)),
            "away": float(np.triu(grid, 1).sum()),
            "over25": float(grid[total >= 3].sum()),
            "under25": float(grid[total <= 2].sum()),
            "btts": float(grid[1:, 1:].sum()),
            "lambda_home": lh,
            "lambda_away": la,
            "unknown": [t for t, u in ((home, unk_h), (away, unk_a)) if u],
        }
