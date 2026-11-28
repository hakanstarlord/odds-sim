"""Kart modeli sinavi — ON-KAYITLI (2026-09-06, Hakan: "sinavi yaz ve kos").

Protokol: raporlar/kart_model_sinavi_onkayit_2026-09-06.md (bu betikle AYNI
commit'te; cipa = o commit). Soru: kart matematigi arastirmasinin isaret
ettigi bilesenlerle kurulan model (M) hangi liglerde hindsight'siz lig
ortalamasini (B0) VE mevcut ureticiyi (B1 = cards.CardModel, ayni hedef)
ileriye donuk kesitte anlamli bicimde gecer?

KOLLAR (her lig icin AYNI test maclari, AYNI egitim kesimleri):
  B0  lig ortalamasi (CardModel'in xi agirligi) + NB moment    [hindsight yok]
  B1  cards.CardModel(xi) — uretimdeki fit/predict yolu, puan hedefi
  M   sinanan model (protokol par.4): hizli lig seviyesi (yari omur 150 g)
      + sezon fazi + ev/dep payi + buzulmus takim aldigi/aldirdigi (yari
      omur 365 g; buzulme yarim-bolme guvenilirliginden) + denge kovaryati
      (|p_ev - p_dep|, kapanis 1X2) + NB (moment)
  P   plasebo: M, denge kovaryati tohumlu PERMUTASYONLA (atif kontrolu)

KARAR (lig basina, puan hedefi): K1 Delta(M-B0) ust95<0 ve ort<=-delta;
K2 Delta(M-B1) ust95<0 ve ort<=-delta; GECER = K1 ve K2; K3 (M-P) bilgi/serh.
Test maci < 200 -> VERI-YETERSIZ (hukum yok). Havuz karari YOK.

IKI MOD: --evren-kontrol yalniz sayac (fit/metrik yok); varsayilan tam sinav.
Salt okur; yalniz kanit CSV'si yazar. Kosum (repo kokunden):
  PYTHONIOENCODING=utf-8 python arastirma/kart_model_sinavi.py --db data/ikinci_lig.db
  PYTHONIOENCODING=utf-8 python arastirma/kart_model_sinavi.py --db <canli_kopya> --ligler T1 B1
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar
from scipy.stats import nbinom, pearsonr, poisson

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

from arastirma import ileri_donem_sinavi as ileri  # noqa: E402
from odds_sim import cards  # noqa: E402
from odds_sim.model import get_xi  # noqa: E402

PROTOKOL = "raporlar/kart_model_sinavi_onkayit_2026-09-06.md"
VARSAYILAN_DB = "data/ikinci_lig.db"
VARSAYILAN_KANIT = "data/kart_model_sinavi_2026-09-06.csv"
LIGLER_IZOLE = ("E0", "D1", "SP1", "I1", "F1", "N1", "P1")
LIGLER_CANLI = ("T1", "B1")

# --- ON-KAYITLI SABITLER (protokol par.4-5) — delta DONMUS emsalden okunur --
DELTA_CAL = ileri.DELTA_CAL      # 0.0005 (ileri donem protokolu 2026-07-25)
GUVEN = ileri.GUVEN              # tek yonlu 0.95
BOOT_N = ileri.BOOT_N            # 10_000
TOHUM = 20260906                 # cipa tarihi; kosumdan ONCE sabit
RETRAIN_DAYS = 28
YARI_OMUR_SEVIYE = 150.0         # gun — lig seviyesi
YARI_OMUR_TAKIM = 365.0          # gun — takim etkileri
FAZ_MIN_AGIRLIK = 60.0           # faz carpani icin asgari agirlikli mac
GUVENILIRLIK_TABANI = 0.05       # r <= taban -> takim etkisi KAPALI (m = inf)
BETA_SINIR = (-3.0, 1.0)         # denge katsayisi siniri
MIN_TEST_MAC = 200               # altinda VERI-YETERSIZ
TAM_SEZON_MAC = 150              # guvenilirlik hesabina giren sezonun asgari maci
LINES = cards.LINES
KOLLAR = ("B0", "B1", "M", "P")
HEDEFLER = {"puan": ("(hy + 2 * hr)", "(ay + 2 * ar)"),
            "adet": ("(hy + hr)", "(ay + ar)")}


def konfig_ozeti() -> dict:
    ayarlar = {"delta_cal": DELTA_CAL, "guven": GUVEN, "boot_n": BOOT_N, "tohum": TOHUM,
               "retrain_days": RETRAIN_DAYS, "yari_omur_seviye": YARI_OMUR_SEVIYE,
               "yari_omur_takim": YARI_OMUR_TAKIM, "faz_min_agirlik": FAZ_MIN_AGIRLIK,
               "guvenilirlik_tabani": GUVENILIRLIK_TABANI, "beta_sinir": list(BETA_SINIR),
               "min_test_mac": MIN_TEST_MAC, "tam_sezon_mac": TAM_SEZON_MAC,
               "lines": list(LINES)}
    h = hashlib.sha256(json.dumps(ayarlar, sort_keys=True).encode())
    for yol in (KOK / PROTOKOL, Path(__file__)):
        try:
            h.update(yol.read_bytes())
        except OSError:
            h.update(b"?")
    return {"ayarlar": ayarlar, "sha256": h.hexdigest()}


def faz(ay: int) -> str:
    if ay in (8, 9, 10):
        return "erken"
    if ay in (11, 12, 1, 2, 3):
        return "orta"
    return "gec"


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


def yukle(con: sqlite3.Connection, lig: str, hedef: str) -> pd.DataFrame:
    """Kartli bitmis maclar (cards.load_card_data sozlesmesi) + kapanis 1X2 dengesi."""
    h_ifade, a_ifade = HEDEFLER[hedef]
    from odds_sim.backtest import FOOTBALL_DATA_COVERED
    statuses = ("finished",) if lig in FOOTBALL_DATA_COVERED else ("finished", "settled")
    df = pd.read_sql_query(
        f"""SELECT id, season, match_date, home_team, away_team,
                   {h_ifade} AS y_h, {a_ifade} AS y_a
            FROM matches WHERE league = ? AND hy IS NOT NULL AND ay IS NOT NULL
                  AND hr IS NOT NULL AND ar IS NOT NULL
                  AND status IN ({','.join('?' * len(statuses))})
            ORDER BY match_date""", con, params=(lig, *statuses))
    if df.empty:
        return df
    df["match_date"] = pd.to_datetime(df["match_date"].str[:10])
    df["y"] = df["y_h"] + df["y_a"]
    oran = pd.read_sql_query(
        """SELECT o.match_id, o.bookmaker, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.market = '1x2'
                 AND o.bookmaker IN ('pinnacle', 'avg')""", con, params=(lig,))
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


def test_kesiti(df: pd.DataFrame) -> pd.DataFrame | None:
    if df.empty:
        return None
    sezonlar = sorted(df["season"].dropna().unique())
    if len(sezonlar) < 3:
        return None
    return df[df["season"].isin(sezonlar[2:])]


def parcalar(test: pd.DataFrame):
    bas, son = test["match_date"].min(), test["match_date"].max()
    while bas <= son:
        bit = bas + timedelta(days=RETRAIN_DAYS)
        parca = test[(test["match_date"] >= bas) & (test["match_date"] < bit)]
        if len(parca):
            yield bas, parca
        bas = bit


def p_over(mu: float, k: float | None, line: float) -> float:
    mu = max(float(mu), 0.05)
    if k:
        return float(1 - nbinom.cdf(int(line), k, k / (k + mu)))
    return float(1 - poisson.cdf(int(line), mu))


def _ll(p: float, total: float, line: float) -> float:
    y = 1.0 if total > line else 0.0
    p = min(max(p, 1e-12), 1 - 1e-12)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)))


# ---------------------------------------------------------------- M modeli
class KartModelSinav:
    """Protokol par.4 — dondurulmus tanim."""

    def __init__(self) -> None:
        self.mu_l = 1.0
        self.gamma: dict[str, float] = {}
        self.s_h = 0.5
        self.rec: dict[str, float] = {}
        self.prov: dict[str, float] = {}
        self.beta = 0.0
        self.d_bar = 0.0
        self.k: float | None = None
        self.r_rec = self.r_prov = float("nan")
        self.m_rec = self.m_prov = float("inf")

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

    def fit(self, df: pd.DataFrame, as_of, d_kolon: str = "d") -> "KartModelSinav":
        df = df.reset_index(drop=True)
        gun = (as_of - df["match_date"]).dt.days.clip(lower=0).to_numpy(dtype=float)
        w = 0.5 ** (gun / YARI_OMUR_SEVIYE)
        v = 0.5 ** (gun / YARI_OMUR_TAKIM)
        y = df["y"].to_numpy(dtype=float)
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
        # takim etkileri: buzulme guvenilirlikten
        takim_ort = float(y.mean() / 2) if len(y) else 1.0
        self.r_rec, n_rec = self.guvenilirlik(df, "rec")
        self.r_prov, n_prov = self.guvenilirlik(df, "prov")

        def m_hesap(r, n):
            if not np.isfinite(r) or r <= GUVENILIRLIK_TABANI:
                return float("inf")
            return float(n * (1 - r) / r * takim_ort)

        self.m_rec, self.m_prov = m_hesap(self.r_rec, n_rec), m_hesap(self.r_prov, n_prov)
        E_h = self.mu_l * np.exp(g) * self.s_h
        E_a = self.mu_l * np.exp(g) * (1 - self.s_h)
        rec_num: dict = defaultdict(float)
        rec_den: dict = defaultdict(float)
        prov_num: dict = defaultdict(float)
        prov_den: dict = defaultdict(float)
        for i, (h, a) in enumerate(zip(df["home_team"], df["away_team"])):
            rec_num[h] += v[i] * yh[i]
            rec_den[h] += v[i] * E_h[i]
            rec_num[a] += v[i] * ya[i]
            rec_den[a] += v[i] * E_a[i]
            prov_num[h] += v[i] * ya[i]
            prov_den[h] += v[i] * E_a[i]
            prov_num[a] += v[i] * yh[i]
            prov_den[a] += v[i] * E_h[i]
        if np.isfinite(self.m_rec):
            self.rec = {t: (rec_num[t] + self.m_rec) / (rec_den[t] + self.m_rec) for t in rec_num}
        else:
            self.rec = {}
        if np.isfinite(self.m_prov):
            self.prov = {t: (prov_num[t] + self.m_prov) / (prov_den[t] + self.m_prov) for t in prov_num}
        else:
            self.prov = {}
        # denge katsayisi
        d = df[d_kolon].to_numpy(dtype=float)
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

    def _mu0(self, h: str, a: str, g: float) -> float:
        base = self.mu_l * np.exp(g)
        return float(base * (self.s_h * self.rec.get(h, 1.0) * self.prov.get(a, 1.0)
                             + (1 - self.s_h) * self.rec.get(a, 1.0) * self.prov.get(h, 1.0)))

    def predict(self, h: str, a: str, d: float | None, ay: int) -> dict:
        g = self.gamma.get(faz(ay), 0.0)
        dd = self.d_bar if d is None or not np.isfinite(d) else float(d)
        mu = self._mu0(h, a, g) * float(np.exp(self.beta * (dd - self.d_bar)))
        out = {"mu": mu, "bilinmeyen": int(h not in self.rec) + int(a not in self.rec)}
        for line in LINES:
            out[f"over{line}"] = p_over(mu, self.k, line)
        return out


# --------------------------------------------------------------- kollar
def b0_kur(egitim: pd.DataFrame, as_of, xi: float) -> tuple[float, float | None]:
    gun = (as_of - egitim["match_date"]).dt.days.clip(lower=0).to_numpy(dtype=float)
    w = np.exp(-xi * gun)
    y = egitim["y"].to_numpy(dtype=float)
    m = float((w * y).sum() / w.sum())
    v = float((w * (y - m) ** 2).sum() / w.sum())
    k = m * m / (v - m) if v > m * 1.05 else None
    return m, k


def lig_kos(df: pd.DataFrame, test: pd.DataFrame, lig: str, xi: float,
            rng: np.random.Generator) -> tuple[pd.DataFrame, dict]:
    """Dort kolun mac bazli kayitlari + fit ozetleri."""
    # plasebo: d'nin tohumlu permutasyonu (tum lig, bir kez)
    df = df.copy()
    d_all = df["d"].to_numpy(dtype=float)
    df["d_p"] = rng.permutation(d_all)
    kayit = []
    ozet = {"beta": [], "r_rec": [], "r_prov": [], "m_rec_sonlu": 0, "fit": 0, "k": []}
    for bas, parca in parcalar(test):
        egitim = df[df["match_date"] < bas]
        if len(egitim) < 50:
            continue
        m0, k0 = b0_kur(egitim, bas, xi)
        eg1 = egitim.rename(columns={"y_h": "h_kart", "y_a": "a_kart"})
        b1 = cards.CardModel(xi=xi).fit(eg1[["home_team", "away_team", "h_kart", "a_kart",
                                              "match_date"]], as_of=bas)
        m_ = KartModelSinav().fit(egitim, bas, d_kolon="d")
        p_ = KartModelSinav().fit(egitim, bas, d_kolon="d_p")
        ozet["fit"] += 1
        ozet["beta"].append(m_.beta)
        ozet["r_rec"].append(m_.r_rec)
        ozet["r_prov"].append(m_.r_prov)
        ozet["m_rec_sonlu"] += int(np.isfinite(m_.m_rec))
        ozet["k"].append(m_.k if m_.k else np.nan)
        idx = parca.index
        for r in df.loc[idx].itertuples():
            total = float(r.y)
            pb1 = b1.predict_total(r.home_team, r.away_team)
            pm = m_.predict(r.home_team, r.away_team, r.d, r.match_date.month)
            pp = p_.predict(r.home_team, r.away_team, r.d_p, r.match_date.month)
            rec = {"lig": lig, "match_date": r.match_date, "ev": r.home_team, "dep": r.away_team,
                   "total": total, "d": r.d, "season": r.season,
                   "mu_B0": m0, "mu_B1": pb1["lambda_total"], "mu_M": pm["mu"], "mu_P": pp["mu"],
                   "bilinmeyen_B1": len(pb1["unknown"]), "bilinmeyen_M": pm["bilinmeyen"]}
            lls: dict[str, list[float]] = {k: [] for k in KOLLAR}
            for line in LINES:
                p = {"B0": p_over(m0, k0, line), "B1": float(pb1[f"over{line}"]),
                     "M": pm[f"over{line}"], "P": pp[f"over{line}"]}
                for kol in KOLLAR:
                    ll = _ll(p[kol], total, line)
                    rec[f"ll{line}_{kol}"] = ll
                    lls[kol].append(ll)
            for kol in KOLLAR:
                rec[f"ll_{kol}"] = float(np.mean(lls[kol]))
            kayit.append(rec)
    return pd.DataFrame(kayit), ozet


def kume_bootstrap(d: pd.DataFrame, a: str, b: str, rng: np.random.Generator) -> dict:
    """Delta = ll_a - ll_b; kume = lig + gun; tek yonlu ust sinir + %90 aralik."""
    fark = (d[f"ll_{a}"] - d[f"ll_{b}"]).to_numpy(dtype=float)
    kume = (d["lig"].astype(str) + "|" + d["match_date"].astype(str)).to_numpy()
    kodlar, idx = np.unique(kume, return_inverse=True)
    top = np.bincount(idx, weights=fark, minlength=len(kodlar))
    say = np.bincount(idx, minlength=len(kodlar)).astype(float)
    K = len(kodlar)
    orn = np.empty(BOOT_N)
    parti = 1000
    for i in range(0, BOOT_N, parti):
        w = rng.multinomial(K, np.full(K, 1.0 / K), size=min(parti, BOOT_N - i))
        orn[i:i + len(w)] = (w @ top) / (w @ say)
    return {"n": int(len(fark)), "kume": int(K), "ort": float(fark.mean()),
            "ust95": ileri.tek_yonlu_ust_sinir(orn, GUVEN),
            "aralik90": (float(np.percentile(orn, 5)), float(np.percentile(orn, 95)))}


def _satir(ad: str, b: dict) -> str:
    a0, a1 = b["aralik90"]
    return (f"    {ad:<14} n={b['n']:5d} kume={b['kume']:4d}  ort {b['ort']:+.5f}  "
            f"ust95 {b['ust95']:+.5f}  %90 [{a0:+.5f}, {a1:+.5f}]")


def evren_kontrol(con: sqlite3.Connection, ligler, hedef: str) -> None:
    print("EVREN KONTROLU - yalniz sayaclar (fit yok, sonuc buyuklugu yok)")
    for lig in ligler:
        df = yukle(con, lig, hedef)
        test = test_kesiti(df)
        if test is None:
            print(f"  {lig}: veri yok ya da < 3 sezon - atlandi")
            continue
        print(f"  {lig}: sezon {sorted(df['season'].dropna().unique())} | mac {len(df)} "
              f"| test {len(test)} ({'yeterli' if len(test) >= MIN_TEST_MAC else 'VERI-YETERSIZ'}) "
              f"| denge kapsami {df['d'].notna().mean():.0%} | xi {get_xi(lig)}")


def tam_sinav(con: sqlite3.Connection, ligler, hedef: str, kanit: Path) -> int:
    konfig = konfig_ozeti()
    print("KONFIG SHA-256:", konfig["sha256"])
    print("Sabitler:", json.dumps(konfig["ayarlar"], ensure_ascii=True))
    print(f"HEDEF: {hedef}")
    rng = np.random.default_rng(TOHUM)
    tum = []
    hukumler: dict[str, str] = {}
    for lig in ligler:
        df = yukle(con, lig, hedef)
        test = test_kesiti(df)
        if test is None:
            print(f"\n##### {lig}: veri yok ya da < 3 sezon - atlandi")
            continue
        xi = get_xi(lig)
        k, ozet = lig_kos(df, test, lig, xi, rng)
        if k.empty:
            print(f"\n##### {lig}: kayit yok - atlandi")
            continue
        tum.append(k)
        print(f"\n##### {lig}: test {len(k)} mac | xi {xi} | fit {ozet['fit']} | "
              f"beta ort {np.nanmean(ozet['beta']):+.2f} | r_rec ort {np.nanmean(ozet['r_rec']):+.2f} "
              f"r_prov ort {np.nanmean(ozet['r_prov']):+.2f} | takim etkisi acik fit "
              f"{ozet['m_rec_sonlu']}/{ozet['fit']} | k ort {np.nanmean(ozet['k']):.1f}")
        print("  MAE: " + " ".join(f"{kol} {np.abs(k[f'mu_{kol}'] - k['total']).mean():.3f}" for kol in KOLLAR))
        for line in LINES:
            print(f"  log-loss {line}: " + " ".join(f"{kol} {k[f'll{line}_{kol}'].mean():.4f}" for kol in KOLLAR))
        if len(k) < MIN_TEST_MAC:
            hukumler[lig] = "VERI-YETERSIZ"
            print(f"  HUKUM: VERI-YETERSIZ (test {len(k)} < {MIN_TEST_MAC})")
            continue
        k1 = kume_bootstrap(k, "M", "B0", rng)
        k2 = kume_bootstrap(k, "M", "B1", rng)
        k3 = kume_bootstrap(k, "M", "P", rng)
        b1b0 = kume_bootstrap(k, "B1", "B0", rng)
        print(_satir("M-B0 (K1)", k1))
        print(_satir("M-B1 (K2)", k2))
        print(_satir("M-P  (K3)", k3))
        print(_satir("B1-B0 (bilgi)", b1b0))
        s1 = k1["ust95"] < 0 and k1["ort"] <= -DELTA_CAL
        s2 = k2["ust95"] < 0 and k2["ort"] <= -DELTA_CAL
        s3 = k3["ust95"] < 0
        hukum = "GECER" if (s1 and s2) else "KALIR"
        serh = "" if s3 else " (serh: denge katkisi bu ligde gosterilemedi, K3)"
        hukumler[lig] = hukum + serh
        print(f"  K1 {'SAGLANDI' if s1 else 'SAGLANMADI'} | K2 {'SAGLANDI' if s2 else 'SAGLANMADI'} "
              f"| K3 {'TEMIZ' if s3 else 'GOSTERILEMEDI'} -> HUKUM: {hukum}{serh}")
        # kalibrasyon (4.5, M) bilgi
        pk = k[["mu_M", "total"]].copy()
        pk["p"] = [p_over(m, None, 4.5) for m in pk["mu_M"]]  # yaklasik, bilgi
        kutu = pd.qcut(pk["p"], 4, labels=False, duplicates="drop")
        cal = pk.groupby(kutu).agg(tahmin=("p", "mean"), gercek=("total", lambda s: float((s > 4.5).mean())), n=("p", "size"))
        print("  kalibrasyon 4.5 (M, ceyrek): " + " | ".join(
            f"{r['tahmin']:.2f}->{r['gercek']:.2f} (n={int(r['n'])})" for _, r in cal.iterrows()))
    if not tum:
        print("Metrik HESAPLANMADI: hicbir ligde evren kurulamadi.")
        print("SONUC: incomplete")
        return 0
    hepsi = pd.concat(tum, ignore_index=True)
    kanit.parent.mkdir(parents=True, exist_ok=True)
    hepsi.to_csv(kanit, index=False)
    print(f"\nKanit CSV: {kanit} ({len(hepsi)} mac)")
    print("\n=== HAVUZ (bilgi; karar LIG bazinda) ===")
    for a, b in (("M", "B0"), ("M", "B1"), ("M", "P"), ("B1", "B0")):
        print(_satir(f"{a}-{b}", kume_bootstrap(hepsi, a, b, rng)))
    print("\n=== HUKUMLER (lig basina) ===")
    for lig, h in hukumler.items():
        print(f"  {lig}: {h}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=VARSAYILAN_DB)
    ap.add_argument("--ligler", nargs="+", default=list(LIGLER_IZOLE))
    ap.add_argument("--hedef", choices=sorted(HEDEFLER), default="puan")
    ap.add_argument("--kanit", default=VARSAYILAN_KANIT)
    ap.add_argument("--evren-kontrol", action="store_true")
    args = ap.parse_args()
    con = _conn(args.db)
    try:
        if args.evren_kontrol:
            evren_kontrol(con, args.ligler, args.hedef)
            return 0
        kanit = Path(args.kanit)
        if args.hedef != "puan":
            kanit = kanit.with_name(kanit.stem + f"_{args.hedef}" + kanit.suffix)
        return tam_sinav(con, args.ligler, args.hedef, kanit)
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
