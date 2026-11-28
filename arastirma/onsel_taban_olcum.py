"""ONSEL TABAN OLCUMU: soguk-baslangic bugun ne kadara mal oluyor? (2026-08-08)

Yol haritasi 3 (sezon basi Bayesyen onseller) icin KOSUM ONCESI taban:
aday mekanizma tasarlanmadan, mevcut sistemin az-verili takimlardaki
davranisi olculur. Iki olcum:

M1 — SOGUK-BASLANGIC MALIYETI (uretim esdegeri yuruyen pencere):
  backtest.run_backtest ile ayni sema (sezon[2:] test, 28 gunde bir fit,
  feeder havuzlu cerceve, lig bazli xi). Her test maci, tahmin anindaki
  egitim cercevesinde iki takimin MAC SAYISINA gore kovalanir:
    kova 0     = en az bir takim hic yok (fallback; kupon disi ama panelde)
    kova 1-3   = MLE cok az gozlemle serbest — su an HICBIR koruma yok,
                 kupon akisina girer (asil mali risk sinifi)
    kova 4+    = giderek yerlesik
  Cikti: kova bashina mac sayisi, pay ve ortalama log-loss (lig + havuz).
  Ek olarak her satira xi-agirlikli efektif gozlem toplami yazilir
  (aday tasarimda onsel gucu secimi icin; kova anahtari ham sayidir).

M2 — YENI GELEN YAKINSAMASI (onsel ortalamasinin yeri):
  Havuzlu cercevede ILK maci sezon s'te olan ve o sezon UST ligde oynayan
  takimlar (gercek soguk-baslangiclar; feeder gecmisi olan terfiler bilerek
  DISARIDA — onlar zaten havuzla derecelenir). Sezon sonu fitinde net guc
  (hucum - savunma) yuzdelik dilimi kaydedilir. Mevcut varsayilan
  (hucum q15 / savunma q85) yeni gelenlerin GERCEK yakinsama dagilimiyla
  karsilastirilir. Genis evren (aktif + aday ligler): yeni gelen orneklemi
  buyusun diye.

Kanit dosyalari: data/onsel_taban_maliyet.csv, data/onsel_taban_yenigelen.csv
Deterministik (RNG yok); yeniden kosum ayni sonucu verir.

Kosum: python arastirma/onsel_taban_olcum.py
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from odds_sim import backtest, db
from odds_sim.model import DixonColes, get_xi

# M1 evreni: deger akisinin ligleri (value.ACTIVE_LEAGUES ile ayni kume).
# D1 aktif degil ama veri zengin — M1'e bilgi olarak dahil edilir.
M1_LIGLER = ["T1", "E0", "SP1", "I1", "F1", "B1", "D1"]
# M2 evreni: yeni gelen orneklemi icin tum ligler.
M2_LIGLER = ["T1", "E0", "SP1", "I1", "F1", "B1", "D1", "N1", "P1", "G1"]

RETRAIN_DAYS = 28
KOVALAR = [(0, 0, "0 (fallback)"), (1, 3, "1-3"), (4, 6, "4-6"),
           (7, 12, "7-12"), (13, 25, "13-25"), (26, 10**9, "26+")]
EPS = 1e-12


def kova_adi(n: int) -> str:
    for lo, hi, ad in KOVALAR:
        if lo <= n <= hi:
            return ad
    return "?"


def m1_lig(conn, lg: str) -> pd.DataFrame:
    """run_backtest'in birebir sema kopyasi + tahmin anindaki takim-mac
    sayaclari. Uretim yolunu degistirmemek icin sayim BURADA yapilir;
    chunk sinirlari run_backtest ile ayni kuraldan turetilir."""
    df = backtest.load_league(conn, lg)
    xi = get_xi(lg)
    top = df[df["league"] == lg]
    seasons = sorted(top["season"].unique())
    if len(seasons) < 3:
        return pd.DataFrame()
    test_df = top[top["season"].isin(seasons[2:])]

    kayit = []
    t0 = test_df["match_date"].min()
    son = test_df["match_date"].max()
    while t0 <= son:
        t1 = t0 + pd.Timedelta(days=RETRAIN_DAYS)
        chunk = test_df[(test_df["match_date"] >= t0)
                        & (test_df["match_date"] < t1)]
        if len(chunk):
            train = df[df["match_date"] < t0]
            model = DixonColes(xi=xi).fit(train, as_of=t0)
            n_mac = pd.concat([train["home_team"], train["away_team"]]) \
                .value_counts()
            gun = (t0 - train["match_date"]).dt.days.clip(lower=0)
            w = np.exp(-xi * gun.to_numpy())
            w_ser = pd.concat([
                pd.Series(w, index=train["home_team"].to_numpy()),
                pd.Series(w, index=train["away_team"].to_numpy()),
            ]).groupby(level=0).sum()
            for r in chunk.itertuples():
                p = model.predict(r.home_team, r.away_team)
                n_h = int(n_mac.get(r.home_team, 0))
                n_a = int(n_mac.get(r.away_team, 0))
                gercek = {"H": "pH", "D": "pD", "A": "pA"}[r.ftr]
                probs = {"pH": p["home"], "pD": p["draw"], "pA": p["away"]}
                kayit.append({
                    "lig": lg, "tarih": r.match_date,
                    "ev": r.home_team, "dep": r.away_team,
                    "n_ev": n_h, "n_dep": n_a, "n_min": min(n_h, n_a),
                    "w_ev": float(w_ser.get(r.home_team, 0.0)),
                    "w_dep": float(w_ser.get(r.away_team, 0.0)),
                    "fallback": int(bool(p["unknown"])),
                    "ll": -np.log(max(probs[gercek], EPS)),
                })
        t0 = t1
    return pd.DataFrame(kayit)


def m2_lig(conn, lg: str) -> pd.DataFrame:
    """Sezon s'te havuzlu cercevede ILK kez gorunen ve o sezon ust ligde
    oynayan takimlarin sezon sonu net guc yuzdeligi."""
    df = backtest.load_league(conn, lg)
    xi = get_xi(lg)
    ilk_sezon = pd.concat([
        df[["season", "match_date", "home_team"]].rename(
            columns={"home_team": "takim"}),
        df[["season", "match_date", "away_team"]].rename(
            columns={"away_team": "takim"}),
    ]).sort_values("match_date").groupby("takim")["season"].first()

    top = df[df["league"] == lg]
    seasons = sorted(top["season"].unique())
    kayit = []
    for s in seasons[1:]:
        sezon_df = top[top["season"] == s]
        takimlar = set(sezon_df["home_team"]) | set(sezon_df["away_team"])
        yeniler = {t for t in takimlar if ilk_sezon.get(t) == s}
        if not yeniler:
            continue
        as_of = df[df["season"] <= s]["match_date"].max()
        fit_df = df[df["match_date"] <= as_of]
        model = DixonColes(xi=xi).fit(fit_df, as_of=as_of)
        net = {t: model.attack[i] - model.defense[i]
               for t, i in model.teams.items() if t in takimlar}
        sirali = sorted(net.values())
        att_lig = sorted(model.attack[model.teams[t]] for t in net)
        def_lig = sorted(model.defense[model.teams[t]] for t in net)
        att_q15 = float(np.quantile(model.attack, 0.15))
        def_q85 = float(np.quantile(model.defense, 0.85))

        def pct_of(dizi, deger):
            return float(np.searchsorted(dizi, deger)
                         / max(len(dizi) - 1, 1))

        for t in sorted(yeniler):
            if t not in net:
                continue
            n_sezon_mac = int(((sezon_df["home_team"] == t)
                               | (sezon_df["away_team"] == t)).sum())
            i = model.teams[t]
            kayit.append({
                "lig": lg, "sezon": s, "takim": t, "n_mac": n_sezon_mac,
                "attack": float(model.attack[i]),
                "defense": float(model.defense[i]),
                "net": float(net[t]), "yuzdelik": pct_of(sirali, net[t]),
                "attack_pct": pct_of(att_lig, model.attack[i]),
                "defense_pct": pct_of(def_lig, model.defense[i]),
                "vars_attack_q15": att_q15, "vars_defense_q85": def_q85,
            })
    return pd.DataFrame(kayit)


def main() -> int:
    conn = db.connect()

    print("=== M1: soguk-baslangic maliyeti (uretim esdegeri pencere) ===")
    m1_parcalar = []
    for lg in M1_LIGLER:
        r = m1_lig(conn, lg)
        if r.empty:
            print(f"  {lg}: yetersiz sezon, atlandi")
            continue
        m1_parcalar.append(r)
        print(f"  {lg}: {len(r)} test maci")
    m1 = pd.concat(m1_parcalar, ignore_index=True)
    m1["kova"] = m1["n_min"].map(kova_adi)
    m1.to_csv("data/onsel_taban_maliyet.csv", index=False)

    sira = [ad for _, _, ad in KOVALAR]
    print("\nKova bazli (TUM ligler havuz):")
    ozet = m1.groupby("kova")["ll"].agg(["count", "mean"]).reindex(sira)
    ozet["pay"] = ozet["count"] / len(m1)
    ref = ozet.loc["26+", "mean"]
    for ad, row in ozet.iterrows():
        if pd.isna(row["count"]) or row["count"] == 0:
            continue
        print(f"  {ad:12s} n={int(row['count']):5d} pay={row['pay']:6.1%} "
              f"log-loss={row['mean']:.4f}  (26+ referansina fark "
              f"{row['mean'] - ref:+.4f})")

    print("\nLig bazli 1-3 kovasi (asil korumasiz sinif):")
    az = m1[m1["kova"] == "1-3"]
    for lg, g in az.groupby("lig"):
        tum = m1[m1["lig"] == lg]
        yer = tum[tum["kova"] == "26+"]["ll"].mean()
        print(f"  {lg}: n={len(g):4d} log-loss={g['ll'].mean():.4f} "
              f"(ligin 26+ referansi {yer:.4f}, fark "
              f"{g['ll'].mean() - yer:+.4f})")

    print("\n=== M2: yeni gelen yakinsamasi (onsel ortalamasinin yeri) ===")
    m2_parcalar = []
    for lg in M2_LIGLER:
        r = m2_lig(conn, lg)
        if not r.empty:
            m2_parcalar.append(r)
            print(f"  {lg}: {len(r)} yeni gelen")
    m2 = pd.concat(m2_parcalar, ignore_index=True)
    m2.to_csv("data/onsel_taban_yenigelen.csv", index=False)

    print(f"\nToplam {len(m2)} yeni gelen (sezon-takim).")
    print(f"  Net guc yuzdeligi: medyan {m2['yuzdelik'].median():.2f}, "
          f"IQR [{m2['yuzdelik'].quantile(0.25):.2f}, "
          f"{m2['yuzdelik'].quantile(0.75):.2f}]")
    print(f"  attack: medyan {m2['attack'].median():+.3f} "
          f"(varsayilan q15 medyani {m2['vars_attack_q15'].median():+.3f})")
    print(f"  defense: medyan {m2['defense'].median():+.3f} "
          f"(varsayilan q85 medyani {m2['vars_defense_q85'].median():+.3f})")
    print("\nKanit: data/onsel_taban_maliyet.csv + data/onsel_taban_yenigelen.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
