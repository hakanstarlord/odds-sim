"""Kart marketinin MATEMATIGI — kesif olcumleri (2026-09-06, Hakan: "once kart
olayini arastir, isin matematigini bilmeden girmeyelim").

SALT OKUR arastirma betigi: verilen defter(ler)de kart sayilarinin dagilimini,
bilesenlerini, zaman/mac-yapisi surucularini, takim kaliciligini ve
tahmin-edilebilirlik merdivenini olcer. Kanonik defterlere YAZMAZ; cikti
stdout + (istenirse) mac bazli CSV. Kapi sabitlerine dokunmaz.

Bolumler:
  1 dagilim      lig x hedef: ort/var/sacilim indeksi, Poisson vs NB uyumu,
                 cizgi ust oranlari (3.5/4.5/5.5), sifir orani
  2 bilesenler   ev/dep karti, ev-dep korelasyonu, kirmizi orani/etkisi
  3 zaman        sezon bazinda ortalama (rejim degisimi), ay etkisi
  4 mac yapisi   kapanis 1X2 oranindan favori gucu -> kart; sonuca gore kart
  5 kalicilik    takim 'aldigi'/'aldirdigi' kart oranlarinin sezon-ici
                 yarim-bolme guvenilirligi (takim-gucu modelinin tavani)
  6 merdiven     OOS (28g yeniden fit, sezon 3+): lig-ortalamasi (hindsight
                 YOK) vs CardModel; cizgi log-loss + MAE; kalan (residual)
                 uzerinde favori-gucu/hakem aciklama payi

Kosum: PYTHONIOENCODING=utf-8 python arastirma/kart_matematik.py --db data/ikinci_lig.db
       [--ligler E0 D1 ...] [--hedef adet|puan|ikisi] [--csv cikti.csv]
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import nbinom, pearsonr, poisson

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

from odds_sim import cards  # noqa: E402

LINES = (3.5, 4.5, 5.5)
RETRAIN_DAYS = 28


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


def yukle(con: sqlite3.Connection, lig: str) -> pd.DataFrame:
    """Kartli bitmis maclar + kapanis 1X2 (avg/pinnacle) + sonuc."""
    df = pd.read_sql_query(
        """SELECT m.id, m.season, m.match_date, m.home_team, m.away_team,
                  m.fthg, m.ftag, m.ftr, m.hy, m.ay, m.hr, m.ar
           FROM matches m
           WHERE m.league = ? AND m.status = 'finished'
                 AND m.hy IS NOT NULL AND m.ay IS NOT NULL
                 AND m.hr IS NOT NULL AND m.ar IS NOT NULL
           ORDER BY m.match_date""", con, params=(lig,))
    if df.empty:
        return df
    df["match_date"] = pd.to_datetime(df["match_date"].str[:10])
    # kapanis 1X2: once pinnacle, yoksa avg (ikinci_lig.db: FD PSC/AvgC)
    oran = pd.read_sql_query(
        """SELECT o.match_id, o.bookmaker, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.market = '1x2'
                 AND o.bookmaker IN ('pinnacle', 'avg')""", con, params=(lig,))
    if not oran.empty:
        oran["oncelik"] = (oran["bookmaker"] == "pinnacle").astype(int)
        oran = (oran.sort_values("oncelik", ascending=False)
                    .drop_duplicates(["match_id", "outcome"]))
        w = oran.pivot(index="match_id", columns="outcome", values="price")
        for k in ("H", "D", "A"):
            if k not in w.columns:
                w[k] = np.nan
        inv = 1 / w[["H", "D", "A"]]
        top = inv.sum(axis=1)
        p = inv.div(top, axis=0)  # basit normalize (marj dagitimi)
        df = df.merge(p.rename(columns={"H": "p_h", "D": "p_d", "A": "p_a"}),
                      left_on="id", right_index=True, how="left")
    else:
        df["p_h"] = df["p_d"] = df["p_a"] = np.nan
    df["adet_h"], df["adet_a"] = df["hy"] + df["hr"], df["ay"] + df["ar"]
    df["puan_h"], df["puan_a"] = df["hy"] + 2 * df["hr"], df["ay"] + 2 * df["ar"]
    df["adet"] = df["adet_h"] + df["adet_a"]
    df["puan"] = df["puan_h"] + df["puan_a"]
    df["kirmizi"] = df["hr"] + df["ar"]
    return df


# ---------------------------------------------------------------- 1 dagilim
def nb_k_moment(x: np.ndarray) -> float | None:
    m, v = x.mean(), x.var()
    return float(m * m / (v - m)) if v > m * 1.05 else None


def loglik_poisson(x: np.ndarray) -> float:
    return float(poisson.logpmf(x, x.mean()).sum())


def loglik_nb(x: np.ndarray) -> float | None:
    k = nb_k_moment(x)
    if k is None:
        return None
    m = x.mean()
    return float(nbinom.logpmf(x, k, k / (k + m)).sum())


def dagilim(df: pd.DataFrame, hedef: str) -> dict:
    x = df[hedef].to_numpy(dtype=float)
    k = nb_k_moment(x)
    out = {"n": len(x), "ort": x.mean(), "var": x.var(), "sacilim": x.var() / x.mean(),
           "nb_k": k, "ll_poisson": loglik_poisson(x) / len(x),
           "ll_nb": (loglik_nb(x) / len(x)) if k else None,
           "sifir": float((x == 0).mean())}
    for line in LINES:
        out[f"ust{line}"] = float((x > line).mean())
    return out


# --------------------------------------------------------------- 2 bilesen
def bilesenler(df: pd.DataFrame) -> dict:
    r_adet = pearsonr(df["adet_h"], df["adet_a"])[0] if len(df) > 2 else np.nan
    return {"ev_adet": df["adet_h"].mean(), "dep_adet": df["adet_a"].mean(),
            "ev_puan": df["puan_h"].mean(), "dep_puan": df["puan_a"].mean(),
            "kor_ev_dep": r_adet,
            "kirmizi_mac_orani": float((df["kirmizi"] > 0).mean()),
            "kirmizi_ort": df["kirmizi"].mean(),
            # puan varyansinin kirmizidan gelen payi: var(puan) - var(adet)
            "var_adet": df["adet"].var(), "var_puan": df["puan"].var()}


# ------------------------------------------------------------------ 3 zaman
def zaman(df: pd.DataFrame, hedef: str) -> tuple[pd.Series, pd.Series]:
    sezon = df.groupby("season")[hedef].mean()
    ay = df.groupby(df["match_date"].dt.month)[hedef].mean()
    return sezon, ay


# -------------------------------------------------------------- 4 mac yapisi
def mac_yapisi(df: pd.DataFrame, hedef: str) -> tuple[pd.DataFrame | None, pd.Series]:
    d = df.dropna(subset=["p_h", "p_a"]).copy()
    kutu = None
    if len(d) >= 200:
        d["fark"] = (d["p_h"] - d["p_a"]).abs()
        d["kutu"] = pd.qcut(d["fark"], 4, labels=["dengeli", "q2", "q3", "acik favori"])
        kutu = d.groupby("kutu", observed=True)[hedef].agg(["mean", "count"])
        # dogrusal iliski: kart ~ fark
        b = np.polyfit(d["fark"], d[hedef], 1)
        kutu.attrs["egim"] = float(b[0])
        kutu.attrs["kor"] = float(pearsonr(d["fark"], d[hedef])[0])
    sonuc = df.groupby("ftr")[hedef].mean()
    return kutu, sonuc


# --------------------------------------------------------------- 5 kalicilik
def kalicilik(df: pd.DataFrame, hedef_h: str, hedef_a: str) -> dict:
    """Takimin ALDIGI (kendi) ve ALDIRDIGI (rakip) kart oranlari: sezon ici
    yarim-bolme (tek/cift hafta) korelasyonu. Yuksek = takim etkisi gercek."""
    kayit = []
    for sezon, g in df.groupby("season"):
        g = g.sort_values("match_date").reset_index(drop=True)
        g["yarim"] = np.arange(len(g)) % 2
        uzun = pd.concat([
            pd.DataFrame({"takim": g["home_team"], "aldigi": g[hedef_h],
                          "aldirdigi": g[hedef_a], "yarim": g["yarim"]}),
            pd.DataFrame({"takim": g["away_team"], "aldigi": g[hedef_a],
                          "aldirdigi": g[hedef_h], "yarim": g["yarim"]})])
        t = uzun.groupby(["takim", "yarim"])[["aldigi", "aldirdigi"]].mean().unstack("yarim")
        t = t.dropna()
        if len(t) >= 8:
            kayit.append({"sezon": sezon,
                          "r_aldigi": pearsonr(t[("aldigi", 0)], t[("aldigi", 1)])[0],
                          "r_aldirdigi": pearsonr(t[("aldirdigi", 0)], t[("aldirdigi", 1)])[0],
                          "takim": len(t)})
    if not kayit:
        return {}
    k = pd.DataFrame(kayit)
    return {"r_aldigi": k["r_aldigi"].mean(), "r_aldirdigi": k["r_aldirdigi"].mean(),
            "sezon": len(k)}


# --------------------------------------------------------------- 6 merdiven
def _ll_cizgi(p_over: float, total: float, line: float) -> float:
    y = 1.0 if total > line else 0.0
    p = min(max(p_over, 1e-12), 1 - 1e-12)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)))


def merdiven(df: pd.DataFrame, hedef: str, xi: float) -> pd.DataFrame | None:
    """OOS: her 28 gunluk parcada (a) lig ortalamasi + NB (hindsight yok),
    (b) CardModel (takim att/def). Kayit: mac bazli lambda ve cizgi ll."""
    sezonlar = sorted(df["season"].dropna().unique())
    if len(sezonlar) < 3:
        return None
    test = df[df["season"].isin(sezonlar[2:])]
    hk, ak = (f"{hedef}_h", f"{hedef}_a")
    kayit = []
    bas, son = test["match_date"].min(), test["match_date"].max()
    while bas <= son:
        bit = bas + timedelta(days=RETRAIN_DAYS)
        parca = test[(test["match_date"] >= bas) & (test["match_date"] < bit)]
        if len(parca):
            egitim = df[df["match_date"] < bas]
            gun = (bas - egitim["match_date"]).dt.days.to_numpy(dtype=float)
            w = np.exp(-xi * np.clip(gun, 0, None))
            x = egitim[hedef].to_numpy(dtype=float)
            m_a = float((w * x).sum() / w.sum())
            v_a = float((w * (x - m_a) ** 2).sum() / w.sum())
            k_a = m_a * m_a / (v_a - m_a) if v_a > m_a * 1.05 else None
            eg = egitim.rename(columns={hk: "h_kart", ak: "a_kart"})
            model = cards.CardModel(xi=xi).fit(eg[["home_team", "away_team",
                                                   "h_kart", "a_kart", "match_date"]],
                                              as_of=bas)
            for r in parca.itertuples():
                total = float(getattr(r, hedef))
                p = model.predict_total(r.home_team, r.away_team)
                rec = {"match_date": r.match_date, "ev": r.home_team,
                       "dep": r.away_team, "total": total,
                       "lam_a": m_a, "lam_b": p["lambda_total"],
                       "p_h": r.p_h, "p_a": r.p_a, "unknown": len(p["unknown"])}
                for line in LINES:
                    if k_a:
                        pa = 1 - nbinom.cdf(int(line), k_a, k_a / (k_a + m_a))
                    else:
                        pa = 1 - poisson.cdf(int(line), m_a)
                    rec[f"ll_a_{line}"] = _ll_cizgi(float(pa), total, line)
                    rec[f"ll_b_{line}"] = _ll_cizgi(p[f"over{line}"], total, line)
                kayit.append(rec)
        bas = bit
    return pd.DataFrame(kayit)


def merdiven_ozet(k: pd.DataFrame) -> dict:
    out = {"n": len(k), "mae_a": (k["lam_a"] - k["total"]).abs().mean(),
           "mae_b": (k["lam_b"] - k["total"]).abs().mean()}
    for line in LINES:
        out[f"ll_a_{line}"] = k[f"ll_a_{line}"].mean()
        out[f"ll_b_{line}"] = k[f"ll_b_{line}"].mean()
    # kalan uzerinde favori-gucu aciklama payi (R^2, tek degisken)
    d = k.dropna(subset=["p_h", "p_a"])
    if len(d) >= 200:
        fark = (d["p_h"] - d["p_a"]).abs().to_numpy()
        res = (d["total"] - d["lam_b"]).to_numpy()
        r = pearsonr(fark, res)[0]
        out["kalan_r_fark"] = float(r)
        out["kalan_r2_fark"] = float(r * r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--ligler", nargs="+",
                    default=["E0", "D1", "SP1", "I1", "F1", "N1", "P1"])
    ap.add_argument("--hedef", choices=["adet", "puan", "ikisi"], default="ikisi")
    ap.add_argument("--xi", type=float, default=0.001)
    ap.add_argument("--csv", default=None, help="merdiven mac kayitlari")
    args = ap.parse_args()
    hedefler = ["adet", "puan"] if args.hedef == "ikisi" else [args.hedef]
    con = _conn(args.db)
    tum_kayit = []
    for lig in args.ligler:
        df = yukle(con, lig)
        if df.empty:
            print(f"\n##### {lig}: kart verisi yok")
            continue
        print(f"\n##### {lig}: {len(df)} mac, sezon {sorted(df['season'].dropna().unique())}, "
              f"kapanis orani {df['p_h'].notna().mean():.0%}")
        for hedef in hedefler:
            d = dagilim(df, hedef)
            print(f"  [1 dagilim/{hedef}] ort {d['ort']:.2f} var {d['var']:.2f} "
                  f"sacilim {d['sacilim']:.2f} NB k {d['nb_k'] if d['nb_k'] is None else round(d['nb_k'], 1)} "
                  f"| ll/mac Poisson {d['ll_poisson']:.4f} NB {d['ll_nb'] if d['ll_nb'] is None else round(d['ll_nb'], 4)} "
                  f"| sifir {d['sifir']:.1%} | ust 3.5/4.5/5.5 "
                  f"{d['ust3.5']:.0%}/{d['ust4.5']:.0%}/{d['ust5.5']:.0%}")
        b = bilesenler(df)
        print(f"  [2 bilesen] ev/dep adet {b['ev_adet']:.2f}/{b['dep_adet']:.2f} "
              f"puan {b['ev_puan']:.2f}/{b['dep_puan']:.2f} | kor(ev,dep) {b['kor_ev_dep']:+.3f} "
              f"| kirmizili mac {b['kirmizi_mac_orani']:.1%} (ort {b['kirmizi_ort']:.3f}) "
              f"| var adet {b['var_adet']:.2f} -> puan {b['var_puan']:.2f}")
        for hedef in hedefler:
            sez, ay = zaman(df, hedef)
            print(f"  [3 zaman/{hedef}] sezon: " + "  ".join(f"{s} {v:.2f}" for s, v in sez.items()))
            print("               ay: " + "  ".join(f"{int(m):02d}:{v:.2f}" for m, v in ay.items()))
        for hedef in hedefler:
            kutu, sonuc = mac_yapisi(df, hedef)
            if kutu is not None:
                print(f"  [4 mac yapisi/{hedef}] favori gucu kutulari (|p_h-p_a| ceyrek): "
                      + "  ".join(f"{i} {r['mean']:.2f} (n={int(r['count'])})" for i, r in kutu.iterrows())
                      + f" | kor {kutu.attrs['kor']:+.3f}, egim {kutu.attrs['egim']:+.2f} kart/1.0 fark")
            print(f"               sonuca gore ({hedef}): " + "  ".join(f"{k} {v:.2f}" for k, v in sonuc.items()))
        for hedef in hedefler:
            kal = kalicilik(df, f"{hedef}_h", f"{hedef}_a")
            if kal:
                print(f"  [5 kalicilik/{hedef}] yarim-bolme r: aldigi {kal['r_aldigi']:+.3f} "
                      f"aldirdigi {kal['r_aldirdigi']:+.3f} ({kal['sezon']} sezon)")
        for hedef in hedefler:
            k = merdiven(df, hedef, args.xi)
            if k is None or k.empty:
                print(f"  [6 merdiven/{hedef}] 3 sezondan az — atlandi")
                continue
            o = merdiven_ozet(k)
            print(f"  [6 merdiven/{hedef}] OOS n={o['n']} | MAE lig-ort {o['mae_a']:.3f} -> model {o['mae_b']:.3f} | "
                  + " ".join(f"{line}: {o[f'll_a_{line}']:.4f}->{o[f'll_b_{line}']:.4f}" for line in LINES)
                  + (f" | kalan~favori gucu r {o['kalan_r_fark']:+.3f} (R2 {o['kalan_r2_fark']:.3f})"
                     if "kalan_r_fark" in o else ""))
            k.insert(0, "hedef", hedef)
            k.insert(0, "lig", lig)
            tum_kayit.append(k)
    if args.csv and tum_kayit:
        Path(args.csv).parent.mkdir(parents=True, exist_ok=True)
        pd.concat(tum_kayit, ignore_index=True).to_csv(args.csv, index=False)
        print(f"\nmac kayitlari: {args.csv}")
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
