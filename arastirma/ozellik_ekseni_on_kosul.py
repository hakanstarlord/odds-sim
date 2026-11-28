"""OZELLIK EKSENI ON KOSUL SINAVI (2026-08-25/26) — SONUC: KALDI.

SORU: data/Matches_ext.csv'de ATIL duran kolonlar (sut, isabetli sut, faul,
Elo, form) 1x2 ve totals tahminini iyilestirir mi? Hakan bu yonu secmisti;
sinav yonu CURUTTU ve kod yazilmadi.

NEDEN YALNIZ BU IKI MARKET: canli olcumde konsensus derinligi olan tek iki
market bunlar (1x2 26 buro, totals 17 buro); egzotiklerin hepsi 1-2 buro
(korner 1, btts 2, ht_1x2 1) ve MIN_BOOKMAKERS=3 onlari kapatiyor.

IKI KAPI VAR VE IKINCISI BELIRLEYICI:
  Kapi 1 — sut, GOLUN kendisinin otesinde bilgi tasiyor mu?  -> GECTI
  Kapi 2 — o bilgi PIYASA FIYATININ otesinde mi?             -> KALDI

Kapi 1 tek basina DEGERSIZDIR ve bu deponun 5 reddi bunun kanitidir
(fikstur baglami, Bayesyen onsel, A1 state-space, p_cal stacking, lig
bazli blend): "kalibrasyonda piyasa kazanir, ROI'de model-piyasa
AYRISMASI gerekir". Zaten fiyatlanmis veriyle kalibrasyonu iyilestirmek
modeli piyasaya YAKLASTIRIR, yani ayrismayi ve aday sayisini DUSURUR —
lig bazli blend reddinde olculen mekanizma buydu (499 -> 38 bahis).

PLASEBO AYAGI SART: piyasa logitlerinin katsayilari serbest oldugu icin
model piyasayi yeniden kalibre edebilir ve ILGISIZ bir ozellik bile
pozitif dLL uretebilir. Gercek sinyal ancak bu TABANLA kiyaslanarak
okunur (H2 turunun dersi: plasebo 1e-5 gurultuyle "gecmisti").

KOSUM:  python arastirma/ozellik_ekseni_on_kosul.py
Tohum sabit; ag istemez, DB'ye dokunmaz, salt okur.
"""

import sys
from collections import defaultdict

import numpy as np
import pandas as pd

TOHUM = 20260826
LIGLER = ("E0", "I1", "F1", "SP1", "D1", "T1", "B1")
ILK_YIL = "2015"
TEST_ILK_SEZON = "2022"      # egitim 2015-2021, TEST 2022-2025 (ileriye donuk)
ISINMA = 5                   # takim basina ilk N mac sinyale girmez (sizinti yok)
DELTA_CAL = 0.0005           # dondurulmus kalibrasyon esigi
CSV = "data/Matches_ext.csv"


def _veri() -> pd.DataFrame:
    kol = ["Division", "MatchDate", "HomeTeam", "AwayTeam", "FTHome", "FTAway",
           "FTResult", "HomeTarget", "AwayTarget", "HomeFouls", "AwayFouls",
           "MaxHome", "MaxDraw", "MaxAway", "MaxOver25", "MaxUnder25"]
    df = pd.read_csv(CSV, usecols=kol)
    df = df[df.Division.isin(LIGLER)]
    df = df[df.MatchDate.str[:4] >= ILK_YIL].dropna(subset=kol[4:])
    df = df.sort_values("MatchDate").reset_index(drop=True)
    df["sezon"] = df.MatchDate.str[:4]
    return df


def _sizintisiz_sinyaller(df: pd.DataFrame) -> pd.DataFrame:
    """Her mac icin YALNIZ o mactan ONCEKI maclardan turetilmis ortalamalar.

    Genisleyen pencere, (lig, sezon, takim) kirilimi. Isinma doldurulmadan
    satir sinyale girmez — yoksa ilk maclarda tek gozlemlik gurultu olcume
    karisir."""
    kolonlar = {"isb": ("HomeTarget", "AwayTarget"),
                "faul": ("HomeFouls", "AwayFouls")}
    top: dict = {k: defaultdict(float) for k in kolonlar}
    adet: dict = defaultdict(int)
    fark = {k: [] for k in kolonlar}
    toplam = {k: [] for k in kolonlar}
    hazir = []
    for r in df.itertuples(index=False):
        ke = (r.Division, r.sezon, r.HomeTeam)
        kd = (r.Division, r.sezon, r.AwayTeam)
        ne, nd = adet[ke], adet[kd]
        hazir.append(ne >= ISINMA and nd >= ISINMA)
        for k in kolonlar:
            if ne and nd:
                e, d = top[k][ke] / ne, top[k][kd] / nd
                fark[k].append(e - d)
                toplam[k].append(e + d)
            else:
                fark[k].append(np.nan)
                toplam[k].append(np.nan)
        for k, (he, de) in kolonlar.items():
            top[k][ke] += getattr(r, he)
            top[k][kd] += getattr(r, de)
        adet[ke] += 1
        adet[kd] += 1
    out = df.copy()
    for k in kolonlar:
        out[f"fark_{k}"] = fark[k]
        out[f"toplam_{k}"] = toplam[k]
    out["hazir"] = hazir
    return out[out.hazir & out.fark_isb.notna() & out.fark_faul.notna()].copy()


def _dll(piyasa, y, sinyal, egt, tst, gun, ikili):
    """Piyasa-yalniz ile piyasa+sinyal arasindaki TEST log-loss farki.

    Pozitif = sinyal EKLIYOR. Gun-kumeli tohumlu bootstrap araligi doner
    (ayni gunun maclari bagimsiz degildir — Y-04/Y-09 ile ayni disiplin)."""
    from sklearn.linear_model import LogisticRegression

    lp = np.log(np.clip(piyasa, 1e-6, 1))

    def egit(X):
        m = LogisticRegression(max_iter=3000).fit(X[egt], y[egt])
        return m.predict_proba(X[tst])

    p1 = egit(lp)
    p2 = egit(np.hstack([lp, sinyal.reshape(-1, 1)]))
    yt = y[tst]
    if ikili:
        k1 = np.where(yt == 1, p1[:, 1], p1[:, 0])
        k2 = np.where(yt == 1, p2[:, 1], p2[:, 0])
    else:
        k1 = p1[np.arange(len(yt)), yt]
        k2 = p2[np.arange(len(yt)), yt]
    l1 = -np.log(np.clip(k1, 1e-12, 1))
    l2 = -np.log(np.clip(k2, 1e-12, 1))

    rng = np.random.default_rng(TOHUM)
    gunler = np.unique(gun)
    yer = {g: np.where(gun == g)[0] for g in gunler}
    ornek = []
    for _ in range(2000):
        sec = np.concatenate([yer[g] for g in rng.choice(gunler, len(gunler), replace=True)])
        ornek.append(l1[sec].mean() - l2[sec].mean())
    return l1.mean() - l2.mean(), np.percentile(ornek, 2.5), np.percentile(ornek, 97.5)


def kapi1(d: pd.DataFrame) -> None:
    """Sut, GOLUN otesinde gelecek golu kestiriyor mu? (xG'nin dayandigi onkosul)"""
    ev = d[["Division", "sezon", "MatchDate", "HomeTeam", "FTHome", "HomeTarget"]]
    ev.columns = ["lig", "sezon", "tarih", "takim", "gol", "isabet"]
    dep = d[["Division", "sezon", "MatchDate", "AwayTeam", "FTAway", "AwayTarget"]]
    dep.columns = ["lig", "sezon", "tarih", "takim", "gol", "isabet"]
    uzun = pd.concat([ev, dep]).sort_values("tarih")
    kayit = []
    for _, g in uzun.groupby(["lig", "sezon", "takim"]):
        if len(g) < 16:
            continue
        y = len(g) // 2
        h1, h2 = g.iloc[:y], g.iloc[y:]
        kayit.append((h1.gol.mean(), h1.isabet.mean(), h2.gol.mean()))
    k = np.array(kayit)

    def r2(sutunlar, hedef):
        X = np.column_stack([np.ones(len(hedef))] + list(sutunlar))
        beta, *_ = np.linalg.lstsq(X, hedef, rcond=None)
        tah = X @ beta
        return 1 - ((hedef - tah) ** 2).sum() / ((hedef - hedef.mean()) ** 2).sum()

    gol1, isb1, gol2 = k[:, 0], k[:, 1], k[:, 2]
    a, b = r2([gol1], gol2), r2([gol1, isb1], gol2)
    rng = np.random.default_rng(TOHUM)
    d2 = [r2([gol1[i], isb1[i]], gol2[i]) - r2([gol1[i]], gol2[i])
          for i in (rng.integers(0, len(k), len(k)) for _ in range(2000))]
    lo, hi = np.percentile(d2, 2.5), np.percentile(d2, 97.5)
    print(f"\n=== KAPI 1: sut, GOLUN otesinde bilgi tasiyor mu? (n={len(k)} takim-sezon) ===")
    print(f"   H2 gol oranini aciklayan R2 — yalniz gecmis gol : {a:.4f}")
    print(f"                                gol + isabetli sut : {b:.4f}  (delta {b - a:+.4f})")
    print(f"   delta R2 %95 bootstrap: [{lo:+.4f}, {hi:+.4f}] -> "
          f"{'GECTI (sifiri disliyor)' if lo > 0 else 'KALDI'}")


def kapi2(d: pd.DataFrame) -> None:
    """O bilgi PIYASA FIYATININ otesinde mi? BELIRLEYICI KAPI, plasebo kontrollu."""
    egt = (d.sezon < TEST_ILK_SEZON).values
    tst = (d.sezon >= TEST_ILK_SEZON).values
    gun = d.MatchDate.values[tst]

    inv = 1 / d[["MaxHome", "MaxDraw", "MaxAway"]].values
    p_1x2 = inv / inv.sum(axis=1, keepdims=True)
    y_1x2 = d.FTResult.map({"H": 0, "D": 1, "A": 2}).values

    inv2 = 1 / d[["MaxOver25", "MaxUnder25"]].values
    p_tot = inv2 / inv2.sum(axis=1, keepdims=True)
    y_tot = ((d.FTHome + d.FTAway) > 2.5).astype(int).values

    print(f"\n=== KAPI 2: piyasanin otesinde mi? (TEST {TEST_ILK_SEZON}+, n={tst.sum()}) ===")
    print("   (pozitif dLL = sinyal EKLIYOR; plasebo = ayni boru hattinda FAUL)")
    sonuc = {}
    for ad, piyasa, y, gercek, plasebo, ikili in (
            ("1x2", p_1x2, y_1x2, d.fark_isb.values, d.fark_faul.values, False),
            ("totals", p_tot, y_tot, d.toplam_isb.values, d.toplam_faul.values, True)):
        g, glo, ghi = _dll(piyasa, y, gercek, egt, tst, gun, ikili)
        p, plo, phi = _dll(piyasa, y, plasebo, egt, tst, gun, ikili)
        print(f"   {ad:7s} GERCEK  dLL {g:+.5f}  [{glo:+.5f}, {ghi:+.5f}]")
        print(f"   {ad:7s} PLASEBO dLL {p:+.5f}  [{plo:+.5f}, {phi:+.5f}]")
        sonuc[ad] = (g, p)

    print(f"\n=== HUKUM (delta_cal = {DELTA_CAL}) ===")
    for ad, (g, p) in sonuc.items():
        net = g - p
        print(f"   {ad:7s} gercek-plasebo = {net:+.5f} -> "
              f"{'GECER' if net > DELTA_CAL else 'KALIR'}")


def main() -> int:
    ham = _veri()
    print(f"mac: {len(ham)} | ligler: {', '.join(LIGLER)} | {ILK_YIL}+")
    d = _sizintisiz_sinyaller(ham)
    print(f"sinyali hazir mac (isinma {ISINMA} atlandi): {len(d)}")
    kapi1(ham)
    kapi2(d)
    print("\nNOT: Kapi 1 gecer, Kapi 2 KALIR. Kapi 1 tek basina degersizdir —")
    print("bu deponun 5 reddi bunun kanitidir. Ayrinti: CLAUDE.md REDDEDILENLER.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
