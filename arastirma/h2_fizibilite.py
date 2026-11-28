"""H2 (fikstur baglami) FIZIBILITE olcumu — 28 Tem 2026.

ONEMLI: Bu betik HEDEF DEGISKENE (gol/sonuc) BAKMAZ. Yalnizca ozelliklerin
hesaplanabilirligini, dagilimini ve kor noktasini olcer. Ozellik-sonuc
iliskisine bakmak protokol DONDURULDUKTAN sonra, sinav betiginde yapilir
(post-hoc hipotez kurmayi onlemek icin — matrixiddaa incelemesinin dersi).

Olculenler:
  1. rest_days (onceki LIG maci uzerinden) hesaplanabilirlik ve dagilim
  2. Avrupa/kupa kor noktasi: lig araligi >= 6 gun olan maclarin payi ve
     bunun takim gucu ile iliskisi (guclu takimlar Avrupa oynar -> gercek
     dinlenme olculenden KISA; olcum hatasi guc ile korele)
  3. midweek (Sal/Car/Per) payi
  4. onceki rakip kimligi kapsamı
  5. sezon evresi (hafta indeksi) hesaplanabilirligi
"""

import numpy as np
import pandas as pd

from odds_sim import backtest, db
from odds_sim.value import ACTIVE_LEAGUES


def team_match_log(df: pd.DataFrame) -> pd.DataFrame:
    """Mac tablosunu takim-mac uzun formatina cevirir (her mac 2 satir)."""
    ev = df.assign(team=df["home_team"], opp=df["away_team"], is_home=1)
    dep = df.assign(team=df["away_team"], opp=df["home_team"], is_home=0)
    cols = ["league", "season", "match_date", "team", "opp", "is_home"]
    log = pd.concat([ev[cols], dep[cols]], ignore_index=True)
    return log.sort_values(["team", "match_date"]).reset_index(drop=True)


def add_fixture_features(log: pd.DataFrame) -> pd.DataFrame:
    """rest_days, prev_opp, midweek, sezon ici mac sirasi."""
    g = log.groupby("team", sort=False)
    log = log.copy()
    log["prev_date"] = g["match_date"].shift(1)
    log["prev_opp"] = g["opp"].shift(1)
    log["prev_season"] = g["season"].shift(1)
    log["rest_days"] = (log["match_date"] - log["prev_date"]).dt.days
    # sezon degistiyse dinlenme tanimsiz (yaz arasi)
    log.loc[log["prev_season"] != log["season"], ["rest_days", "prev_opp"]] = np.nan
    log["dow"] = log["match_date"].dt.dayofweek  # 0=Pzt
    log["midweek"] = log["dow"].isin([1, 2, 3]).astype(int)
    log["match_no"] = g.cumcount() + 1
    return log


def main() -> None:
    conn = db.connect()
    parcalar = []
    for lg in ACTIVE_LEAGUES:
        df = backtest.load_league(conn, lg)
        log = add_fixture_features(team_match_log(df))
        log["ana_lig"] = lg
        parcalar.append(log)
    log = pd.concat(parcalar, ignore_index=True)

    print("=== 1. KAPSAM ===")
    print(f"toplam takim-mac satiri : {len(log):,}")
    hesapli = log["rest_days"].notna()
    print(f"rest_days hesaplanabilir: {hesapli.sum():,} (%{100*hesapli.mean():.1f})")
    print("  (eksik = sezonun ilk maci veya lig degisimi)")
    print(f"prev_opp dolu           : {log['prev_opp'].notna().sum():,}")

    print("\n=== 2. rest_days DAGILIMI (sezon ici) ===")
    r = log.loc[hesapli, "rest_days"]
    print(f"  medyan {r.median():.0f} | ort {r.mean():.1f} | "
          f"p05 {r.quantile(.05):.0f} p95 {r.quantile(.95):.0f} | maks {r.max():.0f}")
    kova = pd.cut(r, [0, 3, 4, 6, 8, 11, 15, 1000],
                  labels=["<=3", "4", "5-6", "7-8", "9-11", "12-15", "16+"])
    tab = kova.value_counts().sort_index()
    for k, v in tab.items():
        print(f"    {str(k):>6}: {v:6,d}  (%{100*v/len(r):4.1f})")

    print("\n=== 3. MIDWEEK PAYI ===")
    print(f"  Sal/Car/Per maci: %{100*log['midweek'].mean():.1f}")
    print("  gun dagilimi:")
    for d, v in log["dow"].value_counts().sort_index().items():
        ad = ["Pzt", "Sal", "Car", "Per", "Cum", "Cmt", "Paz"][d]
        print(f"    {ad}: {v:6,d} (%{100*v/len(log):4.1f})")

    print("\n=== 4. AVRUPA/KUPA KOR NOKTASI ===")
    print("  Lig verisi kupa/Avrupa maclarini ICERMEZ. Gercek dinlenme,")
    print("  olculenden KISA olabilir. Olcum hatasinin takim gucuyle korele")
    print("  olup olmadigini takim bazinda 'uzun lig araligi' payiyla vekilliyoruz.")
    # takim basina ortalama lig araligi; guc vekili = takimin lig ici mac sayisi
    # DEGIL, sezon puani da degil (hedefe bakmamak icin) -> yalnizca yapisal:
    # ust lig mi feeder mi + takim basina aralik varyansi
    t = (log[hesapli].groupby(["ana_lig", "team"])
         .agg(n=("rest_days", "size"), ort=("rest_days", "mean"),
              uzun_pay=("rest_days", lambda s: float((s >= 9).mean())))
         .reset_index())
    t = t[t["n"] >= 30]
    print(f"\n  takim sayisi (n>=30 mac): {len(t)}")
    print(f"  takim bazinda 'aralik>=9 gun' payi: medyan %{100*t['uzun_pay'].median():.1f}"
          f" | p10 %{100*t['uzun_pay'].quantile(.10):.1f}"
          f" | p90 %{100*t['uzun_pay'].quantile(.90):.1f}")
    print("  -> p10-p90 acikligi buyukse, olcum hatasi takimlar arasi SISTEMATIK")
    print("     farklidir (Avrupa oynayanlar). Kucukse kor nokta sinirli.")
    print("\n  En yuksek 'uzun aralik' payli 12 takim (Avrupa vekili):")
    for _, s in t.nlargest(12, "uzun_pay").iterrows():
        print(f"    {s['ana_lig']:4s} {s['team'][:24]:<24} n={s['n']:3.0f} "
              f"ort={s['ort']:5.1f}g  uzun%={100*s['uzun_pay']:4.1f}")

    print("\n=== 5. SEZON EVRESI ===")
    print(f"  sezon ici mac sirasi (match_no) maks: {log['match_no'].max()}")
    ms = log.groupby(["ana_lig", "season"])["match_no"].max()
    print(f"  sezon basina maks mac: medyan {ms.median():.0f} "
          f"(min {ms.min():.0f}, maks {ms.max():.0f})")

    print("\n=== 6. VARYANS KONTROLU (ozellik ise yarar mi?) ===")
    print("  Bir ozellik ancak MAC ICI degisiyorsa bilgi tasir.")
    ic = log[hesapli].groupby(["ana_lig", "team"])["rest_days"].std()
    print(f"  takim ici rest_days std: medyan {ic.median():.2f} gun")
    print(f"  genel std: {r.std():.2f} gun")
    print("  -> takim ici std genel std'ye yakinsa ozellik takim sabitine")
    print("     indirgenmez, gercek mac-ici varyasyon vardir.")


if __name__ == "__main__":
    main()
