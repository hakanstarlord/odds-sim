"""Kart matematigi — HAKEM ve FAUL ekseni (FD ham sezon dosyalarindan).

SALT OKUR arastirma betigi (2026-09-06). Girdi: football-data.co.uk sezon
CSV'leri (`<LIG>_<sezon>.csv`; E0 dosyalari `Referee` tasir, E0/D1/SP1/I1
`HF/AF` faul tasir). Uretim DB'sine ve deftere dokunmaz; cikti stdout.

Sorular:
  H1  hakem, kart sayisinin ne kadarini acikliyor? (sezon-icinde eta^2,
      hakemler arasi dagilim)
  H2  hakem karti KALICI mi? (tek/cift mac yarim-bolme guvenilirligi)
  H3  hakemin GECMIS orani ileriye donuk tahmin gucu tasiyor mu? (OOS:
      buzulmus hakem ortalamasi vs lig ortalamasi; cizgi log-loss + MAE;
      hindsight YOK — yalniz mac tarihinden onceki maclar)
  F1  faul -> kart: mac icinde korelasyon, kart/faul orani, takim faul
      egiliminin kaliciligi ve ertesi sezon kartini ongorme gucu

Kosum: PYTHONIOENCODING=utf-8 python arastirma/kart_hakem.py --dizin <fdcsv>
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import nbinom, pearsonr, poisson

LINES = (3.5, 4.5, 5.5)
SHRINK_M = 20.0  # buzulme: hakemin gecmisi <m mac ise lig ortalamasina ceker


def oku(dizin: Path, lig: str) -> pd.DataFrame:
    parcalar = []
    for yol in sorted(dizin.glob(f"{lig}_*.csv")):
        df = pd.read_csv(yol, encoding="utf-8-sig")
        df = df.dropna(subset=["HY", "AY", "HR", "AR"])
        df["sezon"] = yol.stem.split("_")[1]
        df["tarih"] = pd.to_datetime(df["Date"], dayfirst=True)
        parcalar.append(df)
    if not parcalar:
        return pd.DataFrame()
    d = pd.concat(parcalar, ignore_index=True).sort_values("tarih").reset_index(drop=True)
    d["adet"] = d["HY"] + d["HR"] + d["AY"] + d["AR"]
    d["puan"] = d["HY"] + 2 * d["HR"] + d["AY"] + 2 * d["AR"]
    if "HF" in d.columns and "AF" in d.columns:
        d["faul"] = d["HF"] + d["AF"]
    return d


def _ll(p: float, total: float, line: float) -> float:
    y = 1.0 if total > line else 0.0
    p = min(max(p, 1e-12), 1 - 1e-12)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)))


def _p_over(lam: float, k: float | None, line: float) -> float:
    if k:
        return float(1 - nbinom.cdf(int(line), k, k / (k + lam)))
    return float(1 - poisson.cdf(int(line), lam))


def hakem(d: pd.DataFrame, hedef: str) -> None:
    d = d.dropna(subset=["Referee"]).copy()
    print(f"\n=== HAKEM ({hedef}) — {len(d)} mac, {d['Referee'].nunique()} hakem ===")
    # H1: sezon-ici eta^2 (sezon ortalamasi cikarilmis)
    d["merkez"] = d[hedef] - d.groupby("sezon")[hedef].transform("mean")
    grup = d.groupby(["sezon", "Referee"])["merkez"]
    ss_between = float((grup.transform("mean") ** 2).sum())
    ss_total = float((d["merkez"] ** 2).sum())
    print(f"  H1 eta^2 (sezon-ici, hakem): {ss_between / ss_total:.3f}")
    ort = d.groupby("Referee")[hedef].agg(["mean", "count"])
    ort = ort[ort["count"] >= 30].sort_values("mean")
    print(f"  hakem ortalamalari (>=30 mac, {len(ort)} hakem): min {ort['mean'].min():.2f} "
          f"| medyan {ort['mean'].median():.2f} | max {ort['mean'].max():.2f} "
          f"| lig {d[hedef].mean():.2f}")
    print("   en dusuk 3: " + ", ".join(f"{i} {r['mean']:.2f} (n={int(r['count'])})"
                                       for i, r in ort.head(3).iterrows()))
    print("   en yuksek 3: " + ", ".join(f"{i} {r['mean']:.2f} (n={int(r['count'])})"
                                        for i, r in ort.tail(3).iterrows()))
    # H2: yarim-bolme (hakem icinde tek/cift mac)
    d["sira"] = d.groupby("Referee").cumcount()
    yarim = d.groupby(["Referee", d["sira"] % 2])[hedef].agg(["mean", "count"]).unstack(1)
    yarim = yarim[(yarim[("count", 0)] >= 15) & (yarim[("count", 1)] >= 15)]
    r = pearsonr(yarim[("mean", 0)], yarim[("mean", 1)])[0]
    print(f"  H2 yarim-bolme r (>=15+15 mac, {len(yarim)} hakem): {r:+.3f} "
          f"(Spearman-Brown tam-guvenilirlik {2 * r / (1 + r):+.3f})")
    # H3: OOS — ikinci sezondan itibaren, yalniz onceki maclar. Lig tabani
    # SON 380 mac (bir sezon; lig duzeyi sezonlar arasi kayiyor); hakem
    # etkisi o gunku lig ortalamasindan SAPMA olarak olculur ve buzulur —
    # ham hakem ortalamasi sezon duzeyi kaymasini hakeme yazardi.
    sezonlar = sorted(d["sezon"].unique())
    d = d.copy()
    d["lig_o_gun"] = d[hedef].rolling(380, min_periods=100).mean().shift(1)
    d["sapma"] = d[hedef] - d["lig_o_gun"]
    test = d[d["sezon"].isin(sezonlar[1:])]
    kayit = []
    for i, r_ in test.iterrows():
        once = d[d["tarih"] < r_["tarih"]]
        if len(once) < 100 or pd.isna(r_["lig_o_gun"]):
            continue
        lig_ort = float(r_["lig_o_gun"])
        son = once[hedef].tail(380)
        v = float(son.var())
        k = lig_ort ** 2 / (v - lig_ort) if v > lig_ort * 1.05 else None
        h = once[(once["Referee"] == r_["Referee"]) & once["sapma"].notna()]["sapma"]
        sapma = h.sum() / (len(h) + SHRINK_M)  # 0'a buzulmus hakem sapmasi
        ref_ort = max(0.5, lig_ort + sapma)
        rec = {"total": float(r_[hedef]), "lam_lig": lig_ort, "lam_ref": ref_ort,
               "n_ref": len(h), "sapma": sapma}
        for line in LINES:
            rec[f"ll_lig_{line}"] = _ll(_p_over(lig_ort, k, line), rec["total"], line)
            rec[f"ll_ref_{line}"] = _ll(_p_over(ref_ort, k, line), rec["total"], line)
        kayit.append(rec)
    k_ = pd.DataFrame(kayit)
    print(f"  H3 OOS n={len(k_)} | MAE lig {np.abs(k_['lam_lig'] - k_['total']).mean():.3f} "
          f"-> hakem {np.abs(k_['lam_ref'] - k_['total']).mean():.3f} | "
          + " ".join(f"{line}: {k_[f'll_lig_{line}'].mean():.4f}->{k_[f'll_ref_{line}'].mean():.4f}"
                     for line in LINES)
          + f" | hakem gecmisi medyan {int(k_['n_ref'].median())} mac | "
          f"|sapma| medyan {k_['sapma'].abs().median():.2f}, max {k_['sapma'].abs().max():.2f}")
    # sapma buyuklugune gore: en 'sert' ve en 'yumusak' ceyrekte gerceklesen fark
    if len(k_) >= 200:
        k_["ceyrek"] = pd.qcut(k_["sapma"], 4, labels=["yumusak", "q2", "q3", "sert"])
        g = k_.groupby("ceyrek", observed=True).agg(
            gercek=("total", "mean"), lig=("lam_lig", "mean"), hakem=("lam_ref", "mean"), n=("total", "size"))
        print("     ceyrek: " + " | ".join(
            f"{i}: gercek {r['gercek']:.2f} (lig tahmini {r['lig']:.2f}, hakemli {r['hakem']:.2f}, n={int(r['n'])})"
            for i, r in g.iterrows()))


def faul(d: pd.DataFrame, lig: str) -> None:
    if "faul" not in d.columns or d["faul"].isna().all():
        print(f"\n=== FAUL {lig}: kolon yok ===")
        return
    d = d.dropna(subset=["faul"]).copy()
    print(f"\n=== FAUL {lig} — {len(d)} mac ===")
    print(f"  F1 mac ici kor(faul, adet) {pearsonr(d['faul'], d['adet'])[0]:+.3f} | "
          f"kart/faul {d['adet'].sum() / d['faul'].sum():.3f} | faul ort {d['faul'].mean():.1f} "
          f"(sezon: " + "  ".join(f"{s} {v:.1f}" for s, v in d.groupby('sezon')['faul'].mean().items()) + ")")
    # takim faul egilimi kaliciligi + ertesi sezon kart ongorusu
    uzun = pd.concat([
        pd.DataFrame({"takim": d["HomeTeam"], "sezon": d["sezon"], "faul": d["HF"],
                      "kart": d["HY"] + d["HR"]}),
        pd.DataFrame({"takim": d["AwayTeam"], "sezon": d["sezon"], "faul": d["AF"],
                      "kart": d["AY"] + d["AR"]})])
    t = uzun.groupby(["takim", "sezon"])[["faul", "kart"]].mean().reset_index()
    sez = sorted(t["sezon"].unique())
    r_ff, r_kk, r_fk = [], [], []
    for a, b in zip(sez[:-1], sez[1:]):
        x = t[t["sezon"] == a].merge(t[t["sezon"] == b], on="takim", suffixes=("_a", "_b"))
        if len(x) >= 10:
            r_ff.append(pearsonr(x["faul_a"], x["faul_b"])[0])
            r_kk.append(pearsonr(x["kart_a"], x["kart_b"])[0])
            r_fk.append(pearsonr(x["faul_a"], x["kart_b"])[0])
    if r_kk:
        print(f"  sezonlar arasi takim korelasyonu: faul->faul {np.mean(r_ff):+.3f} | "
              f"kart->kart {np.mean(r_kk):+.3f} | faul->ertesi sezon kart {np.mean(r_fk):+.3f} "
              f"({len(r_kk)} gecis)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dizin", required=True)
    ap.add_argument("--ligler", nargs="+", default=["E0", "D1", "SP1", "I1"])
    args = ap.parse_args()
    dizin = Path(args.dizin)
    for lig in args.ligler:
        d = oku(dizin, lig)
        if d.empty:
            print(f"\n##### {lig}: dosya yok")
            continue
        print(f"\n##### {lig}: {len(d)} mac, sezon {sorted(d['sezon'].unique())}")
        if "Referee" in d.columns and d["Referee"].notna().any():
            for hedef in ("adet", "puan"):
                hakem(d, hedef)
        faul(d, lig)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
