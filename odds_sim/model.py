"""Dixon-Coles gol modeli.

Her takima hucum ve savunma gucu atar, ev sahibi avantajini ve dusuk skorlu
maclardaki bagimliligi (rho duzeltmesi) hesaba katar. Eski maclar ustel olarak
daha az agirlik alir (xi parametresi, gun basina).

Referans: Dixon & Coles (1997), "Modelling Association Football Scores and
Inefficiencies in the Football Betting Market".
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import gammaln

MAX_GOALS = 10  # skor matrisinde takim basina ust sinir

DEFAULT_XI = 0.001
# tune-xi komutunun backtest log-loss'una gore sectigi lig bazli degerler
# (ilk tarama 2026-07). Listede olmayan ligler DEFAULT_XI kullanir.
# 2026-07-31'den beri degisiklik tune-xi'nin O-05 kalite kapisindan gecmek
# zorundadir (backtest.xi_gate: secim/dogrulama dilimi + δ=0.0005 +
# gun-kumeli bootstrap; esitlikte yerlesik kalir) — kapisiz `min()` ile
# yeniden yazilamaz. CLI izgara/retrain varsayimlari cli.py'dedir; bu
# yorumda tekrarlanmaz (eski kopya kaymisti: 42 gun deniyordu, CLI 28).
LEAGUE_XI: dict[str, float] = {
    "E0": 0.002, "D1": 0.002, "SP1": 0.001, "I1": 0.002, "F1": 0.002,
    "T1": 0.002, "N1": 0.0005, "P1": 0.002, "B1": 0.0005, "G1": 0.002,
}


def get_xi(league: str) -> float:
    return LEAGUE_XI.get(league, DEFAULT_XI)


# xG harmaninin CANLI agirligi (cift sinav 2026-07-25,
# raporlar/cift_sinav_xg_harman_2026-07-25.md; Hakan onayi ayni gun):
# a=0.5 iki ayagi da gecti — en dar bootstrap araligi, en yuksek akis hacmi,
# kalibrasyonda esit-en-iyi. Degistirmek yeni cift sinav gerektirir.
LIVE_XG_ALPHA = 0.5


def label_for(xi: float) -> str:
    """Verilen xi icin canli model etiketi (A + xG Model B ensemble'i).

    Harman agirligi etikete gomulu: kanit defterinde hangi tahminin hangi
    modelden geldigi geriye donuk okunabilir; agirlik degisirse etiket de
    degisir ve eski tahminlerle karismaz."""
    return f"dixon-coles-xi{xi}+xgb-a{LIVE_XG_ALPHA:g}"


def model_name(league: str) -> str:
    """predictions tablosundaki model etiketi — ligin ayarli xi'sinden turetilir.
    Tahmin ureten (predict) ve tuketen (value, monitor, panel) taraflar ayni
    adi buradan almali; sabit yazilmis ad, lig bazli xi ile uyumsuz kalir."""
    return label_for(get_xi(league))


# Kabul edilen "basarisiz" sonlanma mesajlari — POLITIKA TEK YERDE (O-05
# kapanisi, 2026-07-31; dort fit noktasi ayni ROUNDING istisnasini
# kopyaliyordu). L-BFGS-B'nin ROUNDING'i pratikte kullanilabilir cozumle
# biter; kabul yine de check_fit'in denetimlerine tabidir.
ACCEPTED_FAIL_MESSAGES = ("ROUNDING",)

# Normalize gradyan-normu tavani (O-05): ||res.jac||_inf / agirlik_toplami.
# nll agirlikli TOPLAM oldugundan ham norm n ve agirliklarla buyur;
# normalize norm olcek bagimsizdir. Tavan KOR degil, gercek fit
# dagilimindan kalibre edildi (arastirma/o05_jac_kalibrasyon.py,
# 2026-07-31: 10 lig x 4 zaman kesiti = 40 gol fiti; medyan 0.000069,
# p90 0.0003, max 0.0129 — G1 erken-donem kucuk orneklemi). Tavan =
# max'in ~12 kati, medyanin ~2000 kati: gercek patolojiyi (yakinsamamis/
# duz yuzey) yakalar, zor-ama-mesru fiti kirmaz.
MAX_GRAD_NORM = 0.15


def check_fit(res, nll, x0, etiket: str, weight_total=None,
              require_improvement: bool = True, bounds=None) -> None:
    """Optimizasyon cikisinin saglamlik denetimi (kod inceleme O-05).

    1) Sonlanma mesaji politikasi: basarisiz cikislardan yalniz
       ACCEPTED_FAIL_MESSAGES kabul edilir (eskiden her cagiran kendi
       kopyasini tasiyordu).
    2) Parametreler ve objective sonlu olmali.
    3) Objective baslangictan KESIN iyilesmis olmali; tolerans probleme
       OLCEKLIDIR: 1e-9 * max(1, |nll(x0)|) — sabit 1e-9, binlerce nat'lik
       objective'lerde anlamsiz kucuktu. require_improvement=False yalniz
       x0'in kendisinin mesru cozum oldugu fitler icindir (or. HTFT beta=0
       = durum etkisi yok — orada esitlik patoloji DEGILDIR).
    4) weight_total verilirse normalize gradyan normu MAX_GRAD_NORM'u
       asamaz (kalibrasyonlu tavan; res.jac yoksa denetim atlanir).
       bounds verilirse norm PROJEKTE gradyandan alinir: L-BFGS-B
       yakinsamayi projekte gradyanla tanimlar — sinira yapismis
       parametrede DISARI iten ham bilesen mesru kisitli cozumde de buyuk
       kalir (olculdu: G1 rho=-0.15 sinirinda, |jac| argmax bizzat rho;
       inceleme bulgusu) ve normdan dislanir.
    Kabul edilen basarisiz-mesajli cikislar gorunur loglanir (sessiz
    normallesme olmasin)."""
    msg = str(getattr(res, "message", ""))
    if not getattr(res, "success", True) and not any(
            k in msg.upper() for k in ACCEPTED_FAIL_MESSAGES):
        raise RuntimeError(f"{etiket}: optimizasyon basarisiz: {msg}")
    if not (np.isfinite(res.x).all() and np.isfinite(res.fun)):
        raise RuntimeError(f"{etiket}: cozumde sonlu olmayan deger "
                           f"(mesaj: {msg})")
    nll0 = float(nll(x0))
    tol = 1e-9 * max(1.0, abs(nll0))
    if require_improvement and not res.fun < nll0 - tol:
        raise RuntimeError(f"{etiket}: objective baslangictan iyilesmedi — "
                           f"optimizasyon guvenilmez (mesaj: {msg})")
    jac = getattr(res, "jac", None)
    if weight_total is not None and jac is not None:
        j = np.abs(np.asarray(jac, dtype=float))
        if bounds is not None:
            x = np.asarray(res.x, dtype=float)
            g = np.asarray(jac, dtype=float)
            for i, (lo, hi) in enumerate(bounds):
                # alt sinirda asagi iten / ust sinirda yukari iten bilesen
                # projekte gradyanda sifirdir (adim yonu -g fizibil degil)
                if lo is not None and x[i] - lo <= 1e-10 and g[i] > 0:
                    j[i] = 0.0
                if hi is not None and hi - x[i] <= 1e-10 and g[i] < 0:
                    j[i] = 0.0
        norm = float(j.max()) / float(weight_total)
        if norm > MAX_GRAD_NORM:
            raise RuntimeError(
                f"{etiket}: normalize (projekte) gradyan normu buyuk "
                f"({norm:.4f} > {MAX_GRAD_NORM}) — fit yakinsamamis "
                f"(mesaj: {msg})")
    if not getattr(res, "success", True):
        print(f"  {etiket}: optimizer mesaji '{msg}' "
              f"(nit={getattr(res, 'nit', '?')}) — cozum denetimden gecti")


def _tau(hg, ag, lh, la, rho):
    """Dixon-Coles dusuk skor duzeltme carpani (0-0, 1-0, 0-1, 1-1)."""
    tau = np.ones_like(lh)
    m = (hg == 0) & (ag == 0)
    tau = np.where(m, 1 - lh * la * rho, tau)
    m = (hg == 0) & (ag == 1)
    tau = np.where(m, 1 + lh * rho, tau)
    m = (hg == 1) & (ag == 0)
    tau = np.where(m, 1 + la * rho, tau)
    m = (hg == 1) & (ag == 1)
    tau = np.where(m, 1 - rho, tau)
    return np.clip(tau, 1e-10, None)


class DixonColes:
    """xi: gunluk zaman agirligi (0.001 -> yarilanma suresi ~2 yil)."""

    def __init__(self, xi: float = 0.001):
        self.xi = xi
        self.teams: dict[str, int] = {}
        # H4 anotasyonlari: bu alanlar fit() ile dolar (np.ndarray /
        # float). Anotasyonsuz halde mypy tipi None sanip fit SONRASI her
        # kullanimi hata sayiyordu. Any, "cagrilmadan once fit() sart"
        # sozlesmesinin bugunku dogru ifadesi; gercek daraltma (Optional +
        # narrowing) modelin yasam dongusunu degistirir, AYRI is.
        self.attack: Any = None   # merkezi (ortalama 0); yuksek = iyi hucum
        self.defense: Any = None  # merkezi; yuksek = KOTU savunma (cok gol yer)
        self.mu: Any = None
        self.home_adv: Any = None
        self.rho: Any = None
        # Onsel protokolu (raporlar/onsel_protokol_2026-08-08.md) SINAV yolu:
        # fit(prior=...) doldurur; None = mevcut davranis birebir.
        self.prior_info: dict | None = None

    def fit(self, df: pd.DataFrame, as_of=None,
            prior: dict | None = None) -> "DixonColes":
        """df kolonlari: home_team, away_team, fthg, ftag, match_date (datetime).

        prior verilirse (SINAV yolu, varsayilan None = canli davranis):
        iki gecisli MAP buzulmesi. Sozluk alanlari:
          kappa        ceza gucu ("esdeger mac" olceginde)
          n_prior      ince-veri esigi (ham mac sayisi, cercevede)
          anchor_teams capa yuzdelik dagiliminin referans kumesi (ust lig
                       takimlari; None = tum yerlesikler). M2 olcumu
                       (2026-08-08): yeni gelenler UST LIG iceindeki
                       q15/q85'e yakinsar, havuz (feeder dahil) q15/q85
                       feeder derinligine ceker — referans kumesi meselenin
                       kendisidir.
        1. gecis onselsiz mevcut fit; capalar onun yerlesik (n >= n_prior)
        dagilimindan sabitlenir. 2. gecis yalniz ince takimlara ceza ekler;
        ince takim yoksa hic kosulmaz (1. gecisle birebir aynilik testli).
        """
        team_list = sorted(set(df["home_team"]) | set(df["away_team"]))
        self.teams = {t: i for i, t in enumerate(team_list)}
        n = len(team_list)

        h = df["home_team"].map(self.teams).to_numpy()
        a = df["away_team"].map(self.teams).to_numpy()
        hg = df["fthg"].to_numpy(dtype=float)
        ag = df["ftag"].to_numpy(dtype=float)
        as_of = as_of or df["match_date"].max()
        days = (as_of - df["match_date"]).dt.days.to_numpy(dtype=float)
        w = np.exp(-self.xi * np.clip(days, 0, None))

        # parametreler: attack(n), defense(n), mu, home_adv, rho
        x0 = np.zeros(2 * n + 3)
        x0[2 * n] = 0.1   # mu
        x0[2 * n + 1] = 0.25  # home_adv

        def nll(params):
            att = params[:n] - params[:n].mean()
            deff = params[n:2 * n] - params[n:2 * n].mean()
            mu, home_adv, rho = params[2 * n], params[2 * n + 1], params[2 * n + 2]
            lh = np.exp(mu + home_adv + att[h] + deff[a])
            la = np.exp(mu + att[a] + deff[h])
            ll = (hg * np.log(lh) - lh - gammaln(hg + 1)
                  + ag * np.log(la) - la - gammaln(ag + 1)
                  + np.log(_tau(hg, ag, lh, la, rho)))
            return -(w * ll).sum()

        bounds = ([(-3, 3)] * (2 * n) + [(-2, 2), (-1, 1), (-0.15, 0.15)])
        # sayisal gradyanla cok parametreli fitlerde varsayilan 15k degerlendirme
        # yetmeyebiliyor (az macli takimlar yuzeyi duzlestiriyor); butce genis tutulur
        res = minimize(nll, x0, method="L-BFGS-B", bounds=bounds,
                       options={"maxfun": 200_000, "maxiter": 2000, "ftol": 1e-8})
        # sonlanma-mesaji politikasi dahil tum denetim check_fit'te (O-05)
        check_fit(res, nll, x0, "Gol modeli", weight_total=w.sum(),
                  bounds=bounds)

        p = res.x
        self.attack = p[:n] - p[:n].mean()
        self.defense = p[n:2 * n] - p[n:2 * n].mean()
        self.mu, self.home_adv, self.rho = p[2 * n], p[2 * n + 1], p[2 * n + 2]

        if prior is not None:
            self._fit_prior_pass(df, prior, res.x, nll, w, bounds,
                                 h, a, hg, ag, n)
        return self

    def _fit_prior_pass(self, df, prior, x1, nll, w, bounds,
                        h, a, hg, ag, n) -> None:
        """2. gecis: ince takimlari 1. gecis capalarina buzen cezali fit."""
        kappa = float(prior["kappa"])
        n_prior = int(prior["n_prior"])
        # qa/qd yalniz PLASEBO kolu icindir (q50/q50) — aday spesifikasyon
        # (0.15, 0.85) sabittir, protokol degistirmeden oynanmaz
        qa = float(prior.get("qa", 0.15))
        qd = float(prior.get("qd", 0.85))
        sayim = pd.concat([df["home_team"], df["away_team"]]).value_counts()
        yerlesik = [t for t, i in self.teams.items()
                    if int(sayim.get(t, 0)) >= n_prior]
        ince = [i for t, i in self.teams.items()
                if int(sayim.get(t, 0)) < n_prior]
        ref = yerlesik
        anchor_teams = prior.get("anchor_teams")
        if anchor_teams is not None:
            ref = [t for t in yerlesik if t in anchor_teams]
        if not ref:            # dejenere cerceve: tum takimlar ince/kapsam disi
            ref = list(self.teams)
        att0 = float(np.quantile([self.attack[self.teams[t]] for t in ref], qa))
        def0 = float(np.quantile([self.defense[self.teams[t]] for t in ref], qd))
        self.prior_info = {"att0": att0, "def0": def0, "kappa": kappa,
                           "n_prior": n_prior, "ince": len(ince)}
        if not ince:
            return             # ceza bos: 1. gecis cozumu aynen gecerli
        ince_idx = np.array(ince, dtype=int)

        def nll2(params):
            att = params[:n] - params[:n].mean()
            deff = params[n:2 * n] - params[n:2 * n].mean()
            ceza = 0.5 * kappa * (
                ((att[ince_idx] - att0) ** 2).sum()
                + ((deff[ince_idx] - def0) ** 2).sum())
            return nll(params) + ceza

        res2 = minimize(nll2, x1, method="L-BFGS-B", bounds=bounds,
                        options={"maxfun": 200_000, "maxiter": 2000,
                                 "ftol": 1e-8})
        # x0 = 1. gecis cozumu MESRU baslangictir; ince ratingler zaten
        # capadaysa iyilesme sifir olabilir (HTFT beta=0 emsali)
        check_fit(res2, nll2, x1, "Gol modeli (onsel 2. gecis)",
                  weight_total=w.sum(), require_improvement=False,
                  bounds=bounds)
        p = res2.x
        self.attack = p[:n] - p[:n].mean()
        self.defense = p[n:2 * n] - p[n:2 * n].mean()
        self.mu, self.home_adv, self.rho = p[2 * n], p[2 * n + 1], p[2 * n + 2]

    def _rating(self, team: str) -> tuple[float, float, bool]:
        """(hucum, savunma, taninmiyor_mu). Veride olmayan takima (yeni cikan)
        lig sonu seviyesinde temkinli bir varsayilan atanir; onselli fitte
        varsayilan, capanin kendisidir (ayni referans kumesi duzeltmesiyle)."""
        i = self.teams.get(team)
        if i is not None:
            return self.attack[i], self.defense[i], False
        if self.prior_info is not None:
            return self.prior_info["att0"], self.prior_info["def0"], True
        return (float(np.quantile(self.attack, 0.15)),
                float(np.quantile(self.defense, 0.85)), True)

    def score_matrix(self, home: str, away: str) -> np.ndarray:
        """Normalize skor olasilik matrisi; [i, j] = P(ev i gol, deplasman j gol)."""
        att_h, def_h, _ = self._rating(home)
        att_a, def_a, _ = self._rating(away)
        lh = np.exp(self.mu + self.home_adv + att_h + def_a)
        la = np.exp(self.mu + att_a + def_h)

        goals = np.arange(MAX_GOALS + 1)
        ph = np.exp(goals * np.log(lh) - lh - gammaln(goals + 1))
        pa = np.exp(goals * np.log(la) - la - gammaln(goals + 1))
        grid = np.outer(ph, pa)
        # rho duzeltmesi (yalnizca 0-0, 0-1, 1-0, 1-1 hucreleri)
        gh, ga = np.meshgrid(goals, goals, indexing="ij")
        grid = grid * _tau(gh.astype(float), ga.astype(float),
                           np.full_like(grid, lh), np.full_like(grid, la), self.rho)
        return grid / grid.sum()

    def predict(self, home: str, away: str) -> dict:
        """Skor matrisinden turetilen olasiliklar. 'unknown' listesi, verisi
        olmadigi icin varsayilan guc atanan takimlari icerir."""
        att_h, def_h, unk_h = self._rating(home)
        att_a, def_a, unk_a = self._rating(away)
        lh = np.exp(self.mu + self.home_adv + att_h + def_a)
        la = np.exp(self.mu + att_a + def_h)

        grid = self.score_matrix(home, away)
        goals = np.arange(MAX_GOALS + 1)
        gh, ga = np.meshgrid(goals, goals, indexing="ij")
        total = gh + ga
        return {
            "home": float(np.tril(grid, -1).sum()),   # gh > ga
            "draw": float(np.trace(grid)),
            "away": float(np.triu(grid, 1).sum()),    # ga > gh
            "over25": float(grid[total >= 3].sum()),
            "under25": float(grid[total <= 2].sum()),
            "btts": float(grid[1:, 1:].sum()),
            "lambda_home": float(lh),
            "lambda_away": float(la),
            "unknown": [t for t, u in ((home, unk_h), (away, unk_a)) if u],
        }
