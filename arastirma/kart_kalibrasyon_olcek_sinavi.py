"""Kart modeli M — kalibrasyon OLCEGI sinavi (ON-KAYITLI, 2026-09-06).

Protokol: raporlar/kart_kalibrasyon_olcek_onkayit_2026-09-06.md (bu betikle
AYNI commit'te; cipa = o commit). Soru: mu_gamma = base * (mu_ham/base)^gamma
buzulmesi (gamma in [0.3, 1]) ileriye donuk kesitte uc cizginin log-loss'unu
iyilestirir mi? gamma UYUM kumesinde (ilk iki test sezonu) izgarayla secilir,
HOLDOUT (son test sezonu) gorulmeden; karar holdout'ta: Delta ort <= -delta
VE ust95 < +delta -> GECER (gamma benimsenir), aksi KALIR (gamma = 1).

Uretim sinifi odds_sim.kart_model.KartModelM (olcek=1) ile yeniden oynatilir;
sabitler oradan gelir. IKI MOD: --evren-kontrol (sayac) / tam sinav.
Salt okur; yalniz kanit CSV + JSON yazar. Kosum (repo kokunden):
  PYTHONIOENCODING=utf-8 python arastirma/kart_kalibrasyon_olcek_sinavi.py --db data/ikinci_lig.db
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

from arastirma import ileri_donem_sinavi as ileri  # noqa: E402
from odds_sim import kart_model  # noqa: E402

PROTOKOL = "raporlar/kart_kalibrasyon_olcek_onkayit_2026-09-06.md"
VARSAYILAN_DB = "data/ikinci_lig.db"
VARSAYILAN_KANIT = "data/kart_kalibrasyon_olcek_2026-09-06.csv"
KARAR_LIGLERI = kart_model.KART_M_LEAGUES          # SP1, F1, P1
BILGI_LIGLERI = ("E0", "D1", "I1", "N1")
DELTA_CAL = ileri.DELTA_CAL
GUVEN = ileri.GUVEN
BOOT_N = ileri.BOOT_N
TOHUM = 20260906
RETRAIN_DAYS = 28
GAMMA_IZGARA = tuple(round(x, 2) for x in np.arange(0.30, 1.0001, 0.05))
LINES = kart_model.LINES


def konfig_ozeti() -> dict:
    ayarlar = {"delta_cal": DELTA_CAL, "guven": GUVEN, "boot_n": BOOT_N, "tohum": TOHUM,
               "retrain_days": RETRAIN_DAYS, "gamma_izgara": list(GAMMA_IZGARA),
               "karar_ligleri": list(KARAR_LIGLERI), "lines": list(LINES)}
    h = hashlib.sha256(json.dumps(ayarlar, sort_keys=True).encode())
    for yol in (KOK / PROTOKOL, Path(__file__), KOK / "odds_sim" / "kart_model.py"):
        try:
            h.update(yol.read_bytes())
        except OSError:
            h.update(b"?")
    return {"ayarlar": ayarlar, "sha256": h.hexdigest()}


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


def _ll(p: float, total: float, line: float) -> float:
    y = 1.0 if total > line else 0.0
    p = min(max(p, 1e-12), 1 - 1e-12)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)))


def oynat(df: pd.DataFrame, lig: str) -> pd.DataFrame:
    """OOS kesiti: her test maci icin base, mu_ham, k, total."""
    sezonlar = sorted(df["season"].dropna().unique())
    if len(sezonlar) < 3:
        return pd.DataFrame()
    test = df[df["season"].isin(sezonlar[2:])]
    kayit = []
    bas, son = test["match_date"].min(), test["match_date"].max()
    while bas <= son:
        bit = bas + timedelta(days=RETRAIN_DAYS)
        parca = test[(test["match_date"] >= bas) & (test["match_date"] < bit)]
        if len(parca):
            egitim = df[df["match_date"] < bas]
            if len(egitim) >= 50:
                m = kart_model.KartModelM(olcek=1.0).fit(egitim, as_of=bas)
                for r in parca.itertuples():
                    p = m.predict_total(r.home_team, r.away_team, d=r.d, ay=r.match_date.month)
                    kayit.append({"lig": lig, "season": r.season, "match_date": r.match_date,
                                  "total": float(r.y_h + r.y_a), "base": p["mu_base"],
                                  "mu_ham": p["mu_ham"], "k": m.k if m.k else np.nan})
        bas = bit
    return pd.DataFrame(kayit)


def ll_gamma(k: pd.DataFrame, gamma: float) -> np.ndarray:
    """Mac basina uc cizgi ortalama log-loss (gamma ile olceklenmis mu)."""
    mu = k["base"].to_numpy() * (k["mu_ham"].to_numpy() / k["base"].to_numpy()) ** gamma
    out = np.zeros(len(k))
    for i, (m_, kk, t) in enumerate(zip(mu, k["k"].to_numpy(), k["total"].to_numpy())):
        kk_ = None if not np.isfinite(kk) else float(kk)
        out[i] = np.mean([_ll(kart_model.p_over(m_, kk_, line), t, line) for line in LINES])
    return out


def kume_bootstrap(fark: np.ndarray, kume: np.ndarray, rng: np.random.Generator) -> dict:
    kodlar, idx = np.unique(kume, return_inverse=True)
    top = np.bincount(idx, weights=fark, minlength=len(kodlar))
    say = np.bincount(idx, minlength=len(kodlar)).astype(float)
    K = len(kodlar)
    orn = np.empty(BOOT_N)
    for i in range(0, BOOT_N, 1000):
        w = rng.multinomial(K, np.full(K, 1.0 / K), size=min(1000, BOOT_N - i))
        orn[i:i + len(w)] = (w @ top) / (w @ say)
    return {"n": int(len(fark)), "kume": int(K), "ort": float(fark.mean()),
            "ust95": ileri.tek_yonlu_ust_sinir(orn, GUVEN),
            "aralik90": (float(np.percentile(orn, 5)), float(np.percentile(orn, 95)))}


def kalibrasyon(k: pd.DataFrame, gamma: float) -> str:
    mu = k["base"].to_numpy() * (k["mu_ham"].to_numpy() / k["base"].to_numpy()) ** gamma
    p = np.array([kart_model.p_over(m_, None if not np.isfinite(kk) else float(kk), 4.5)
                  for m_, kk in zip(mu, k["k"].to_numpy())])
    y = (k["total"].to_numpy() > 4.5).astype(float)
    kutu = pd.qcut(p, 4, labels=False, duplicates="drop")
    d = pd.DataFrame({"p": p, "y": y, "q": kutu}).groupby("q").agg(t=("p", "mean"), g=("y", "mean"), n=("p", "size"))
    return " | ".join(f"{r.t:.2f}->{r.g:.2f} (n={int(r.n)})" for r in d.itertuples())


def evren_kontrol(con, ligler) -> None:
    print("EVREN KONTROLU - yalniz sayaclar (fit yok, sonuc buyuklugu yok)")
    for lig in ligler:
        df = kart_model.load_kart_verisi(con, lig)
        sez = sorted(df["season"].dropna().unique()) if len(df) else []
        if len(sez) < 3:
            print(f"  {lig}: veri yok ya da < 3 sezon - atlandi")
            continue
        test = df[df["season"].isin(sez[2:])]
        print(f"  {lig}: sezon {sez} | mac {len(df)} | uyum {sez[2:-1]} ({int(test['season'].isin(sez[2:-1]).sum())} mac) "
              f"| holdout {sez[-1]} ({int((test['season'] == sez[-1]).sum())} mac)")


def tam_sinav(con, ligler, kanit: Path) -> int:
    konfig = konfig_ozeti()
    print("KONFIG SHA-256:", konfig["sha256"])
    print("Sabitler:", json.dumps(konfig["ayarlar"], ensure_ascii=True))
    rng = np.random.default_rng(TOHUM)
    sonuc: dict[str, float] = {}
    tum = []
    for lig in ligler:
        df = kart_model.load_kart_verisi(con, lig)
        k = oynat(df, lig)
        if k.empty:
            print(f"\n##### {lig}: evren kurulamadi - atlandi")
            continue
        tum.append(k)
        sez = sorted(k["season"].unique())
        uyum, hold = k[k["season"].isin(sez[:-1])], k[k["season"] == sez[-1]]
        if len(uyum) < 100 or len(hold) < 100:
            print(f"\n##### {lig}: uyum {len(uyum)} / holdout {len(hold)} - VERI-YETERSIZ")
            continue
        skor = {g: float(ll_gamma(uyum, g).mean()) for g in GAMMA_IZGARA}
        g_star = min(skor, key=skor.get)
        ll1, llg = ll_gamma(hold, 1.0), ll_gamma(hold, g_star)
        kume = (hold["lig"].astype(str) + "|" + hold["match_date"].astype(str)).to_numpy()
        b = kume_bootstrap(llg - ll1, kume, rng)
        karar = "GECER" if (b["ort"] <= -DELTA_CAL and b["ust95"] < DELTA_CAL) else "KALIR"
        rol = "KARAR" if lig in KARAR_LIGLERI else "bilgi"
        print(f"\n##### {lig} [{rol}]: uyum {len(uyum)} mac ({sez[:-1]}), holdout {len(hold)} ({sez[-1]})")
        print("  uyum log-loss (gamma): " + " ".join(f"{g:.2f}:{s:.4f}" for g, s in skor.items()))
        print(f"  gamma* = {g_star:.2f} | holdout LL 1.00 {ll1.mean():.4f} -> {g_star:.2f} {llg.mean():.4f}")
        print(f"  Delta(gamma*-1) ort {b['ort']:+.5f} ust95 {b['ust95']:+.5f} %90 [{b['aralik90'][0]:+.5f}, {b['aralik90'][1]:+.5f}] "
              f"(n={b['n']}, kume={b['kume']})")
        print(f"  kalibrasyon 4.5 holdout ham : {kalibrasyon(hold, 1.0)}")
        print(f"  kalibrasyon 4.5 holdout gamma*: {kalibrasyon(hold, g_star)}")
        print(f"  HUKUM: {karar}" + (f" -> KALIBRASYON_OLCEK['{lig}'] = {g_star:.2f}" if karar == "GECER" and rol == "KARAR" else ""))
        if karar == "GECER" and rol == "KARAR" and g_star < 1.0:
            sonuc[lig] = float(g_star)
    if not tum:
        print("Metrik HESAPLANMADI: hicbir ligde evren kurulamadi.")
        print("SONUC: incomplete")
        return 0
    kanit.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(tum, ignore_index=True).to_csv(kanit, index=False)
    (kanit.with_suffix(".json")).write_text(json.dumps(sonuc, indent=1), encoding="utf-8")
    print(f"\nKanit: {kanit} | KALIBRASYON_OLCEK adaylari: {json.dumps(sonuc)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=VARSAYILAN_DB)
    ap.add_argument("--ligler", nargs="+", default=list(KARAR_LIGLERI) + list(BILGI_LIGLERI))
    ap.add_argument("--kanit", default=VARSAYILAN_KANIT)
    ap.add_argument("--evren-kontrol", action="store_true")
    args = ap.parse_args()
    con = _conn(args.db)
    try:
        if args.evren_kontrol:
            evren_kontrol(con, args.ligler)
            return 0
        return tam_sinav(con, args.ligler, Path(args.kanit))
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
