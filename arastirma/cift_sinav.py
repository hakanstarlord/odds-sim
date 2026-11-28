"""CIFT SINAV (TARIHSEL KANIT ARACI): xG harmani vs Model A — 25 Tem 2026.

NOT (karsi-degerlendirme, 2026-07-25): Buradaki gecme kurali 25 Tem
sinavinin tarihsel reprodukisyonu icindir ve DEVREDILMISTIR — gercek
para karari icin gecerli kural raporlar/ileri_donem_sinav_protokolu
_2026-07-25.md + arastirma/ileri_donem_sinavi.py (tek yonlu %95,
10k bootstrap, delta marjli NI). Bu betik karar araci DEGILDIR.

PROTOKOL (kosulardan ONCE donduruldu; sonuc gorulup degistirilmez):
- Ligler: value.ACTIVE_LEAGUES (T1, E0, SP1, I1, F1, B1) — uretim evreni.
- Varyantlar: A + harman alfa {0.25, 0.5, 0.75, 1.0}; 28g yeniden egitim;
  piyasa blend'i 0.5 SABIT (degisen yalniz model tarafi).
- SINAV 1 (kalibrasyon, evrensel kriter): p_est = 0.5*model + 0.5*piyasa
  blend log-loss'u A'ya karsi dusuyor mu? 1x2 cok sinifli + totals binom;
  YALNIZ w>0 maclarinda (harmanin fiilen degistirdigi evren), lig + toplam.
- SINAV 2 (kapili ROI, uretim esdegeri): apply_gates + EV penceresi +
  aktif ligler + mac basina tek secim + slip — v1.6.6 metriginin aynisi.
  Ana metrik tek-secim Kelly ROI; fark icin mac-gunu kumeli bootstrap
  (1000 orneklem) %90 araligi.
- GECME KURALI (onceden yazildi): bir alfa adayi GECER ancak:
  (1) kalibrasyon: toplam 1x2 LL A'dan dusuk VE toplam totals LL A'dan
      buyuk degil;
  (2) kapili ROI: tek-secim Kelly ROI A'nin altina anlamli dusmuyor
      (bootstrap %90 araligi 0'i iceriyor veya fark > 0) VE ayak sayisi
      A'nin %70'inden az degil (499->38 coku dersi).
  Hicbir alfa gecmezse harman canliya BAGLANMAZ (Model A devam).

Kanit: data/roi_results_sinav.csv + data/roi_calib_sinav.csv (stable_merge,
variant kolonu). Kanonik roi_results.csv'ye DOKUNULMAZ.
"""

import time

import numpy as np
import pandas as pd

# repo kokunden calistirin: python arastirma/cift_sinav.py

from odds_sim import backtest, db, roi
from odds_sim.settle import SLIP_RATE
from odds_sim.value import ACTIVE_LEAGUES, MAX_EV

ALFALAR = (None, 0.25, 0.5, 0.75, 1.0)
BOOT_N = 1000
RNG = np.random.default_rng(2026_07_25)

conn = db.connect()

# --- Oran kapsami notu (protokol kaydi: sinav penceresi neyi goruyor?) ---
print("=== Kapanis orani kapsami (odds tablosu, fetched_at='closing') ===")
for lg in ACTIVE_LEAGUES:
    r = conn.execute(
        """SELECT COUNT(DISTINCT o.match_id), MIN(date(m.match_date)),
                  MAX(date(m.match_date))
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.fetched_at = 'closing'""", (lg,)).fetchone()
    print(f"  {lg:4s}: {r[0]:5d} mac  {r[1]} .. {r[2]}", flush=True)

# --- Kosular ---
tum_kayit, tum_calib = [], []
for lg in ACTIVE_LEAGUES:
    goals_df = backtest.load_league(conn, lg)
    for alfa in ALFALAR:
        t0 = time.time()
        rec, cal = roi.run_roi_backtest(conn, goals_df, lg,
                                        retrain_days=28, blend_alpha=alfa)
        et = "A" if alfa is None else f"harman{alfa:g}"
        print(f"{lg} {et:10s}: {len(rec):5d} bahis kaydi, {len(cal):5d} calib "
              f"({time.time()-t0:.0f}s)", flush=True)
        if not rec.empty:
            tum_kayit.append(rec)
        if not cal.empty:
            tum_calib.append(cal)

kayit = pd.concat(tum_kayit, ignore_index=True)
calib = pd.concat(tum_calib, ignore_index=True)

# kanit dosyalari (stable_merge; ayni olay yeniden kosuda cogalmaz)
for ad, df_, keys in (("roi_results_sinav.csv", kayit, roi.STABLE_RESULT_KEYS),
                      ("roi_calib_sinav.csv", calib, roi.STABLE_CALIB_KEYS)):
    yol = db.DB_PATH.parent / ad
    eski = pd.read_csv(yol) if yol.exists() else None
    m = roi.stable_merge(eski, df_, keys)
    m.to_csv(yol, index=False)
    print(f"kanit yazildi: {yol} ({len(m)} satir)", flush=True)

# --- SINAV 1: kalibrasyon (yalniz w>0 maclarinda, A ile ayni maclar) ---
print("\n=== SINAV 1: kalibrasyon (blend LL, yalniz harmanin degistirdigi "
      "maclar) ===", flush=True)
eps = 1e-12


def blend_ll(g, market):
    p = np.clip(0.5 * g["p_model"] + 0.5 * g["p_market"], eps, 1 - eps)
    if market == "1x2":
        return float(-np.log(p[g["won"].astype(bool)]).mean())
    y = g["won"].astype(float)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


s1 = []
for alfa in ALFALAR[1:]:
    et = f"harman{alfa:g}"
    h = calib[calib["variant"] == et]
    aktif_mac = set(h[h["w"] > 0]["match_id"])
    a = calib[(calib["variant"] == "A") & calib["match_id"].isin(aktif_mac)]
    hh = h[h["match_id"].isin(aktif_mac)]
    satir = {"alfa": alfa}
    for market in ("1x2", "totals"):
        ga, gh = a[a["market"] == market], hh[hh["market"] == market]
        satir[f"ll_a_{market}"] = blend_ll(ga, market)
        satir[f"ll_h_{market}"] = blend_ll(gh, market)
    s1.append(satir)
    print(f"  a={alfa}: 1x2 LL {satir['ll_a_1x2']:.4f} -> "
          f"{satir['ll_h_1x2']:.4f} ({satir['ll_h_1x2']-satir['ll_a_1x2']:+.4f}) | "
          f"totals LL {satir['ll_a_totals']:.4f} -> {satir['ll_h_totals']:.4f} "
          f"({satir['ll_h_totals']-satir['ll_a_totals']:+.4f})", flush=True)

# lig bazli 1x2 detayi (rapor icin)
print("\n  Lig bazli 1x2 blend LL (A -> harman, w>0 maclari):", flush=True)
for alfa in ALFALAR[1:]:
    et = f"harman{alfa:g}"
    h = calib[(calib["variant"] == et) & (calib["market"] == "1x2")]
    aktif_mac = set(h[h["w"] > 0]["match_id"])
    a = calib[(calib["variant"] == "A") & (calib["market"] == "1x2")
              & calib["match_id"].isin(aktif_mac)]
    h = h[h["match_id"].isin(aktif_mac)]
    parcalar = []
    for lg in ACTIVE_LEAGUES:
        ga, gh = a[a["league"] == lg], h[h["league"] == lg]
        if len(ga) == 0:
            continue
        parcalar.append(f"{lg} {blend_ll(gh, '1x2') - blend_ll(ga, '1x2'):+.4f}")
    print(f"    a={alfa}: " + "  ".join(parcalar), flush=True)


# --- SINAV 2: kapili ROI, uretim esdegeri tek-secim + slip ---
def uretim_gorunumu(df):
    g = roi.apply_gates(df)
    g = g[(g["ev"] <= MAX_EV + 1e-12) & g["league"].isin(ACTIVE_LEAGUES)]
    tek = roi.single_pick_per_match(g)
    slip = (tek["price"] * (1 - SLIP_RATE)).clip(lower=1.01)
    pnl = np.where(tek["won"], slip - 1.0, -1.0)
    return tek.assign(pnl_slip=pnl)


def kelly_roi(t):
    s = t["stake_kelly"].sum()
    return float((t["stake_kelly"] * t["pnl_slip"]).sum() / s) if s > 0 else 0.0


print("\n=== SINAV 2: kapili ROI (aktif ligler, tek secim, slip dahil) ===",
      flush=True)
gorunumler = {}
for alfa in ALFALAR:
    et = "A" if alfa is None else f"harman{alfa:g}"
    t = uretim_gorunumu(kayit[kayit["variant"] == et])
    gorunumler[et] = t
    print(f"  {et:10s}: {len(t):4d} ayak | duz {t['pnl_slip'].mean():+7.2%} | "
          f"kelly {kelly_roi(t):+7.2%} | isabet {t['won'].mean():5.1%} | "
          f"ort oran {t['price'].mean():4.2f}", flush=True)

# mac-gunu kumeli bootstrap: gunler ortak evren, her varyant o gun kendi
# bahislerini oynar; fark = harman - A (kelly ROI)
print(f"\n  Bootstrap ({BOOT_N} orneklem, gun kumeli, %90 aralik):", flush=True)
a_t = gorunumler["A"]
for alfa in ALFALAR[1:]:
    et = f"harman{alfa:g}"
    h_t = gorunumler[et]
    gunler = sorted(set(a_t["date"]) | set(h_t["date"]))
    a_gun = {g: t for g, t in a_t.groupby("date")}
    h_gun = {g: t for g, t in h_t.groupby("date")}
    farklar = []
    for _ in range(BOOT_N):
        sec = RNG.choice(gunler, size=len(gunler), replace=True)
        aa = pd.concat([a_gun[g] for g in sec if g in a_gun],
                       ignore_index=True) if any(g in a_gun for g in sec) else a_t.iloc[:0]
        hh = pd.concat([h_gun[g] for g in sec if g in h_gun],
                       ignore_index=True) if any(g in h_gun for g in sec) else h_t.iloc[:0]
        farklar.append(kelly_roi(hh) - kelly_roi(aa))
    lo, hi = np.percentile(farklar, [5, 95])
    ort = float(np.mean(farklar))
    print(f"  {et:10s}: dKelly {kelly_roi(h_t)-kelly_roi(a_t):+7.2%} | "
          f"boot ort {ort:+7.2%} [%90: {lo:+7.2%} .. {hi:+7.2%}] | "
          f"N {len(h_t)} vs A {len(a_t)} (oran {len(h_t)/max(1,len(a_t)):.2f})",
          flush=True)

print("\nCIFT SINAV KOSULARI BITTI", flush=True)
