"""H2 — FIKSTUR BAGLAMI CIFT SINAVI (28 Tem 2026).

PROTOKOL: raporlar/h2_fikstur_baglami_protokol_2026-07-28.md — KOSULMADAN
ONCE DONDURULDU. Bu betik protokolu uygular; sonuc gorulup protokol
degistirilirse sinav gecersizdir.

Taban   : harman0.5 (CANLI yapilandirma: Dixon-Coles + xG Model B, a=0.5)
Adaylar : +S1 (rest) | +S2 (rest+midweek) | +S3 (rest+midweek+congestion)
Plasebo : +P0 (rest takvim haftasi icinde permute)

GECME KURALI (protokol §7):
  1. Kalibrasyon: toplam 1x2 blend LL tabandan DUSUK VE totals LL tabandan
     BUYUK DEGIL (yalniz H2'nin fiilen degistirdigi maclarda)
  2. Kapili ROI: tek-secim Kelly ROI tabanin anlamli altina dusmuyor
     (bootstrap %90 araligi 0'i iceriyor VEYA fark > 0) VE ayak sayisi
     tabanin %70'inden az degil
  3. Plasebo P0 kalibrasyon kapisindan GECMIYOR (gecerse duzenek bozuk,
     tum sonuclar iptal)

Kanit: data/roi_results_h2.csv + data/roi_calib_h2.csv. Kanonik
roi_results.csv ve xG sinav dosyalarina DOKUNULMAZ.
"""

import time

import numpy as np
import pandas as pd

from odds_sim import backtest, db, roi
from odds_sim.fixture_model import (SPECS, FixtureContext, PlaceboContext,
                                    universe_frame)
from odds_sim.model import LIVE_XG_ALPHA
from odds_sim.settle import SLIP_RATE
from odds_sim.value import ACTIVE_LEAGUES, MAX_EV

BOOT_N = 1000
RNG = np.random.default_rng(2026_07_28)
EPS = 1e-12


def blend_ll(g: pd.DataFrame, market: str) -> float:
    p = np.clip(0.5 * g["p_model"] + 0.5 * g["p_market"], EPS, 1 - EPS)
    if market == "1x2":
        return float(-np.log(p[g["won"].astype(bool)]).mean())
    y = g["won"].astype(float)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def uretim_gorunumu(df: pd.DataFrame) -> pd.DataFrame:
    """cift_sinav.py ile AYNI uretim esdegeri gorunum (v1.6.6 metrigi)."""
    g = roi.apply_gates(df)
    g = g[(g["ev"] <= MAX_EV + 1e-12) & g["league"].isin(ACTIVE_LEAGUES)]
    tek = roi.single_pick_per_match(g)
    slip = (tek["price"] * (1 - SLIP_RATE)).clip(lower=1.01)
    return tek.assign(pnl_slip=np.where(tek["won"], slip - 1.0, -1.0))


def kelly_roi(t: pd.DataFrame) -> float:
    s = t["stake_kelly"].sum()
    return float((t["stake_kelly"] * t["pnl_slip"]).sum() / s) if s > 0 else 0.0


def main() -> None:
    conn = db.connect()
    ctx = FixtureContext()

    # --- Kapsam raporu: fikstur verisi kac takim-maci goruyor? ---
    print("=== FIKSTUR VERISI KAPSAMI ===", flush=True)
    kaps = []
    for lg in ACTIVE_LEAGUES:
        d = backtest.load_league(conn, lg)
        u = universe_frame(d)
        bilinen = sum(1 for t in u["team"] if ctx.known(t))
        rest_var = sum(1 for t, dt in zip(u["team"], u["date"])
                       if ctx.rest(t, dt) is not None)
        kaps.append((lg, len(u), bilinen, rest_var))
        print(f"  {lg:4s}: {len(u):6,d} takim-mac | fikstur tablosunda "
              f"%{100*bilinen/len(u):5.1f} | rest hesaplanabilir "
              f"%{100*rest_var/len(u):5.1f}", flush=True)

    # --- Kosular ---
    varyantlar: list[tuple[str, tuple | None]] = [("taban", None)]
    for kod, spec in SPECS.items():
        varyantlar.append((kod, (kod, spec, ctx)))

    tum_kayit, tum_calib = [], []
    for lg in ACTIVE_LEAGUES:
        goals_df = backtest.load_league(conn, lg)
        placebo = PlaceboContext(ctx, universe_frame(goals_df))
        lig_varyant = varyantlar + [("P0", ("P0", SPECS["S1"], placebo))]
        for kod, fx in lig_varyant:
            t0 = time.time()
            rec, cal = roi.run_roi_backtest(conn, goals_df, lg, retrain_days=28,
                                            blend_alpha=LIVE_XG_ALPHA, fixture=fx)
            print(f"{lg} {kod:6s}: {len(rec):5d} bahis, {len(cal):5d} calib "
                  f"({time.time()-t0:.0f}s)", flush=True)
            if not rec.empty:
                tum_kayit.append(rec)
            if not cal.empty:
                tum_calib.append(cal)

    kayit = pd.concat(tum_kayit, ignore_index=True)
    calib = pd.concat(tum_calib, ignore_index=True)

    for ad, df_, keys in (("roi_results_h2.csv", kayit, roi.STABLE_RESULT_KEYS),
                          ("roi_calib_h2.csv", calib, roi.STABLE_CALIB_KEYS)):
        yol = db.DB_PATH.parent / ad
        eski = pd.read_csv(yol) if yol.exists() else None
        m = roi.stable_merge(eski, df_, keys)
        m.to_csv(yol, index=False)
        print(f"kanit yazildi: {yol} ({len(m)} satir)", flush=True)

    taban_et = f"harman{LIVE_XG_ALPHA:g}"

    # --- H2'nin FIILEN degistirdigi maclar (protokol §5) ---
    mac_tarih = dict(conn.execute(
        "SELECT id, date(match_date) FROM matches").fetchall())
    mac_tak = {mid: (h, a) for mid, h, a in conn.execute(
        "SELECT id, home_team, away_team FROM matches").fetchall()}

    def h2_aktif(mid: int) -> bool:
        d = mac_tarih.get(mid)
        th = mac_tak.get(mid)
        if d is None or th is None:
            return False
        for t in th:
            r = ctx.rest(t, d)
            if r is not None and abs(r - 7.0) > 1e-9:
                return True
        return False

    aktif = {mid for mid in calib["match_id"].unique() if h2_aktif(mid)}
    print(f"\nH2 aktif mac sayisi: {len(aktif):,} / "
          f"{calib['match_id'].nunique():,} "
          f"(%{100*len(aktif)/max(1,calib['match_id'].nunique()):.1f})", flush=True)

    # --- SINAV 1: kalibrasyon ---
    print("\n=== SINAV 1: KALIBRASYON (blend LL, H2 aktif maclar) ===", flush=True)
    s1 = {}
    a_all = calib[calib["variant"] == taban_et]
    for kod, _ in varyantlar[1:] + [("P0", None)]:
        et = f"{taban_et}+{kod}"
        h = calib[(calib["variant"] == et) & calib["match_id"].isin(aktif)]
        a = a_all[a_all["match_id"].isin(aktif)]
        satir = {}
        for market in ("1x2", "totals"):
            ga, gh = a[a["market"] == market], h[h["market"] == market]
            if len(ga) == 0 or len(gh) == 0:
                satir[market] = None
                continue
            la_, lh_ = blend_ll(ga, market), blend_ll(gh, market)
            satir[market] = (la_, lh_, lh_ - la_)
        s1[kod] = satir
        p1 = satir["1x2"]
        p2 = satir["totals"]
        print(f"  {kod:3s}: 1x2 {p1[0]:.4f} -> {p1[1]:.4f} ({p1[2]:+.4f})"
              f" | totals {p2[0]:.4f} -> {p2[1]:.4f} ({p2[2]:+.4f})", flush=True)

    # --- SINAV 2: kapili ROI ---
    print("\n=== SINAV 2: KAPILI ROI (aktif ligler, tek secim, slip) ===",
          flush=True)
    gor = {}
    for kod, _ in [("taban", None)] + varyantlar[1:] + [("P0", None)]:
        et = taban_et if kod == "taban" else f"{taban_et}+{kod}"
        t = uretim_gorunumu(kayit[kayit["variant"] == et])
        gor[kod] = t
        print(f"  {kod:6s}: {len(t):4d} ayak | duz {t['pnl_slip'].mean():+7.2%} | "
              f"kelly {kelly_roi(t):+7.2%} | isabet {t['won'].mean():5.1%} | "
              f"ort oran {t['price'].mean():4.2f}", flush=True)

    a_t = gor["taban"]
    print(f"\n  Bootstrap ({BOOT_N} orneklem, mac-gunu kumeli, %90 aralik):",
          flush=True)
    boot = {}
    for kod in [k for k, _ in varyantlar[1:]] + ["P0"]:
        h_t = gor[kod]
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
        boot[kod] = (lo, hi, float(np.mean(farklar)))
        print(f"  {kod:6s}: dKelly {kelly_roi(h_t)-kelly_roi(a_t):+7.2%} | "
              f"boot ort {np.mean(farklar):+7.2%} [%90: {lo:+7.2%} .. {hi:+7.2%}] | "
              f"N {len(h_t)} vs taban {len(a_t)} "
              f"(oran {len(h_t)/max(1,len(a_t)):.2f})", flush=True)

    # --- GECME KURALI (protokol §7) ---
    print("\n=== GECME KURALI DEGERLENDIRMESI ===", flush=True)
    p0 = s1["P0"]
    p0_gecti = (p0["1x2"][2] < 0) and (p0["totals"][2] <= 0)
    print(f"  PLASEBO P0 kalibrasyon kapisi: "
          f"{'GECTI -> DUZENEK BOZUK, TUM SONUCLAR IPTAL' if p0_gecti else 'gecmedi (beklenen)'}",
          flush=True)

    for kod in [k for k, _ in varyantlar[1:]]:
        st = s1[kod]
        kal = (st["1x2"][2] < 0) and (st["totals"][2] <= 0)
        lo, hi, _ = boot[kod]
        n_oran = len(gor[kod]) / max(1, len(a_t))
        d = kelly_roi(gor[kod]) - kelly_roi(a_t)
        roi_ok = ((lo <= 0 <= hi) or d > 0) and n_oran >= 0.70
        sonuc = "GECTI" if (kal and roi_ok and not p0_gecti) else "KALDI"
        print(f"  {kod}: kalibrasyon {'OK' if kal else 'RED'} | "
              f"ROI {'OK' if roi_ok else 'RED'} (N orani {n_oran:.2f}) "
              f"-> {sonuc}", flush=True)

    print("\nH2 SINAVI BITTI", flush=True)


if __name__ == "__main__":
    main()
