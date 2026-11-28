"""D1 xG çift sınavı — canlı harman (α=0,5) Bundesliga'da 25 Temmuz kuralını
geçiyor mu? (2026-09-05, Hakan: "xG çift sınavı önce")

ÖN-KAYIT: raporlar/d1_xg_cift_sinavi_2026-09-05.md (§1-§3 koşumdan ÖNCE).
Kalıp: arastirma/cift_sinav.py (25 Tem 2026 kuralı, birebir) + izole ölçüm
DB (arastirma/ikinci_lig_kapi_sinavi.py, data/ikinci_lig.db) + gerçek
kapanış yükleyicisi (arastirma/y09_gercek_kapanis.py).

    python arastirma/d1_xg_cift_sinavi.py --xg-doldur   # Understat Bundesliga 2021-2025
    python arastirma/d1_xg_cift_sinavi.py --kos

Kanonik defter, üretim DB, kapı sabitleri ve LIVE_XG_ALPHA DOKUNULMAZ.
`xg.UNDERSTAT_LEAGUES`'e "D1" yalnız bu süreç içinde eklenir (araştırma
kancası); üretim bağlantısı ancak GEÇER kararıyla ve ayrı commit'le.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

KOK = Path(__file__).resolve().parent.parent
os.environ.setdefault("ODDS_DB_PATH", str(KOK / "data" / "ikinci_lig.db"))

from odds_sim import backtest, db, roi, xg  # noqa: E402
from odds_sim.settle import SLIP_RATE  # noqa: E402
from odds_sim.value import MAX_EV, MAX_PRICE_1X2, MAX_PRICE_TOTALS  # noqa: E402

LIG = "D1"
SEZON_TAVANI = "2526"
ALFALAR: tuple[float | None, ...] = (None, 0.5, 0.25)   # A, birincil, gölge
BOOT_N = 10_000
SEED = 20260905
# C_ANAHTAR yalniz TOTALS varyant secimini tanimlar ve kosum gunundeki
# haliyle DOKUNULMADI. 1X2 kolunun korunmasi kapanis_yukle icindeki
# TEKRAR-URETILEBILIRLIK ONARIMI'na baglidir (2026-09-07) ve o onarim
# roi.KAPANIS_BUROLARI | roi.BEKLEYEN_BUROLAR'dan TURER.
C_ANAHTAR = {"maxc", "avgc", "b365c"}
ESLESME_ESIGI = 0.95      # ön-kayıt §2.1: sezon başına Understat eşleşme oranı
DELTA_CAL = 0.0005        # ileri dönem protokolü (bilgi ölçüsü)
DELTA_ROI = 0.015         # 1,5 puan
UNDERSTAT_SEZONLAR = range(2021, 2026)


# --------------------------------------------------------------------------
def xg_doldur() -> None:
    conn = db.connect()
    db.init_db(conn)
    xg.UNDERSTAT_LEAGUES["D1"] = "Bundesliga"   # yalnız bu süreçte
    toplam_ok = True
    for sezon in UNDERSTAT_SEZONLAR:
        st = xg.fetch_understat(conn, LIG, sezon)
        kod = f"{sezon % 100:02d}{(sezon + 1) % 100:02d}"
        n_mac, n_xg = conn.execute(
            """SELECT COUNT(*), SUM(xg_h IS NOT NULL) FROM matches
               WHERE league = ? AND season = ?""", (LIG, kod)).fetchone()
        oran = (n_xg or 0) / n_mac if n_mac else 0.0
        durum = "ok" if oran >= ESLESME_ESIGI else "ESIK ALTI"
        toplam_ok &= oran >= ESLESME_ESIGI
        print(f"  Understat {sezon} -> sezon {kod}: {st} | xG'li maç "
              f"{n_xg}/{n_mac} (%{100 * oran:.1f}) {durum}", flush=True)
        time.sleep(2.0)
    print("\nKAPSAM", "ÖN-KAYIT EŞİĞİNİ SAĞLIYOR — sınav koşulabilir" if toplam_ok
          else "EŞİK ALTI — sınav KOŞULMAZ, önce köprü düzeltilir")


# --------------------------------------------------------------------------
def kapanis_yukle(conn, league: str) -> dict:
    """Gerçek kapanış varyantı (y09_gercek_kapanis birebir): totals'ta yalnız
    C anahtarları, avgc -> bet365 referansı, maxc en iyi. 1X2'de kapanış
    (`c`) ve bekleyen (`*fd`) anahtarlar DÜŞER (pre-closing kalır)."""
    rows = conn.execute(
        """SELECT o.match_id, o.market, o.bookmaker, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.fetched_at = 'closing'""", (league,)).fetchall()
    out: dict = {}
    for mid, market, book, outcome, price in rows:
        # TEKRAR-URETILEBILIRLIK ONARIMI (2026-09-07) — evren DEGISMEDI:
        # bu kosum 2026-09-05'te, 09-06 arsiv dolumundan ve 09-07 Adim 0'dan
        # ONCE yapildi; o gun 1x2'de c'li ve `*fd` anahtar YOKTU. Market
        # kapisi yalniz totals'i suzdugu icin 1x2 kolu bugun onlari alirdi.
        if book in roi.BEKLEYEN_BUROLAR:
            continue
        if market != "totals" and book in roi.KAPANIS_BUROLARI:
            continue
        if market == "totals":
            if book not in C_ANAHTAR:
                continue
            if book == "avgc":
                book = "bet365"
        out.setdefault(mid, {}).setdefault(market, {}).setdefault(book, {})[outcome] = price
    return out


def blend_ll(g: pd.DataFrame, market: str) -> float:
    eps = 1e-12
    p = np.clip(0.5 * g["p_model"] + 0.5 * g["p_market"], eps, 1 - eps)
    if market == "1x2":
        return float(-np.log(p[g["won"].astype(bool)]).mean())
    y = g["won"].astype(float)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def satir_ll(g: pd.DataFrame, market: str) -> pd.Series:
    """Satır bazında blend log-loss (δ-NI bootstrap'ı için)."""
    eps = 1e-12
    p = np.clip(0.5 * g["p_model"] + 0.5 * g["p_market"], eps, 1 - eps)
    if market == "1x2":
        g = g[g["won"].astype(bool)]
        p = np.clip(0.5 * g["p_model"] + 0.5 * g["p_market"], eps, 1 - eps)
        return pd.Series(-np.log(p), index=g.index)
    y = g["won"].astype(float)
    return pd.Series(-(y * np.log(p) + (1 - y) * np.log(1 - p)), index=g.index)


def uretim_gorunumu(df: pd.DataFrame, yalniz_1x2: bool = False) -> pd.DataFrame:
    """25 Tem kuralı: shin + fiyat tavanları + EV tavanı + tek seçim + slip.
    D1 ölçüm için totals-listeli sayılır (ön-kayıt §2.3)."""
    g = df[df["devig"] == "shin"]
    ok = (g["market"] == "1x2") & (g["price"] <= MAX_PRICE_1X2)
    if not yalniz_1x2:
        ok |= (g["market"] == "totals") & (g["price"] <= MAX_PRICE_TOTALS)
    g = g[ok & (g["ev"] <= MAX_EV + 1e-12)]
    if g.empty:
        return g.assign(pnl_slip=pd.Series(dtype=float))
    tek = roi.single_pick_per_match(g)
    slip = (tek["price"] * (1 - SLIP_RATE)).clip(lower=1.01)
    pnl = np.where(tek["won"], slip - 1.0, -1.0)
    return tek.assign(pnl_slip=pnl)


def kelly_roi(t: pd.DataFrame) -> float:
    s = t["stake_kelly"].sum()
    return float((t["stake_kelly"] * t["pnl_slip"]).sum() / s) if s > 0 else 0.0


def fark_bootstrap(a_t: pd.DataFrame, h_t: pd.DataFrame, rng) -> np.ndarray:
    """Kelly ROI farkı (harman − A), gün-kümeli, vektörlü 10k."""
    gunler = sorted(set(a_t["date"]) | set(h_t["date"]))
    idx = {g: i for i, g in enumerate(gunler)}
    def toplam(t):
        pay = np.zeros(len(gunler))
        payda = np.zeros(len(gunler))
        for g, d in t.groupby("date"):
            pay[idx[g]] = (d["stake_kelly"] * d["pnl_slip"]).sum()
            payda[idx[g]] = d["stake_kelly"].sum()
        return pay, payda
    pa, sa = toplam(a_t)
    ph, sh = toplam(h_t)
    sec = rng.integers(0, len(gunler), size=(BOOT_N, len(gunler)))
    def oran(pay, payda):
        p = pay[sec].sum(axis=1)
        s = payda[sec].sum(axis=1)
        return np.where(s > 0, p / np.where(s > 0, s, 1.0), 0.0)
    return oran(ph, sh) - oran(pa, sa)


def ll_fark_bootstrap(a: pd.DataFrame, h: pd.DataFrame, market: str, rng) -> np.ndarray:
    """(harman − A) satır-bazlı LL farkının gün-kümeli ortalaması, 10k."""
    la = satir_ll(a, market)
    lh = satir_ll(h, market)
    ma = a.loc[la.index, ["match_id", "date"]].assign(ll=la.values)
    mh = h.loc[lh.index, ["match_id", "date"]].assign(ll=lh.values)
    m = ma.merge(mh, on="match_id", suffixes=("_a", "_h"))
    m["fark"] = m["ll_h"] - m["ll_a"]
    gun = m.groupby("date_a").agg(fark=("fark", "sum"), n=("fark", "size"))
    return roi._gun_kumeli_oran(gun["fark"].to_numpy(), gun["n"].to_numpy(dtype=float),
                                rng, BOOT_N)


# --------------------------------------------------------------------------
def kos() -> None:
    conn = db.connect()
    goals = backtest.load_league(conn, LIG)          # D1 + D1B havuzu
    goals = goals[goals["season"].isna() | (goals["season"] <= SEZON_TAVANI)]
    n_xg = int(goals[goals["league"] == LIG]["xg_h"].notna().sum())
    print(f"Havuz {len(goals)} maç; D1 xG'li {n_xg}/{int((goals['league'] == LIG).sum())}")
    if n_xg == 0:
        print("xG yok — önce --xg-doldur")
        return

    orj = roi._load_closing
    roi._load_closing = kapanis_yukle
    kayitlar, calibler = [], []
    try:
        for alfa in ALFALAR:
            t0 = time.time()
            rec, cal = roi.run_roi_backtest(conn, goals, LIG, retrain_days=28,
                                            blend_alpha=alfa)
            et = "A" if alfa is None else f"harman{alfa:g}"
            w_pos = int((cal["w"] > 0).sum()) if not cal.empty else 0
            print(f"  {et:10s}: {len(rec)} bahis, {len(cal)} calib, w>0 satır {w_pos} "
                  f"({time.time() - t0:.0f}s)", flush=True)
            kayitlar.append(rec)
            calibler.append(cal)
    finally:
        roi._load_closing = orj
    kayit = pd.concat(kayitlar, ignore_index=True)
    calib = pd.concat(calibler, ignore_index=True)
    veri = KOK / "data"
    kayit.to_csv(veri / "roi_d1_xg.csv", index=False)
    calib.to_csv(veri / "roi_calib_d1_xg.csv", index=False)
    print(f"Kanıt: roi_d1_xg.csv ({len(kayit)}), roi_calib_d1_xg.csv ({len(calib)})")

    rng = np.random.default_rng(SEED)
    karar: dict[str, dict] = {}
    print("\n=== SINAV 1: kalibrasyon (blend LL, yalnız w>0 maçları; negatif = harman iyi) ===")
    for alfa in ALFALAR[1:]:
        et = f"harman{alfa:g}"
        h = calib[calib["variant"] == et]
        aktif = set(h[h["w"] > 0]["match_id"])
        a = calib[(calib["variant"] == "A") & calib["match_id"].isin(aktif)]
        hh = h[h["match_id"].isin(aktif)]
        s = {}
        for market in ("1x2", "totals"):
            ga, gh = a[a["market"] == market], hh[hh["market"] == market]
            s[market] = (blend_ll(ga, market), blend_ll(gh, market))
            ni = ll_fark_bootstrap(ga, gh, market, rng)
            s[f"ni_{market}"] = float(np.percentile(ni, 95))
        gecti1 = (s["1x2"][1] < s["1x2"][0]) and (s["totals"][1] <= s["totals"][0])
        karar[et] = {"sinav1": gecti1, **s}
        print(f"  {et}: w>0 maç {len(aktif)} | 1x2 LL {s['1x2'][0]:.4f} -> {s['1x2'][1]:.4f} "
              f"({s['1x2'][1] - s['1x2'][0]:+.4f}) | totals LL {s['totals'][0]:.4f} -> "
              f"{s['totals'][1]:.4f} ({s['totals'][1] - s['totals'][0]:+.4f}) | "
              f"{'GEÇTİ' if gecti1 else 'KALDI'} | δ-NI üst sınır(%95) 1x2 {s['ni_1x2']:+.5f} "
              f"totals {s['ni_totals']:+.5f} (eşik +{DELTA_CAL})")
        # sezon bazlı detay (bilgi)
        for sez, g in hh[hh["market"] == "1x2"].groupby(hh["date"].str[:4]):
            ga = a[(a["market"] == "1x2") & (a["date"].str[:4] == sez)]
            print(f"     yıl {sez}: 1x2 {blend_ll(gh := g, '1x2') - blend_ll(ga, '1x2'):+.4f} (n={len(gh)})")

    print("\n=== SINAV 2: kapılı ROI (D1, 1X2 ≤2,00 + totals ≤2,50, tek seçim, slip) ===")
    gor = {("A" if a is None else f"harman{a:g}"): uretim_gorunumu(
        kayit[kayit["variant"] == ("A" if a is None else f"harman{a:g}")]) for a in ALFALAR}
    gor1 = {("A" if a is None else f"harman{a:g}"): uretim_gorunumu(
        kayit[kayit["variant"] == ("A" if a is None else f"harman{a:g}")], yalniz_1x2=True)
        for a in ALFALAR}
    for et, t in gor.items():
        print(f"  {et:10s}: {len(t):4d} ayak | düz {t['pnl_slip'].mean():+7.2%} | "
              f"kelly {kelly_roi(t):+7.2%} | isabet {t['won'].mean():5.1%} | "
              f"ort oran {t['price'].mean():4.2f} | 1X2-tek: {len(gor1[et])} ayak "
              f"kelly {kelly_roi(gor1[et]):+7.2%}")
    a_t = gor["A"]
    for alfa in ALFALAR[1:]:
        et = f"harman{alfa:g}"
        h_t = gor[et]
        f = fark_bootstrap(a_t, h_t, rng)
        lo, hi = np.percentile(f, [5, 95])
        alt95 = float(np.percentile(f, 5))
        dk = kelly_roi(h_t) - kelly_roi(a_t)
        oran_n = len(h_t) / max(1, len(a_t))
        gecti2 = ((lo <= 0 <= hi) or dk > 0) and oran_n >= 0.70
        karar[et].update({"sinav2": gecti2, "dkelly": dk, "lo": lo, "hi": hi,
                          "oran_n": oran_n, "roi_alt95": alt95})
        f1 = fark_bootstrap(gor1["A"], gor1[et], rng) if len(gor1[et]) and len(gor1["A"]) else np.zeros(1)
        print(f"  {et:10s}: dKelly {dk:+7.2%} | boot [%90: {lo:+7.2%} .. {hi:+7.2%}] | "
              f"N {len(h_t)} vs A {len(a_t)} (oran {oran_n:.2f}) | {'GEÇTİ' if gecti2 else 'KALDI'} | "
              f"δ-NI alt sınır(%95) {alt95:+.2%} (eşik −{DELTA_ROI:.1%}) | "
              f"1X2-tek dKelly {kelly_roi(gor1[et]) - kelly_roi(gor1['A']):+.2%} "
              f"[%90 {np.percentile(f1, 5):+.2%} .. {np.percentile(f1, 95):+.2%}]")

    print("\n=== KARAR (25 Temmuz kuralı; α=0,5 birincil) ===")
    for et, k in karar.items():
        print(f"  {et}: Sınav1 {'GEÇTİ' if k['sinav1'] else 'KALDI'} | Sınav2 "
              f"{'GEÇTİ' if k.get('sinav2') else 'KALDI'} → "
              f"{'GEÇER' if k['sinav1'] and k.get('sinav2') else 'KALIR'}"
              + ("  [gölge, karar değeri yok]" if et == "harman0.25" else ""))
    print("\nKanonik defter, üretim DB, kapı sabitleri ve LIVE_XG_ALPHA DOKUNULMADI.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--xg-doldur", action="store_true")
    ap.add_argument("--kos", action="store_true")
    a = ap.parse_args()
    if a.xg_doldur:
        xg_doldur()
    if a.kos:
        kos()
    if not (a.xg_doldur or a.kos):
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
