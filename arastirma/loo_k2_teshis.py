"""LOO sinavi K2 kademesi — ORNEKLEM TESHISI (sinav DEGIL).

Soru: `data/loo_olcum.csv` defterinde K2 (LOO-acilan) sayaci neden bu
kadar yavas doluyor? Rapor: raporlar/loo_k2_orneklem_teshisi_2026-09-06.md

>>> TEK BAKIS SINIRI — BU BETIK SONUC BUYUKLUGU HESAPLAMAZ. <<<
`settle._leg_won` cagrilmaz, `matches.ftr`in DEGERI hicbir yerde
okunmaz (yalnizca NULL mu degil mi bayragi — K2 evrenine girme sarti),
log-loss / ROI / isabet uretilmez. Hesaplanan her sey ya bir ORNEKLEM
SAYACIDIR ya da protokolun par.5'te "Yardimci okuma (karar baglamaz)"
diye adlandirdigi kalemdir: p_market_loo - p_market dagilimi, LOO'nun
actigi satir sayisinin yerlesik akisa orani, lig kirilimi. Dolayisiyla
bu betigi kosmak LOO sinavinin "tek bakis" hakkini TUKETMEZ.

Kosum (sunucuda, salt-okur):
  sudo -n -u odds-panel /usr/bin/env PYTHONDONTWRITEBYTECODE=1 \
    /opt/odds_simulator/current/venv/bin/python \
    arastirma/loo_k2_teshis.py --db /opt/odds_simulator/data/odds_sim.db \
    --defter /opt/odds_simulator/data/loo_olcum.csv

Hicbir dosyaya yazmaz, DB'yi mode=ro + query_only ile acar.
"""

import argparse
import sqlite3

import numpy as np
import pandas as pd

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from odds_sim import roi, value  # noqa: E402

EV = roi.EV_THRESHOLD
ANAHTAR = ["match_id", "market", "outcome"]
MARKETLER = ("1x2", "totals")


def _tradeable(lg, mk, pr, ev) -> bool:
    return bool(value._tradeable(str(lg), str(mk), float(pr), float(ev)))


def engel(lg, mk, pr, ev) -> str:
    """_tradeable'in RED gerekcesi — fonksiyonun KENDI sirasiyla.

    Ayri bir kapi tanimi DEGIL, ayni sabitlerin okunmasi; sira degisirse
    gerekce yanlis olur (gate_reason ile ayni kalip)."""
    if pd.isna(ev):
        return "ev-yok"
    if str(lg) not in value.ACTIVE_LEAGUES:
        return "lig-kapisi"
    if float(ev) > value.MAX_EV:
        return "max-ev-tavani"
    if mk == "1x2":
        return "" if float(pr) <= value.MAX_PRICE_1X2 else "fiyat-tavani-1x2"
    if mk == "totals":
        if str(lg) not in value.TOTALS_VALUE_LEAGUES:
            return "totals-lig-kapisi"
        return "" if float(pr) <= value.MAX_PRICE_TOTALS else "fiyat-tavani-totals"
    return "market-kapali"


def _maskeler(kaynak: pd.DataFrame):
    """(LOO acar, yerlesik acar) — loo_sinavi.py ile BIREBIR ayni tanim."""
    loo_g = np.array([bool(r.ev_loo >= EV and _tradeable(r.league, r.market, r.price, r.ev_loo))
                      for r in kaynak.itertuples()])
    std_g = np.array([bool((not pd.isna(r.ev)) and r.ev >= EV
                           and _tradeable(r.league, r.market, r.price, r.ev))
                      for r in kaynak.itertuples()])
    return loo_g, std_g


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="data/odds_sim.db")
    ap.add_argument("--defter", default="data/loo_olcum.csv")
    a = ap.parse_args()

    df = pd.read_csv(a.defter)
    df = df[df["market"].isin(MARKETLER)].copy()
    dolu = df["p_market_loo"].notna()
    print("=== 0. DEFTER ===")
    print("satir (1x2+totals)          : %d" % len(df))
    print("p_market_loo DOLU           : %d  (fail-closed %d, %%%.1f)"
          % (int(dolu.sum()), int((~dolu).sum()), 100 * (~dolu).mean()))

    d = df[dolu].sort_values("recorded_at").copy()

    con = sqlite3.connect("file:%s?mode=ro" % a.db, uri=True)
    con.execute("PRAGMA query_only=ON")
    ids = sorted({int(x) for x in d["match_id"]})
    parts = []
    for i in range(0, len(ids), 500):
        s = ids[i:i + 500]
        q = ("SELECT id AS match_id, date(match_date) AS mac_gunu, "
             "(ftr IS NOT NULL) AS sonuclandi, status FROM matches WHERE id IN (%s)"
             % ",".join("?" * len(s)))
        parts.append(pd.read_sql_query(q, con, params=tuple(s)))
    d = d.merge(pd.concat(parts, ignore_index=True), on="match_id", how="left")

    print("\n=== 1. HUNI: defter satiri -> K2 evreni ===")
    print("LOO dolu satir              : %d  (ayrik mac %d)" % (len(d), d["match_id"].nunique()))
    son = d[d["sonuclandi"] == 1]
    bek = d[d["sonuclandi"] != 1]
    print("SONUCLANMIS satir           : %d   (ayrik mac %d)" % (len(son), son["match_id"].nunique()))
    print("BEKLEYEN satir              : %d   (ayrik mac %d)" % (len(bek), bek["match_id"].nunique()))
    print("  bekleyen status dagilimi  : %s" % bek["status"].value_counts().to_dict())

    for ad, kaynak in (("TUM LOO-DOLU (tavan)", d), ("SONUCLANMIS (K2 evreni)", son)):
        loo_g, std_g = _maskeler(kaynak)
        k2 = kaynak[loo_g & ~std_g].drop_duplicates(subset=ANAHTAR, keep="first")
        ky = kaynak[loo_g & std_g].drop_duplicates(subset=ANAHTAR, keep="first")
        kap = kaynak[std_g & ~loo_g].drop_duplicates(subset=ANAHTAR, keep="first")
        print("\n  [%s] satir=%d" % (ad, len(kaynak)))
        print("    LOO acar (ev_loo kapidan gecer)     : %d satir" % int(loo_g.sum()))
        print("    yerlesik acar (ev kapidan gecer)    : %d satir" % int(std_g.sum()))
        print("    K2  = LOO acar & yerlesik ACMAZ     : %d anahtar (%d mac gunu)"
              % (len(k2), k2["mac_gunu"].nunique() if len(k2) else 0))
        print("    KIYAS = ikisi de acar               : %d anahtar" % len(ky))
        print("    LOO KAPATIR = yerlesik acar, LOO no : %d anahtar" % len(kap))

    print("\n=== 2. KALDIRAC: LOO'nun EV'ye kattigi fark ===")
    d["dp"] = d["p_market_loo"] - d["p_market"]
    d["dev"] = d["ev_loo"] - d["ev"]
    sifir = np.isclose(d["dp"], 0.0, atol=1e-12)
    print("p_loo == p_market (kaldirac SIFIR)      : %d / %d = %%%.1f  "
          "<- en iyi buro tam-kume disindaydi, cikarma no-op"
          % (int(sifir.sum()), len(d), 100 * sifir.mean()))
    for mk, g in d.groupby("market"):
        s = np.isclose(g["dp"], 0.0, atol=1e-12)
        print("    %-7s no-op payi %%%.1f  (%d/%d)" % (mk, 100 * s.mean(), int(s.sum()), len(g)))
    etkin = d[~sifir]
    print("\nkaldiraci SIFIR OLMAYAN satir           : %d" % len(etkin))
    for mk, g in etkin.groupby("market"):
        q = g["dev"].quantile([.05, .25, .5, .75, .95])
        print("    %-7s dEV medyan %+.4f | q05 %+.4f q25 %+.4f q75 %+.4f q95 %+.4f | dEV>0 %%%.1f"
              % (mk, q[.5], q[.05], q[.25], q[.75], q[.95], 100 * (g["dev"] > 0).mean()))
    print("    HAVUZ  dEV medyan %+.5f | ortalama %+.5f"
          % (etkin["dev"].median(), etkin["dev"].mean()))
    print("    |dEV| >= 0.005 %%%.1f | >= 0.01 %%%.1f | >= 0.02 %%%.1f"
          % (100 * (etkin["dev"].abs() >= 0.005).mean(),
             100 * (etkin["dev"].abs() >= 0.01).mean(),
             100 * (etkin["dev"].abs() >= 0.02).mean()))

    print("\n=== 3. KALDIRAC NEDEN KUCUK: buro derinligi ===")
    print("n_loo (en iyi buro cikinca kalan katkici): medyan %.0f | q25 %.0f q75 %.0f | "
          "min %.0f max %.0f"
          % (d["n_loo"].median(), d["n_loo"].quantile(.25), d["n_loo"].quantile(.75),
             d["n_loo"].min(), d["n_loo"].max()))
    d["grup"] = pd.cut(d["n_loo"], [0, 3, 5, 8, 12, 100],
                       labels=["<=3", "4-5", "6-8", "9-12", "13+"])
    t = d.groupby("grup", observed=True).agg(
        satir=("dp", "size"),
        dp_mutlak_medyan=("dp", lambda s: s.abs().median()),
        dev_mutlak_medyan=("dev", lambda s: s.abs().median()))
    print(t.to_string())
    print("  N buronun ortalamasindan birini cikarmanin kaymasi (mu-p_i)/(N-1) — ~1/N ile soner.")

    print("\n=== 4. KALDIRACIN KIMLIGI: dev == (1-blend)*dp*price ===")
    kontrol = (1 - value.LIVE_BLEND) * d["dp"] * d["price"]
    print("  blend=%.2f ile yeniden kurulan dev, defterdekiyle azami %.2e sapiyor"
          % (value.LIVE_BLEND, (kontrol - d["dev"]).abs().max()))
    print("  |dp| medyan %.5f | q95 %.5f | q99 %.5f | azami %.5f"
          % (d["dp"].abs().median(), d["dp"].abs().quantile(.95),
             d["dp"].abs().quantile(.99), d["dp"].abs().max()))
    mp = d["price"].median()
    print("  esigi asmak icin 'ev=0' satirinda gereken dp = %.2f/(0.5*%.2f) = %.4f"
          % (EV, mp, EV / (0.5 * mp)))
    print("  |dp| >= o degeri olan satir: %d / %d"
          % (int((d["dp"].abs() >= EV / (0.5 * mp)).sum()), len(d)))

    print("\n=== 5. YAPISAL SUZGEC (EV ekseni notr birakilarak) ===")
    yapisal = pd.Series([engel(r.league, r.market, r.price, EV) for r in d.itertuples()],
                        index=d.index)
    for k, v in yapisal.value_counts().items():
        print("    %-22s %6d  %%%.1f" % (k or "(GECER)", v, 100 * v / len(d)))
    gy = d[yapisal == ""]
    print("  -> yapisal olarak K2'ye ADAY olabilecek satir: %d (%%%.1f), ayrik mac %d"
          % (len(gy), 100 * len(gy) / len(d), gy["match_id"].nunique()))

    print("\n=== 6. ESIGE UZAKLIK (yapisal gecenlerde) ===")
    print("ev >= %.2f (yerlesik zaten acar)        : %d" % (EV, int((gy["ev"] >= EV).sum())))
    alt = gy[gy["ev"] < EV].copy()
    print("ev <  %.2f (K2 icin aday havuzu)        : %d" % (EV, len(alt)))
    for x in (0.002, 0.005, 0.01, 0.02, 0.05):
        print("    ev in [%+.3f, %.3f)  -> %5d satir  (kaldirac >= %.3f gerekir)"
              % (EV - x, EV, int((alt["ev"] >= EV - x).sum()), x))
    print("    ev < %+.3f (ulasilamaz)             -> %d satir"
          % (EV - 0.05, int((alt["ev"] < EV - 0.05).sum())))
    print("  alt havuzda ev medyani %+.4f | q75 %+.4f | q95 %+.4f"
          % (alt["ev"].median(), alt["ev"].quantile(.75), alt["ev"].quantile(.95)))
    alt["gereken"] = EV - alt["ev"]
    yeter = alt["dev"] >= alt["gereken"]
    print("  kaldirac YETEN satir: %d  (ayrica ev_loo <= MAX_EV=%.2f olan: %d)"
          % (int(yeter.sum()), value.MAX_EV, int((yeter & (alt["ev_loo"] <= value.MAX_EV)).sum())))
    print("  medyan GEREKEN %.4f vs medyan GERCEK %+.5f  -> ~%.0fx"
          % (alt["gereken"].median(), alt["dev"].median(),
             alt["gereken"].median() / max(abs(alt["dev"].median()), 1e-9)))

    print("\n=== 7. HIZ VE UFUK ===")
    loo_g, std_g = _maskeler(son)
    k2 = son[loo_g & ~std_g].drop_duplicates(subset=ANAHTAR, keep="first")
    kiyas = son[loo_g & std_g].drop_duplicates(subset=ANAHTAR, keep="first")
    if len(k2):
        print(k2.groupby("mac_gunu").size().to_string())
        print("  lig kirilimi   : %s" % k2["league"].value_counts().to_dict())
        print("  market kirilimi: %s" % k2["market"].value_counts().to_dict())
    gun = pd.to_datetime(d["recorded_at"]).dt.date.nunique()
    hiz = len(k2) / max(gun, 1)
    print("\ndefterin aktif gun sayisi (recorded_at) : %d" % gun)
    print("K2 satir/gun                            : %.3f" % hiz)
    if hiz > 0:
        print("  100 satira kalan (gun ekseni)         : ~%.0f gun" % ((100 - len(k2)) / hiz))
    tum_loo_g, tum_std_g = _maskeler(d)
    tavan = d[tum_loo_g & ~tum_std_g].drop_duplicates(subset=ANAHTAR, keep="first")
    mac_hizi = d["match_id"].nunique() / max(gun, 1)
    per_mac = len(tavan) / max(d["match_id"].nunique(), 1)
    print("K2 anahtar/mac                          : %.4f  (%d anahtar / %d mac)"
          % (per_mac, len(tavan), d["match_id"].nunique()))
    if per_mac > 0 and mac_hizi > 0:
        print("  100 satira kalan (mac ekseni)         : ~%.0f gun"
              % (((100 - len(tavan)) / per_mac) / mac_hizi))
    print("KIYAS kolu hizi (satir/gun)             : %.3f" % (len(kiyas) / max(gun, 1)))

    print("\n=== 8. AKISA ORANI (par.5 yardimci okuma) ===")
    print("  yerlesik akis %d satir | LOO akisi %d satir  (+%%%.1f)"
          % (int(tum_std_g.sum()), int(tum_loo_g.sum()),
             100 * (tum_loo_g.sum() - tum_std_g.sum()) / max(tum_std_g.sum(), 1)))


if __name__ == "__main__":
    main()
