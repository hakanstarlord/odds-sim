"""Kart modeli M — uretim ureticisi (2026-09-06, Hakan: "SP1/F1/P1'de M'yi
uretime tasi"; sinav cipa `cb9a198`, sonuc raporlar/kart_model_sinavi_2026-09-06.md).

Hedef: TOPLAM KART PUANI (sari 1 / kirmizi 2; piyasanin olcusu — Nesine
MTID 301). Tanim protokol par.4'un (raporlar/kart_model_sinavi_onkayit_
2026-09-06.md) birebir kopyasidir; sabitler ORADA dondurulmustur:

  mu = mu_L * e^{gamma_faz} * [ s_h*rec_ev*prov_dep + s_a*rec_dep*prov_ev ]
       * e^{beta (d - d_bar)}

  mu_L    hizli lig seviyesi (ustel agirlik, yari omur 150 gun), faz-arindirilmis
  gamma_f sezon fazi carpani (Agu-Eki / Kas-Mar / Nis-Tem)
  s_h     ev payi; rec/prov takimin ALDIGI / ALDIRDIGI kart orani (yari omur
          365 gun), yarim-bolme guvenilirliginden turetilen m ile 1'e buzulur
          (r <= 0,05 -> takim etkisi kapali)
  beta    denge kovaryati (d = |p_ev - p_dep|, 1X2 konsensusu); Poisson ML
  NB      saçilim k moment esleme (egitim kalintisi)

KALIBRASYON OLCEGI (ayri on-kayit, raporlar/kart_kalibrasyon_olcek_onkayit_
2026-09-06.md): sinavda M'nin ust ceyregi asiri guvenliydi; lig basina
gamma ∈ [0,3, 1] ile carpimsal sapma buzulur: mu' = base * (mu/base)^gamma.
KALIBRASYON_OLCEK sozlugu o sinavla dolar; eksik lig = 1,0 (buzulme yok).

SINIRLAR: bahis akisina YAPISAL KAPALI kalir (value._canonical_outcomes
'cards' dali yok, _tradeable False, settle tanimaz) — bu modul yalniz
predictions.cards satirlarini uretir (panel bilgisi). KART_M_LEAGUES
disindaki ligler cards.CardModel'de kalir (puan hedefiyle). Arastirma
kopyasi arastirma/kart_model_sinavi.py cipada DONMUSTUR; uretim referansi
bu dosyadir (tests/test_kart_model.py iki tanimi hizali tutar).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from scipy.stats import nbinom, pearsonr, poisson

from . import cards, zaman

# Uretimde M ile uretilen ligler (Hakan karari 2026-09-06; sinav GECER kumesi).
# P1 bugun panel evreninde DEGIL (fikstur/oran/veri yok) — lig eklenirse
# kendiliginden M ile uretilir.
KART_M_LEAGUES = ("SP1", "F1", "P1")

# Kart kolonu GOSTERILMEYEN ligler (2026-09-06, Hakan "onerilenleri uygula"):
# sinavda (cipa cb9a198) ne mevcut CardModel ne M lig ortalamasini gecemedi
# (N1: B1-B0 +0,0096, %90 araligi sifiri disliyor; T1 +0,0066 / D1 +0,0017
# nokta; M K1 hepsinde kaldi). "Eksik olcum yanlis olcumden iyidir":
# predict bu liglere kart satiri YAZMAZ ve YAKLASAN maclardaki eski
# satirlari siler (DELETE kapsami status='scheduled'; sonuclanmis macin
# eski ciktisi KANIT olarak defterde kalir). Gosterimi tasiyan muhafiz o
# silme DEGIL panel_api'nin kart blogudur (2026-09-07): uretici_adi
# 'gosterim-disi' ise blok BOS doner, panel "—" gosterir ve mac detayi
# gerekceyi soyler. D1'de zaten kart verisi yok.
KART_GOSTERIM_DISI = ("N1", "T1", "D1")

# --- DONDURULMUS SABITLER (on-kayit par.4) ---
YARI_OMUR_SEVIYE = 150.0
YARI_OMUR_TAKIM = 365.0
FAZ_MIN_AGIRLIK = 60.0
GUVENILIRLIK_TABANI = 0.05
BETA_SINIR = (-3.0, 1.0)
TAM_SEZON_MAC = 150
MIN_MATCHES = cards.MIN_MATCHES
LINES = cards.LINES

# Kalibrasyon olcegi gamma (lig -> [0.3, 1.0]); kalibrasyon sinavi doldurur.
KALIBRASYON_OLCEK: dict[str, float] = {}
OLCEK_SINIR = (0.3, 1.0)


def faz(ay: int) -> str:
    if ay in (8, 9, 10):
        return "erken"
    if ay in (11, 12, 1, 2, 3):
        return "orta"
    return "gec"


def uretici_adi(league: str) -> str:
    """Panel dürüstlük notu icin: bu ligin kart ureticisi hangisi?
    'gosterim-disi' = KART_GOSTERIM_DISI (satir yazilmaz, kolon bos)."""
    if league in KART_GOSTERIM_DISI:
        return "gosterim-disi"
    return "M1" if league in KART_M_LEAGUES else "CardModel"


def p_over(mu: float, k: float | None, line: float) -> float:
    mu = max(float(mu), 0.05)
    if k:
        return float(1 - nbinom.cdf(int(line), k, k / (k + mu)))
    return float(1 - poisson.cdf(int(line), mu))


class KartModelM:
    """Protokol par.4 — dondurulmus tanim (bkz. modul docstring'i)."""

    def __init__(self, olcek: float = 1.0) -> None:
        if not (OLCEK_SINIR[0] <= olcek <= OLCEK_SINIR[1]):
            raise ValueError(f"kalibrasyon olcegi sinir disi: {olcek}")
        self.olcek = float(olcek)
        self.mu_l = 1.0
        self.gamma: dict[str, float] = {}
        self.s_h = 0.5
        self.rec: dict[str, float] = {}
        self.prov: dict[str, float] = {}
        self.takimlar: set[str] = set()
        self.beta = 0.0
        self.d_bar = 0.0
        self.k: float | None = None
        self.r_rec = self.r_prov = float("nan")
        self.m_rec = self.m_prov = float("inf")
        self.n_egitim = 0

    @property
    def teams(self) -> set[str]:
        return self.takimlar

    @staticmethod
    def guvenilirlik(df: pd.DataFrame, tur: str) -> tuple[float, float]:
        """Yarim-bolme (tek/cift mac) guvenilirligi ve yarim basina mac —
        yalniz TAM sezonlarda (>= TAM_SEZON_MAC). Doner (r_ort, n_yarim)."""
        rler, nler = [], []
        for _, g in df.groupby("season"):
            if len(g) < TAM_SEZON_MAC:
                continue
            g = g.sort_values("match_date").reset_index(drop=True)
            yarim = np.arange(len(g)) % 2
            if tur == "rec":
                uzun = pd.concat([pd.DataFrame({"t": g["home_team"], "x": g["y_h"], "h": yarim}),
                                  pd.DataFrame({"t": g["away_team"], "x": g["y_a"], "h": yarim})])
            else:
                uzun = pd.concat([pd.DataFrame({"t": g["home_team"], "x": g["y_a"], "h": yarim}),
                                  pd.DataFrame({"t": g["away_team"], "x": g["y_h"], "h": yarim})])
            t = uzun.groupby(["t", "h"])["x"].agg(["mean", "count"]).unstack("h").dropna()
            if len(t) < 8:
                continue
            rler.append(pearsonr(t[("mean", 0)], t[("mean", 1)])[0])
            nler.append(float(t[("count", 0)].mean()))
        if not rler:
            return float("nan"), float("nan")
        return float(np.mean(rler)), float(np.mean(nler))

    def fit(self, df: pd.DataFrame, as_of=None, d_kolon: str = "d") -> "KartModelM":
        """df kolonlari: season, match_date (datetime), home_team, away_team,
        y_h, y_a (puan), d (denge; NaN olabilir)."""
        df = df.reset_index(drop=True)
        if as_of is None:
            as_of = df["match_date"].max()
        as_of = pd.Timestamp(as_of)
        self.n_egitim = len(df)
        self.takimlar = set(df["home_team"]) | set(df["away_team"])
        gun = (as_of - df["match_date"]).dt.days.clip(lower=0).to_numpy(dtype=float)
        w = 0.5 ** (gun / YARI_OMUR_SEVIYE)
        v = 0.5 ** (gun / YARI_OMUR_TAKIM)
        y = (df["y_h"] + df["y_a"]).to_numpy(dtype=float)
        yh = df["y_h"].to_numpy(dtype=float)
        ya = df["y_a"].to_numpy(dtype=float)
        fz = np.array([faz(m) for m in df["match_date"].dt.month])
        ort = float((w * y).sum() / w.sum())
        self.gamma = {}
        for f in ("erken", "orta", "gec"):
            msk = fz == f
            if w[msk].sum() >= FAZ_MIN_AGIRLIK and ort > 0:
                self.gamma[f] = float(np.log(((w[msk] * y[msk]).sum() / w[msk].sum()) / ort))
            else:
                self.gamma[f] = 0.0
        g = np.array([self.gamma[f] for f in fz])
        self.mu_l = float((w * y / np.exp(g)).sum() / w.sum())
        self.s_h = float((w * yh).sum() / max((w * y).sum(), 1e-9))
        takim_ort = float(y.mean() / 2) if len(y) else 1.0
        self.r_rec, n_rec = self.guvenilirlik(df, "rec")
        self.r_prov, n_prov = self.guvenilirlik(df, "prov")

        def m_hesap(r: float, n: float) -> float:
            if not np.isfinite(r) or r <= GUVENILIRLIK_TABANI:
                return float("inf")
            return float(n * (1 - r) / r * takim_ort)

        self.m_rec, self.m_prov = m_hesap(self.r_rec, n_rec), m_hesap(self.r_prov, n_prov)
        E_h = self.mu_l * np.exp(g) * self.s_h
        E_a = self.mu_l * np.exp(g) * (1 - self.s_h)
        rec_num: dict[str, float] = defaultdict(float)
        rec_den: dict[str, float] = defaultdict(float)
        prov_num: dict[str, float] = defaultdict(float)
        prov_den: dict[str, float] = defaultdict(float)
        for i, (h, a) in enumerate(zip(df["home_team"], df["away_team"])):
            rec_num[h] += v[i] * yh[i]
            rec_den[h] += v[i] * E_h[i]
            rec_num[a] += v[i] * ya[i]
            rec_den[a] += v[i] * E_a[i]
            prov_num[h] += v[i] * ya[i]
            prov_den[h] += v[i] * E_a[i]
            prov_num[a] += v[i] * yh[i]
            prov_den[a] += v[i] * E_h[i]
        self.rec = ({t: (rec_num[t] + self.m_rec) / (rec_den[t] + self.m_rec) for t in rec_num}
                    if np.isfinite(self.m_rec) else {})
        self.prov = ({t: (prov_num[t] + self.m_prov) / (prov_den[t] + self.m_prov) for t in prov_num}
                     if np.isfinite(self.m_prov) else {})
        d = df[d_kolon].to_numpy(dtype=float) if d_kolon in df.columns else np.full(len(df), np.nan)
        self.d_bar = float(np.nanmean(d)) if np.isfinite(d).any() else 0.0
        d = np.where(np.isnan(d), self.d_bar, d)
        mu0 = np.array([self._mu0(h, a, gi) for h, a, gi in zip(df["home_team"], df["away_team"], g)])

        def sapma(beta: float) -> float:
            mu = mu0 * np.exp(beta * (d - self.d_bar))
            return float((mu - y * np.log(mu)).sum())

        res = minimize_scalar(sapma, bounds=BETA_SINIR, method="bounded")
        self.beta = float(res.x)
        mu = mu0 * np.exp(self.beta * (d - self.d_bar))
        payda = float(((y - mu) ** 2 - mu).sum())
        self.k = float((mu ** 2).sum() / payda) if payda > 0 else None
        return self

    def _base(self, g: float) -> float:
        return float(self.mu_l * np.exp(g))

    def _mu0(self, h: str, a: str, g: float) -> float:
        return float(self._base(g) * (self.s_h * self.rec.get(h, 1.0) * self.prov.get(a, 1.0)
                                      + (1 - self.s_h) * self.rec.get(a, 1.0) * self.prov.get(h, 1.0)))

    def predict_total(self, home: str, away: str, d: float | None = None,
                      ay: int | None = None) -> dict[str, Any]:
        """cards.CardModel.predict_total ile AYNI cikti sozlesmesi
        (lambda_total, over/under cizgileri, unknown listesi) + 'mu_base'.
        Kalibrasyon olcegi: mu = base * (mu_ham/base)^olcek."""
        g = self.gamma.get(faz(ay), 0.0) if ay is not None else 0.0
        dd = self.d_bar if d is None or not np.isfinite(d) else float(d)
        base = self._base(g)
        mu_ham = self._mu0(home, away, g) * float(np.exp(self.beta * (dd - self.d_bar)))
        mu = base * (mu_ham / base) ** self.olcek
        out: dict[str, Any] = {
            "lambda_total": float(mu), "mu_base": base, "mu_ham": float(mu_ham),
            "unknown": [t for t in (home, away) if t not in self.takimlar],
        }
        for line in LINES:
            over = p_over(mu, self.k, line)
            out[f"over{line}"] = over
            out[f"under{line}"] = 1 - over
        return out


# ------------------------------------------------------------------ veri
def load_kart_verisi(conn, league: str) -> pd.DataFrame:
    """M'nin egitim cercevesi: cards.load_card_data(puan) + denge (d) kapanis
    1X2'den (pinnacle, yoksa avg; FD ikizinin 'closing' satirlari). Sezonu
    olmayan satir (settled ikizi) zaman.SEZON_BASLANGIC_AYI ile turetilir."""
    from .backtest import FOOTBALL_DATA_COVERED

    statuses = ("finished",) if league in FOOTBALL_DATA_COVERED else ("finished", "settled")
    df = pd.read_sql_query(
        f"""SELECT id, season, match_date, home_team, away_team,
                   (hy + 2 * hr) AS y_h, (ay + 2 * ar) AS y_a
            FROM matches WHERE league = ? AND hy IS NOT NULL AND ay IS NOT NULL
                  AND hr IS NOT NULL AND ar IS NOT NULL
                  AND status IN ({','.join('?' * len(statuses))})
            ORDER BY match_date""", conn, params=(league, *statuses))
    if df.empty:
        df["d"] = pd.Series(dtype=float)
        return df
    df["match_date"] = pd.to_datetime(df["match_date"].str[:10])
    bas = zaman.SEZON_BASLANGIC_AYI
    yil = df["match_date"].dt.year.where(df["match_date"].dt.month >= bas,
                                        df["match_date"].dt.year - 1)
    turetilen = (yil % 100).astype(int).map("{:02d}".format) + ((yil + 1) % 100).astype(int).map("{:02d}".format)
    df["season"] = df["season"].fillna(turetilen)
    oran = pd.read_sql_query(
        """SELECT o.match_id, o.bookmaker, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.market = '1x2' AND o.bookmaker IN ('pinnacle', 'avg')""",
        conn, params=(league,))
    df["d"] = np.nan
    if not oran.empty:
        oran["oncelik"] = (oran["bookmaker"] == "pinnacle").astype(int)
        oran = (oran.sort_values("oncelik", ascending=False)
                    .drop_duplicates(["match_id", "outcome"]))
        w = oran.pivot(index="match_id", columns="outcome", values="price")
        if all(k in w.columns for k in ("H", "D", "A")):
            inv = 1 / w[["H", "D", "A"]]
            p = inv.div(inv.sum(axis=1), axis=0)
            dd = (p["H"] - p["A"]).abs().rename("d")
            df = df.drop(columns="d").merge(dd, left_on="id", right_index=True, how="left")
    return df.reset_index(drop=True)


def denge_yaklasan(conn, match_id: int) -> float | None:
    """Yaklasan macin dengesi: son cekimin 1X2 satirlarindan (closing haric)
    buro basina normalize edilmis olasilik; pinnacle varsa o, yoksa burolarin
    ortalamasi. Tam kume (H/D/A) yoksa None (-> model d_bar kullanir)."""
    rows = pd.read_sql_query(
        """SELECT bookmaker, outcome, price, fetched_at FROM odds
           WHERE match_id = ? AND market = '1x2' AND fetched_at != 'closing'""",
        conn, params=(int(match_id),))
    if rows.empty:
        return None
    son = rows["fetched_at"].max()
    rows = rows[rows["fetched_at"] == son]
    adaylar = []
    for buro, g in rows.groupby("bookmaker"):
        g = g.drop_duplicates("outcome").set_index("outcome")
        if not {"H", "D", "A"} <= set(g.index):
            continue
        inv = 1 / g.loc[["H", "D", "A"], "price"].to_numpy(dtype=float)
        p = inv / inv.sum()
        adaylar.append((buro, abs(float(p[0] - p[2]))))
    if not adaylar:
        return None
    pin = [d for b, d in adaylar if b == "pinnacle"]
    return pin[0] if pin else float(np.mean([d for _, d in adaylar]))
