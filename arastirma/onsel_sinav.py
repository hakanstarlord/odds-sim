"""ONSEL CIFT SINAVI (2026-08-08).

PROTOKOL: raporlar/onsel_protokol_2026-08-08.md — KOSULMADAN ONCE DONDURULDU.
Sonuc gorulup kural degistirilirse sinav gecersizdir (H2/HTFT emsali).

Aday   : P — ampirik yeni-gelen onseli + MAP buzulmesi
         (kappa ∈ {4, 8, 16}, n_prior=20, capa = UST LIG yerlesiklerinin
         1. gecis q15/q85'i; model.DixonColes.fit(prior=...))
Yerlesik: onselsiz mevcut model (prior=None)
Plasebo : secilen kappa ile capa (q50, q50) — H2 dersi geregi asgari etki
          kosulu: |d_plasebo| < delta VE d_aday >= 3|d_plasebo|

SINAV 1 (kalibrasyon, Model A): xi_gate makinesi BIREBIR (secim ilk %70 gun /
  dogrulama son %30; delta=0.0005; gun-kumeli tohumlu bootstrap tek yonlu %95;
  esitlikte yerlesik kalir). Evren: T1/E0/SP1/I1/F1/B1/D1.
SINAV 2 (kapili ROI, canli esdeger harman a=0.5): uretim esdegeri tek-secim
  slip'li Kelly; kabul dKelly %90 bootstrap alt ucu >= -1.5 puan VE ayak
  sayisi orani [0.8, 1.2] icinde.

Kanit: data/onsel_sinav_kalib.csv + data/roi_results_onsel.csv +
data/roi_calib_onsel.csv. Kanonik defterlere DOKUNULMAZ.

Kosum: python arastirma/onsel_sinav.py  (uzun; arka plana uygun)
"""

import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from odds_sim import backtest, db, roi
from odds_sim.model import LIVE_XG_ALPHA, get_xi
from odds_sim.settle import SLIP_RATE
from odds_sim.value import ACTIVE_LEAGUES, MAX_EV

KAPPA_GRID = [4.0, 8.0, 16.0]
N_PRIOR = 20
KALIB_LIGLER = ["T1", "E0", "SP1", "I1", "F1", "B1", "D1"]
BOOT_N = 1000
RNG = np.random.default_rng(2026_08_08)
DELTA_ROI = 0.015          # protokol §3: -1.5 puan non-inferiority
N_ORAN_BANT = (0.80, 1.20)  # protokol §3: akis hacmi banti
EPS = 1e-12


def anchor_set(df: pd.DataFrame, lg: str) -> set[str]:
    ust = df[df["league"] == lg]
    return set(ust["home_team"]) | set(ust["away_team"])


def prior_cfg(df, lg, kappa, qa=0.15, qd=0.85) -> dict:
    return {"kappa": kappa, "n_prior": N_PRIOR,
            "anchor_teams": anchor_set(df, lg), "qa": qa, "qd": qd}


def kalib_kol(conn, kappa: float | None, qa=0.15, qd=0.85) -> pd.DataFrame:
    parcalar = []
    for lg in KALIB_LIGLER:
        df = backtest.load_league(conn, lg)
        pr = None if kappa is None else prior_cfg(df, lg, kappa, qa, qd)
        t0 = time.time()
        r = backtest.run_backtest(df, retrain_days=28, xi=get_xi(lg),
                                  test_league=lg, prior=pr)
        r["league"] = lg
        parcalar.append(r)
        et = "yerlesik" if kappa is None else f"k{kappa:g}(q{qa:g}/q{qd:g})"
        print(f"  {lg} {et}: {len(r)} mac ({time.time()-t0:.0f}s)", flush=True)
    return pd.concat(parcalar, ignore_index=True)


def uretim_gorunumu(df: pd.DataFrame) -> pd.DataFrame:
    """h2_sinav/cift_sinav ile AYNI uretim esdegeri gorunum (v1.6.6)."""
    g = roi.apply_gates(df)
    g = g[(g["ev"] <= MAX_EV + 1e-12) & g["league"].isin(ACTIVE_LEAGUES)]
    tek = roi.single_pick_per_match(g)
    slip = (tek["price"] * (1 - SLIP_RATE)).clip(lower=1.01)
    return tek.assign(pnl_slip=np.where(tek["won"], slip - 1.0, -1.0))


def kelly_roi(t: pd.DataFrame) -> float:
    s = t["stake_kelly"].sum()
    return float((t["stake_kelly"] * t["pnl_slip"]).sum() / s) if s > 0 else 0.0


def dogrulama_farki(inc: pd.DataFrame, aday: pd.DataFrame, kesim) -> float:
    """xi_gate'in dogrulama dilimindeki hizali ortalama LL farki
    (>0: aday daha iyi). Plasebo olcumu icin ayni makine."""
    key = ["match_date", "home_team", "away_team"]
    a = inc[key].copy()
    a["ll_inc"] = backtest._match_ll(inc)
    b = aday[key].copy()
    b["ll_aday"] = backtest._match_ll(aday)
    m = a.merge(b, on=key)
    m = m[m["match_date"].dt.normalize() > kesim]
    return float((m["ll_inc"] - m["ll_aday"]).mean())


def main() -> None:
    conn = db.connect()

    # --- SINAV 1: kalibrasyon kollari ---
    print("=== SINAV 1: KALIBRASYON (Model A, xi_gate makinesi) ===",
          flush=True)
    kollar: dict[float, pd.DataFrame] = {}
    print(" yerlesik:", flush=True)
    kollar[0.0] = kalib_kol(conn, None)
    for k in KAPPA_GRID:
        print(f" kappa={k:g}:", flush=True)
        kollar[k] = kalib_kol(conn, k)

    kapi = backtest.xi_gate(kollar, incumbent=0.0)
    print(f"\n xi_gate karari: {kapi['karar']} | secim LL'leri "
          f"{ {f'{k:g}': round(v, 5) for k, v in kapi['secim_ll'].items()} }",
          flush=True)
    if "dogrulama" in kapi:
        d = kapi["dogrulama"]
        print(f" dogrulama: iyilesme {d['iyilesme']:+.5f} | tek yonlu %95 alt "
              f"{d['alt']:+.5f} | p {d['p']:.4f} | {d['n']} mac / "
              f"{d['n_gun']} gun", flush=True)

    aday_k = kapi["aday"] if kapi["aday"] not in (None, 0.0) else None
    kalib_gecti = kapi.get("secilen", 0.0) != 0.0

    # --- Plasebo (yalniz secim bir aday urettiyse anlamli) ---
    plasebo_ok = None
    if aday_k is not None:
        print(f"\n plasebo (kappa={aday_k:g}, capa q50/q50):", flush=True)
        pl = kalib_kol(conn, aday_k, qa=0.50, qd=0.50)
        d_pl = dogrulama_farki(kollar[0.0], pl, kapi["kesim"])
        d_aday = dogrulama_farki(kollar[0.0], kollar[aday_k], kapi["kesim"])
        plasebo_ok = (abs(d_pl) < backtest.XI_GATE_DELTA
                      and d_aday >= 3 * abs(d_pl))
        print(f" d_aday={d_aday:+.5f} d_plasebo={d_pl:+.5f} -> "
              f"{'gecerli' if plasebo_ok else 'GECERSIZ (duzenek suphesi)'}",
              flush=True)
        pl["kappa"] = f"plasebo-k{aday_k:g}"
        kollar[-1.0] = pl

    for k, r in kollar.items():
        if "kappa" not in r.columns:
            r["kappa"] = "yerlesik" if k == 0.0 else f"k{k:g}"
    kalib_kayit = pd.concat(kollar.values(), ignore_index=True)
    kalib_kayit.to_csv("data/onsel_sinav_kalib.csv", index=False)
    print(" kanit yazildi: data/onsel_sinav_kalib.csv "
          f"({len(kalib_kayit)} satir)", flush=True)

    # --- SINAV 2: kapili ROI (canli esdeger harman; her durumda kosulur,
    #     kanit butunlugu icin — kabul yine iki ayagi birden ister) ---
    roi_k = aday_k if aday_k is not None else KAPPA_GRID[1]  # rapor amacli
    print(f"\n=== SINAV 2: KAPILI ROI (harman a={LIVE_XG_ALPHA:g}, "
          f"onsel kappa={roi_k:g}) ===", flush=True)
    tum_kayit, tum_calib = [], []
    for lg in ACTIVE_LEAGUES:
        goals_df = backtest.load_league(conn, lg)
        for etiket, pr in (("taban", None),
                           ("onsel", prior_cfg(goals_df, lg, roi_k))):
            t0 = time.time()
            rec, cal = roi.run_roi_backtest(conn, goals_df, lg,
                                            retrain_days=28,
                                            blend_alpha=LIVE_XG_ALPHA,
                                            prior=pr)
            print(f"  {lg} {etiket:5s}: {len(rec):5d} bahis, {len(cal):5d} "
                  f"calib ({time.time()-t0:.0f}s)", flush=True)
            if not rec.empty:
                tum_kayit.append(rec)
            if not cal.empty:
                tum_calib.append(cal)
    kayit = pd.concat(tum_kayit, ignore_index=True)
    calib = pd.concat(tum_calib, ignore_index=True)
    for ad, df_, keys in (("roi_results_onsel.csv", kayit,
                           roi.STABLE_RESULT_KEYS),
                          ("roi_calib_onsel.csv", calib,
                           roi.STABLE_CALIB_KEYS)):
        yol = db.DB_PATH.parent / ad
        eski = pd.read_csv(yol) if yol.exists() else None
        m = roi.stable_merge(eski, df_, keys)
        m.to_csv(yol, index=False)
        print(f"  kanit yazildi: {yol} ({len(m)} satir)", flush=True)

    taban_et = f"harman{LIVE_XG_ALPHA:g}"
    onsel_et = f"{taban_et}+onsel-k{roi_k:g}"
    a_t = uretim_gorunumu(kayit[kayit["variant"] == taban_et])
    h_t = uretim_gorunumu(kayit[kayit["variant"] == onsel_et])
    for ad, t in (("taban", a_t), ("onsel", h_t)):
        print(f"  {ad:5s}: {len(t):4d} ayak | duz {t['pnl_slip'].mean():+7.2%}"
              f" | kelly {kelly_roi(t):+7.2%} | isabet {t['won'].mean():5.1%}",
              flush=True)

    gunler = sorted(set(a_t["date"]) | set(h_t["date"]))
    a_gun = {g: t for g, t in a_t.groupby("date")}
    h_gun = {g: t for g, t in h_t.groupby("date")}
    farklar = []
    for _ in range(BOOT_N):
        sec = RNG.choice(gunler, size=len(gunler), replace=True)
        aa = [a_gun[g] for g in sec if g in a_gun]
        hh = [h_gun[g] for g in sec if g in h_gun]
        aa = pd.concat(aa, ignore_index=True) if aa else a_t.iloc[:0]
        hh = pd.concat(hh, ignore_index=True) if hh else h_t.iloc[:0]
        farklar.append(kelly_roi(hh) - kelly_roi(aa))
    lo, hi = np.percentile(farklar, [5, 95])
    n_oran = len(h_t) / max(1, len(a_t))
    roi_gecti = (lo >= -DELTA_ROI) and (N_ORAN_BANT[0] <= n_oran
                                        <= N_ORAN_BANT[1])
    print(f"  dKelly {kelly_roi(h_t)-kelly_roi(a_t):+7.2%} | boot %90 "
          f"[{lo:+7.2%} .. {hi:+7.2%}] | N orani {n_oran:.2f}", flush=True)

    # --- KARAR (protokol §3) ---
    print("\n=== KARAR ===", flush=True)
    print(f"  Kalibrasyon ayagi: {'GECTI' if kalib_gecti else 'KALDI'} "
          f"({kapi['karar']})", flush=True)
    if plasebo_ok is not None:
        print(f"  Plasebo gecerliligi: {'OK' if plasebo_ok else 'IHLAL'}",
              flush=True)
    print(f"  ROI ayagi: {'GECTI' if roi_gecti else 'KALDI'} "
          f"(alt {lo:+.2%} >= {-DELTA_ROI:+.2%}? N orani {n_oran:.2f})",
          flush=True)
    kabul = kalib_gecti and roi_gecti and (plasebo_ok is not False)
    print(f"  SONUC: {'ADAY KABUL — Hakan onayi olmadan canliya BAGLANMAZ' if kabul else 'ADAY RED — yerlesik kalir'}",
          flush=True)


if __name__ == "__main__":
    main()
