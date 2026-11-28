"""A1 dinamik-hiyerarsik state-space challenger: ON-KAYITLI cift sinav.

8. dis belge (2026-08-20) model merdiveni A1 / degerlendirme §3(c):
"hucum, savunma latent durumlar olarak random-walk ile guncellensin;
sum-to-zero identifiability, cold-start shrinkage". Bu sinav A1'in EN SADE
durust bicimini yerlesik cift-sinav duzenegiyle olcer.

TEK MEKANIZMA KURALI: A1, A0'in (DixonColes) olasilik makinesini, mu /
home_adv / rho degerlerini ve q15 yeni-takim fallback'ini AYNEN alir
(fitted A0 kopyalanir); degisen TEK sey attack/defense vektorlerinin
kaynagi — xi-agirlikli toplu ML yerine mac-mac Laplace/Kalman filtresi:
  lambda_h = exp(mu + h + att_i + def_j), lambda_a = exp(mu + att_j + def_i)
  guncelleme: v' = v/(1 + v*lambda);  durum += v' * (gol - lambda);  v = v'
  surukleme: v += TAU2 * gecen_gun  (random-walk);  yeni takim: durum=0
  (lig ortalamasi = cold-start shrinkage), v = SIGMA0 (baslangic varyansi)
  chunk basinda sum-to-zero merkezleme (identifiability).
Filtre iki hiperparametre tasir: TAU2 (gunluk surukleme varyansi) ve
SIGMA0 (baslangic varyansi).

ON-KAYIT (kosumdan once donduruldu; TEK BAKIS — dis test sonucu ne cikarsa
rapora o yazilir):
- HIPERPARAM SECIMI YALNIZ EGITIM SEZONLARINDA: her ligin seasons[:2]
  dilimi (roi.run_roi_backtest'in dis teste HIC sokmadigi sezonlar).
  Protokol dis sinavin aynasi: 28 gunluk chunk, chunk basinda dilim-ici
  expanding A0 fiti (>=60 mac) + filtre durumlari, chunk maclarinda
  1x2 multiclass log-loss. Grid (8 nokta, donmus):
  TAU2 in {0, 1e-5, 1e-4, 5e-4}, SIGMA0 in {0.05, 0.15}. Havuzlanmis LL
  argmin secilir ve DONDURULUR (TAU2=0 ic kontroldur: surumsuz statik
  shrinkage filtresi).
- DIS SINAV: kanonik 10 ligde (roi_calib lig kumesi) roi.run_roi_backtest
  IKI kez — A0 (varsayilan yol) ve A1 (model_factory kancasi, donmus
  hiperparam). Ayni chunk protokolu, ayni bilgi kumesi (chunk boyunca
  durumlar sabit — A0 ile es kosul).
- KALIBRASYON AYAGI (birincil): calib kayitlari (league, match_id, market,
  outcome) ile eslestirilir; satir-bazli paired fark LL(A0) - LL(A1)
  (pozitif = A1 iyi), gun-kumeli tohumlu bootstrap (10.000, seed=20260821)
  iki yonlu %95. YERLESIGI GECME esigi: ortalama >= DELTA_CAL = 0.0005 VE
  alt sinir > 0 (ustunluk; "esitlikte yerlesik kalir").
  Tutarlilik SERHI (bilgi, 8. belgenin "iki rejimde tutarli" sarti):
  market (1x2/totals) ve sezon kirilimlarinda isaret raporlanir.
- ROI AYAGI (zararsizlik): iki kosumun records'una roi.apply_gates +
  EV penceresi [EV_THRESHOLD, MAX_EV] (defter EV'si); Kelly ROI farki
  dKelly = ROI(A1) - ROI(A0) puan + N orani (xG sinavinin metrikleri).
  Gun-kumeli bootstrap TEK YONLU %95 alt sinir > -DELTA_ROI = -1.5 puan.
  (Model challenger'da secim dogal olarak degisir — xG sinavi emsali.)
- KARAR: iki ayak birden gecerse A1 CANLI ADAYI (canliya baglama ayrica
  Hakan karari + ileri donem cercevesi); aksi halde YERLESIK (A0) kalir.
- Kanit: data/a1_sinav_calib.csv (paired satirlar) +
  data/a1_sinav_records.csv (iki kosumun kapili bahisleri) + stdout.

SALT OKUR: kanonik defterlere yazmaz; DB salt okunur (yerel tarihsel
defter — kanonik evrenin kaynagi).
"""

import copy
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odds_sim import backtest, roi  # noqa: E402
from odds_sim.model import DixonColes, get_xi  # noqa: E402

DB = Path("data/odds_sim.db")
CALIB_CSV = Path("data/roi_calib.csv")
GRID_TAU2 = (0.0, 1e-5, 1e-4, 5e-4)
GRID_SIGMA0 = (0.05, 0.15)
MIN_TRAIN_MAC = 60
DELTA_CAL = 0.0005
DELTA_ROI = 0.015
SEED = 20260821
N_BOOT = 10_000
EPS = 1e-12


class A1Filter:
    """Mac-mac Laplace/Kalman durum filtresi (att/def, random-walk)."""

    def __init__(self, tau2: float, sigma0: float):
        self.tau2, self.sigma0 = tau2, sigma0
        self.att: dict = {}
        self.defe: dict = {}
        self.v_att: dict = {}
        self.v_def: dict = {}
        self.last: dict = {}

    def _gor(self, t, day):
        if t not in self.att:
            self.att[t] = 0.0
            self.defe[t] = 0.0
            self.v_att[t] = self.sigma0
            self.v_def[t] = self.sigma0
        else:
            dt = max(0.0, (day - self.last[t]).days)
            self.v_att[t] += self.tau2 * dt
            self.v_def[t] += self.tau2 * dt
        self.last[t] = day

    def gecir(self, df: pd.DataFrame, mu: float, home_adv: float) -> None:
        for r in df.itertuples():
            h, a, day = r.home_team, r.away_team, r.match_date
            self._gor(h, day)
            self._gor(a, day)
            lh = float(np.exp(mu + home_adv + self.att[h] + self.defe[a]))
            la = float(np.exp(mu + self.att[a] + self.defe[h]))
            gh, ga = float(r.fthg), float(r.ftag)
            for takim, lam, gol, st, vr in (
                    (h, lh, gh, self.att, self.v_att),
                    (a, lh, gh, self.defe, self.v_def),
                    (a, la, ga, self.att, self.v_att),
                    (h, la, ga, self.defe, self.v_def)):
                v = vr[takim]
                v2 = v / (1.0 + v * lam)
                st[takim] += v2 * (gol - lam)
                vr[takim] = v2


def a1_model(train: pd.DataFrame, as_of, xi: float,
             tau2: float, sigma0: float) -> DixonColes:
    """A0 fit + filtre durumlarini A0 kopyasina yazar (sum-to-zero)."""
    a0 = DixonColes(xi=xi).fit(train, as_of=as_of)
    f = A1Filter(tau2, sigma0)
    f.gecir(train.sort_values("match_date"),
            float(a0.mu), float(a0.home_adv))
    m = copy.deepcopy(a0)
    takimlar = sorted(f.att)
    m.teams = {t: i for i, t in enumerate(takimlar)}
    att = np.array([f.att[t] for t in takimlar])
    dfe = np.array([f.defe[t] for t in takimlar])
    m.attack = att - att.mean()
    m.defense = dfe - dfe.mean()
    return m


def make_factory(tau2: float, sigma0: float):
    def factory(*, train, as_of, xi, league):
        return a1_model(train, as_of, xi, tau2, sigma0)
    factory.label = f"A1-t{tau2:g}-s{sigma0:g}"
    return factory


def _multiclass_ll(model, chunk: pd.DataFrame) -> list[float]:
    out = []
    for r in chunk.itertuples():
        p = model.predict(r.home_team, r.away_team)
        pr = {"H": p["home"], "D": p["draw"], "A": p["away"]}[r.ftr]
        out.append(-float(np.log(max(pr, EPS))))
    return out


def hiperparam_sec(conn, ligler: list[str]) -> tuple[float, float]:
    """Secim YALNIZ seasons[:2] diliminde — dis test evrenine bakilmaz."""
    from datetime import timedelta

    toplam: dict = {(t, s): [] for t in GRID_TAU2 for s in GRID_SIGMA0}
    for lig in ligler:
        goals = backtest.load_league(conn, lig)
        top = goals[goals["league"] == lig]
        sezonlar = sorted(top["season"].dropna().unique())
        dilim = top[top["season"].isin(sezonlar[:2])]
        if dilim.empty:
            continue
        xi = get_xi(lig)
        start = dilim["match_date"].min()
        son = dilim["match_date"].max()
        while start <= son:
            end = start + timedelta(days=28)
            chunk = dilim[(dilim["match_date"] >= start)
                          & (dilim["match_date"] < end)]
            train = goals[goals["match_date"] < start]
            train = train[train["season"].isin(sezonlar[:2])]
            if len(chunk) and len(train) >= MIN_TRAIN_MAC:
                a0 = DixonColes(xi=xi).fit(train, as_of=start)
                for t in GRID_TAU2:
                    for s in GRID_SIGMA0:
                        f = A1Filter(t, s)
                        f.gecir(train.sort_values("match_date"),
                                float(a0.mu), float(a0.home_adv))
                        m = copy.deepcopy(a0)
                        tk = sorted(f.att)
                        m.teams = {x: i for i, x in enumerate(tk)}
                        att = np.array([f.att[x] for x in tk])
                        dfe = np.array([f.defe[x] for x in tk])
                        m.attack = att - att.mean()
                        m.defense = dfe - dfe.mean()
                        toplam[(t, s)].extend(_multiclass_ll(m, chunk))
            start = end
    print("  hiperparam secimi (seasons[:2], 1x2 multiclass LL):")
    en_iyi, en_ll = None, np.inf
    for (t, s), lls in sorted(toplam.items()):
        if not lls:
            continue
        ort = float(np.mean(lls))
        isaret = ""
        if ort < en_ll:
            en_iyi, en_ll = (t, s), ort
            isaret = "  <-- secildi"
        print(f"    tau2={t:<7g} sigma0={s:<5g}  LL={ort:.5f} "
              f"(n={len(lls)}){isaret}")
    assert en_iyi is not None, "secim dilimi bos"
    return en_iyi


def _gun_ci(fark: np.ndarray, gunler: np.ndarray) -> tuple[float, float]:
    rng = np.random.default_rng(SEED)
    gruplar: dict = {}
    for g, f in zip(gunler, fark):
        gruplar.setdefault(g, []).append(f)
    anahtar = np.array(list(gruplar))
    dizi = {g: np.asarray(v) for g, v in gruplar.items()}
    ort = np.empty(N_BOOT)
    for i in range(N_BOOT):
        sec = rng.choice(anahtar, size=len(anahtar), replace=True)
        ort[i] = np.concatenate([dizi[g] for g in sec]).mean()
    return float(np.percentile(ort, 2.5)), float(np.percentile(ort, 97.5))


def _kelly_roi(df: pd.DataFrame) -> float:
    pay = df["stake_kelly"].sum()
    return float((df["stake_kelly"] * df["pnl_flat"]).sum() / pay) \
        if pay > 0 else 0.0


def _dkelly_alt(a0: pd.DataFrame, a1: pd.DataFrame) -> float:
    """dKelly'nin gun-kumeli TEK YONLU %95 alt siniri."""
    rng = np.random.default_rng(SEED + 1)
    gun0, gun1 = a0["date"].to_numpy(), a1["date"].to_numpy()
    gunler = np.array(sorted(set(gun0) | set(gun1)))
    poz0 = {g: np.flatnonzero(gun0 == g) for g in gunler}
    poz1 = {g: np.flatnonzero(gun1 == g) for g in gunler}
    s0, p0 = a0["stake_kelly"].to_numpy(), a0["pnl_flat"].to_numpy()
    s1, p1 = a1["stake_kelly"].to_numpy(), a1["pnl_flat"].to_numpy()
    out = np.empty(N_BOOT)
    for i in range(N_BOOT):
        sec = rng.choice(gunler, size=len(gunler), replace=True)
        i0 = np.concatenate([poz0[g] for g in sec])
        i1 = np.concatenate([poz1[g] for g in sec])
        pay0, pay1 = s0[i0].sum(), s1[i1].sum()
        r0 = (s0[i0] * p0[i0]).sum() / pay0 if pay0 > 0 else 0.0
        r1 = (s1[i1] * p1[i1]).sum() / pay1 if pay1 > 0 else 0.0
        out[i] = r1 - r0
    return float(np.percentile(out, 5.0))


def main() -> None:
    ligler = sorted(pd.read_csv(CALIB_CSV)["league"].unique())
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    print("=== A1 dinamik-hiyerarsik state-space: on-kayitli cift sinav ===")
    print(f"  ligler: {ligler}")

    tau2, sigma0 = hiperparam_sec(conn, ligler)
    print(f"  DONDURULDU: tau2={tau2:g} sigma0={sigma0:g}\n")

    factory = make_factory(tau2, sigma0)
    cal_a0, cal_a1, rec_a0, rec_a1 = [], [], [], []
    for lig in ligler:
        goals = backtest.load_league(conn, lig)
        r0, c0 = roi.run_roi_backtest(conn, goals, lig)
        r1, c1 = roi.run_roi_backtest(conn, goals, lig,
                                      model_factory=factory)
        cal_a0.append(c0)
        cal_a1.append(c1)
        rec_a0.append(r0)
        rec_a1.append(r1)
        print(f"  {lig}: calib A0={len(c0)} A1={len(c1)} | "
              f"bahis A0={len(r0)} A1={len(r1)}")
    conn.close()

    c0 = pd.concat(cal_a0, ignore_index=True)
    c1 = pd.concat(cal_a1, ignore_index=True)
    anahtar = ["league", "match_id", "market", "outcome"]
    es = c0.merge(c1[anahtar + ["p_model"]].rename(
        columns={"p_model": "p_model_a1"}), on=anahtar, how="inner")
    es.to_csv("data/a1_sinav_calib.csv", index=False)
    won = es["won"].astype(float).to_numpy()

    def _ll(p, w):
        p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
        return -(w * np.log(p) + (1 - w) * np.log(1 - p))

    def _grup_fark(g):
        w = g["won"].astype(float).to_numpy()
        return _ll(g["p_model"], w) - _ll(g["p_model_a1"], w)

    ll0, ll1 = _ll(es["p_model"], won), _ll(es["p_model_a1"], won)
    fark = ll0 - ll1
    lo, hi = _gun_ci(fark, es["date"].to_numpy())
    print(f"\n  KALIBRASYON AYAGI (paired satir LL, {len(es)} satir / "
          f"{es['date'].nunique()} gun):")
    print(f"    LL A0={ll0.mean():.5f}  LL A1={ll1.mean():.5f}")
    print(f"    BIRINCIL fark LL(A0)-LL(A1) = {fark.mean():+.6f}  "
          f"%95 [{lo:+.6f}, {hi:+.6f}]  (delta_cal={DELTA_CAL})")
    for mk, g in es.groupby("market"):
        f = _grup_fark(g)
        print(f"    (bilgi) {mk:7s}: n={len(g):5d}  ort {f.mean():+.6f}")
    yil = es["date"].str[:4].astype(int)
    ay = es["date"].str[5:7].astype(int)
    es["sezon"] = np.where(ay >= 8, yil, yil - 1)
    for sz, g in es.groupby("sezon"):
        f = _grup_fark(g)
        print(f"    (bilgi) sezon {sz}: n={len(g):5d}  ort {f.mean():+.6f}")
    kal_gecti = fark.mean() >= DELTA_CAL and lo > 0
    print(f"    KARAR (kalibrasyon): "
          f"{'A1 USTUN' if kal_gecti else 'yerlesik (A0) kalir'}")

    from odds_sim.value import MAX_EV
    g0 = roi.apply_gates(pd.concat(rec_a0, ignore_index=True))
    g1 = roi.apply_gates(pd.concat(rec_a1, ignore_index=True))
    g0 = g0[(g0["ev"] >= roi.EV_THRESHOLD) & (g0["ev"] <= MAX_EV)] \
        .reset_index(drop=True)
    g1 = g1[(g1["ev"] >= roi.EV_THRESHOLD) & (g1["ev"] <= MAX_EV)] \
        .reset_index(drop=True)
    pd.concat([g0.assign(kosu="A0"), g1.assign(kosu="A1")],
              ignore_index=True).to_csv("data/a1_sinav_records.csv",
                                        index=False)
    r0k, r1k = _kelly_roi(g0), _kelly_roi(g1)
    alt = _dkelly_alt(g0, g1)
    print("\n  ROI AYAGI (kapili akis + EV penceresi):")
    print(f"    N: A0={len(g0)}  A1={len(g1)}  (oran "
          f"{len(g1) / len(g0) if len(g0) else float('nan'):.2f})")
    print(f"    Kelly ROI: A0 {r0k:+.2%}  A1 {r1k:+.2%}  "
          f"dKelly {r1k - r0k:+.2%}")
    print(f"    dKelly tek yonlu %95 alt sinir {alt:+.2%}  "
          f"(esik > -{DELTA_ROI:.1%})")
    roi_gecti = alt > -DELTA_ROI
    print(f"    KARAR (ROI zararsizlik): {'GECTI' if roi_gecti else 'KALDI'}")

    print("\n  SONUC:", "A1 CANLI ADAYI (iki ayak birden gecti; canliya "
          "baglama ayrica Hakan karari + ileri donem cercevesi ister)"
          if (kal_gecti and roi_gecti) else "YERLESIK (A0) KALIR")


if __name__ == "__main__":
    main()
