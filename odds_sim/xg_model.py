"""xG destekli Model B ve A+B olasilik harmani (yol haritasi #2).

MIMARI (6. hakem turu karari): ENSEMBLE — Model A (salt gol, model.DixonColes)
+ Model B (bu modul) OLASILIK duzeyinde harmanlanir:
grid = (1-w) * grid_A + w * grid_B. xG'si olmayan mac/donemde w kendiliginden
0'a duser (graceful degradation): B iki takimi da tanimiyorsa veya egitim
penceresinde xG'li mac sayisi esigin altindaysa harman devre disi. xG'yi
Model A'nin gol gecmisine "gerceklesen golmus gibi" karistirma YOK.

Kaynak bazli olcek standardizasyonu: Understat ile API-Football xG olcekleri
ayni sayilamaz (FootyStats dersi: kaynak heterojenligi olculmeden
karistirilmaz). Egitim penceresinde kaynak basina carpan =
(o kaynakli maclarin toplam golu) / (ayni maclarin toplam xG'si); xG ratinglere
bu carpanla girer — olcek gol evrenine baglanir ve fitler lig basina
kosuldugundan carpan fiilen kaynak x lig duzeyindedir.

Model B fiti: surekli xG hedefiyle quasi-Poisson skoru
(y*log(lambda) - lambda; y surekli oldugundan gammaln(y+1) parametreden
bagimsizdir ve objective'e katilmaz). Dixon-Coles tau/rho duzeltmesi YOK:
dusuk-skor hucre duzeltmesi kesikli gol ciftleri icin tanimlidir, surekli
xG'de karsiligi yoktur. B'nin skor matrisi bagimsiz Poisson'dur; harmanda
A'nin rho'lu matrisi bu duzeltmeyi tasir.

Harman alfasi TEK GLOBALDIR; lig/zaman bazli optimizasyon ancak cift sinav
cercevesinde denenir (lig bazli piyasa-blend a'sinin ROI reddi emsal).
BU MODUL CANLI AKISTA KULLANILMAZ — once rolling backtest CIFT SINAVI
(kalibrasyon VE kapili ROI); kapi gecilmeden predict/value yoluna baglanmaz.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import gammaln

from .model import MAX_GOALS, check_fit

# Model B'nin egitilebilmesi icin asgari xG'li mac (predict.predict_league'in
# Model A icin kullandigi 200 mac esigiyle ayni ruh: azindan iki yarim sezon)
MIN_XG_MATCHES = 200


def source_scales(df: pd.DataFrame) -> dict[str, float]:
    """Kaynak basina olcek carpani: toplam gol / toplam xG (egitim penceresi).

    Yalniz xg_h/xg_a/xg_source dolu satirlar sayilir. Toplami ~0 olan
    patolojik kaynak carpan 1 varsayilmaz, DISLANIR (o kaynakli satirlar
    egitime girmez)."""
    scales: dict[str, float] = {}
    ok = df.dropna(subset=["xg_h", "xg_a", "xg_source"])
    for src, grp in ok.groupby("xg_source"):
        gol = float(grp["fthg"].sum() + grp["ftag"].sum())
        xg = float(grp["xg_h"].sum() + grp["xg_a"].sum())
        if xg > 1e-9 and gol > 0:
            scales[src] = gol / xg
    return scales


def xg_training_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, float]]:
    """xG'li satirlari kaynak-standardize hedef kolonlariyla (yh/ya) dondurur."""
    scales = source_scales(df)
    ok = df.dropna(subset=["xg_h", "xg_a", "xg_source"]).copy()
    ok = ok[ok["xg_source"].isin(scales)]
    factor = ok["xg_source"].map(scales).astype(float)
    ok["yh"] = ok["xg_h"].astype(float) * factor
    ok["ya"] = ok["xg_a"].astype(float) * factor
    return ok, scales


class XgDixonColes:
    """Model B: standardize xG uzerinde quasi-Poisson rating fiti.

    model.DixonColes ile ayni parametre yapisi (attack/defense/mu/home_adv,
    xi gunluk zaman agirligi) ama tau/rho yok."""

    def __init__(self, xi: float = 0.001):
        self.xi = xi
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
        self.scales: dict[str, float] = {}

    def fit(self, df: pd.DataFrame, as_of=None) -> "XgDixonColes":
        """df: xg_training_frame ciktisi (yh/ya kolonlu)."""
        team_list = sorted(set(df["home_team"]) | set(df["away_team"]))
        self.teams = {t: i for i, t in enumerate(team_list)}
        n = len(team_list)

        h = df["home_team"].map(self.teams).to_numpy()
        a = df["away_team"].map(self.teams).to_numpy()
        yh = df["yh"].to_numpy(dtype=float)
        ya = df["ya"].to_numpy(dtype=float)
        as_of = as_of or df["match_date"].max()
        days = (as_of - df["match_date"]).dt.days.to_numpy(dtype=float)
        w = np.exp(-self.xi * np.clip(days, 0, None))

        x0 = np.zeros(2 * n + 2)
        x0[2 * n] = 0.1
        x0[2 * n + 1] = 0.25

        def nll(params):
            att = params[:n] - params[:n].mean()
            deff = params[n:2 * n] - params[n:2 * n].mean()
            mu, home_adv = params[2 * n], params[2 * n + 1]
            lh = np.exp(mu + home_adv + att[h] + deff[a])
            la = np.exp(mu + att[a] + deff[h])
            ll = yh * np.log(lh) - lh + ya * np.log(la) - la
            return -(w * ll).sum()

        bounds = [(-3, 3)] * (2 * n) + [(-2, 2), (-1, 1)]
        res = minimize(nll, x0, method="L-BFGS-B", bounds=bounds,
                       options={"maxfun": 200_000, "maxiter": 2000, "ftol": 1e-8})
        # sonlanma-mesaji politikasi dahil tum denetim check_fit'te (O-05)
        check_fit(res, nll, x0, "xG modeli", weight_total=w.sum(),
                  bounds=bounds)

        p = res.x
        self.attack = p[:n] - p[:n].mean()
        self.defense = p[n:2 * n] - p[n:2 * n].mean()
        self.mu, self.home_adv = p[2 * n], p[2 * n + 1]
        return self

    def lambdas(self, home: str, away: str) -> tuple[float, float]:
        i, j = self.teams[home], self.teams[away]
        lh = float(np.exp(self.mu + self.home_adv + self.attack[i] + self.defense[j]))
        la = float(np.exp(self.mu + self.attack[j] + self.defense[i]))
        return lh, la

    def score_matrix(self, home: str, away: str) -> np.ndarray:
        """Bagimsiz Poisson skor matrisi (tau/rho yok — modul docstring'i)."""
        lh, la = self.lambdas(home, away)
        goals = np.arange(MAX_GOALS + 1)
        ph = np.exp(goals * np.log(lh) - lh - gammaln(goals + 1))
        pa = np.exp(goals * np.log(la) - la - gammaln(goals + 1))
        grid = np.outer(ph, pa)
        return grid / grid.sum()


def grid_probs(grid: np.ndarray) -> dict:
    """Skor matrisinden turetilen temel olasiliklar (A, B ve harman icin ortak)."""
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
    }


def fit_model_b(train: pd.DataFrame, xi: float, as_of=None) -> XgDixonColes | None:
    """Egitim penceresinden Model B; xG'li mac < MIN_XG_MATCHES ise None.

    None, harman katmaninda w=0 demektir (graceful degradation)."""
    ok, scales = xg_training_frame(train)
    if len(ok) < MIN_XG_MATCHES:
        return None
    m = XgDixonColes(xi=xi).fit(ok, as_of=as_of)
    m.scales = scales
    return m


class Ensemble:
    """A + B skor matrisi harmani; tum olasiliklar harman matristen turetilir.

    w_eff mac basina belirlenir: B yoksa veya iki takimdan birini tanimiyorsa
    0, aksi halde alpha. cikti sozlugu model.DixonColes.predict ile ayni
    anahtarlari verir + 'w' (kullanilan agirlik; sinav analizinde harmanli
    mac payini olcmek icin)."""

    def __init__(self, model_a, model_b, alpha: float):
        if not 0.0 <= alpha <= 1.0:
            raise ValueError(f"alpha 0-1 araliginda olmali: {alpha}")
        self.a = model_a
        self.b = model_b
        self.alpha = alpha

    # ---- Gosterim/uyumluluk delegasyonlari (panel Takim Gucleri + detay) ----
    # Bunlar HARMAN ratingi DEGILDIR: A bileseninin gol-model parametreleridir.
    # Panelin rating gorunumu gol modelini anlatir; B'nin xG ratingleri ayri
    # dunyadir ve gosterime bilerek karistirilmaz.
    @property
    def teams(self):
        return self.a.teams

    @property
    def attack(self):
        return self.a.attack

    @property
    def defense(self):
        return self.a.defense

    @property
    def mu(self):
        return self.a.mu

    @property
    def home_adv(self):
        return self.a.home_adv

    def effective_alpha(self, home: str, away: str) -> float:
        if self.b is None:
            return 0.0
        if home not in self.b.teams or away not in self.b.teams:
            return 0.0
        return self.alpha

    def score_matrix(self, home: str, away: str) -> np.ndarray:
        w = self.effective_alpha(home, away)
        grid = self.a.score_matrix(home, away)
        if w > 0:
            grid = (1 - w) * grid + w * self.b.score_matrix(home, away)
        return grid

    def predict(self, home: str, away: str) -> dict:
        """Harman olasiliklari + VERI SOYU: bilesen olasiliklari da doner
        (p_a her zaman, p_b yalniz w>0'da) — kayit katmani bunlari saklar ki
        gecmis karar yalniz kayittan yeniden kurulabilsin (inceleme P1)."""
        w = self.effective_alpha(home, away)
        pa_ = self.a.predict(home, away)  # lambda_A + unknown listesi icin
        grid_a = self.a.score_matrix(home, away)
        probs_a = grid_probs(grid_a)
        grid = grid_a
        probs_b = None
        lh, la = pa_["lambda_home"], pa_["lambda_away"]
        if w > 0:
            grid_b = self.b.score_matrix(home, away)
            probs_b = grid_probs(grid_b)
            grid = (1 - w) * grid_a + w * grid_b
            blh, bla = self.b.lambdas(home, away)
            # karisimin beklenen degeri bilesen beklentilerinin dogrusal harmani
            lh = (1 - w) * lh + w * blh
            la = (1 - w) * la + w * bla
        out = grid_probs(grid)
        out.update({
            "lambda_home": float(lh),
            "lambda_away": float(la),
            "unknown": pa_["unknown"],
            "w": w,
            "p_a": probs_a,
            "p_b": probs_b,
        })
        return out
