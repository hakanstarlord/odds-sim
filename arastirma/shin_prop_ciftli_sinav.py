"""Shin vs proportional devig: ON-KAYITLI ciftli proper-score sinavi.

8. dis belge (2026-08-20, O7): kanonik defterde iki devig'in Kelly ROI'si
0,07 puanla ayniydi (nokta tahmini) ama PAIRED proper-score testi hic
yapilmadi — "Shin ustunlugu" hep varsayimdi (roi.py docstring'i "sahte EV
filtreleme etkisi gorunur olsun diye" der, olcmez). Bu betik o testi kosar.

ON-KAYIT (kosumdan once donduruldu; TEK BAKIS — sonuc ne cikarsa rapora o
yazilir, esik/evren sonradan oynanmaz):
- Evren: DB'de fetched_at='closing' + bookmaker='bet365' (FD Avg = piyasa
  ortalamasi; ad yaniltici, olcum ext_odds.py'de) fiyati TAM olan satirlar
  (1x2: H/D/A uclusu; totals: over2.5+under2.5 cifti), sonucu yazilmis
  TUM maclar. Lig kumesi roi_calib.csv'den okunur.

  >>> PROTOKOL DUZELTMESI (evren-kontrol modunda, METRIK OKUNMADAN):
  ilk on-kayit calib evreniyle hizalama (roi.py seasons[2:] dilimi)
  istiyordu. --evren-kontrol kosumu bunun yeniden KURULAMADIGINI gosterdi:
  DB bugun, kanonik defterin dondugu 2026-07-24'ten SONRA gelen 2526
  sezon satirlarini da tasiyor (daily tarihsel tazelemesi 'closing'
  etiketiyle yazar) ve seasons[2:] listeleri artik calib'inkinden farkli
  kesiyor (G1'de closing listesi 2 sezon -> [2:] BOS, lig tumden dusuyor;
  D1/N1 ters yonde sapiyor). Duzeltmenin dayanagi metodolojik: devig
  kiyasinda HICBIR PARAMETRE OGRENILMIYOR (shin/prop kapali formuller),
  egitim/test dilimlemesinin korudugu sey burada yok — tam kume hem mesru
  hem daha guclu test. Calib kancasi bu yuzden kapsam DOKUMUNE cevrildi
  (evrenler bilincli farkli; birebirlik artik beklenen degil).
- Birincil metrik: mac+market basina fark = LL_prop - LL_shin
  (LL = -ln p_devig(gerceklesen); POZITIF = Shin iyi). Tum satirlar
  havuzlanmis ortalama fark.
- Istatistik: gun-kumeli tohumlu bootstrap (10.000 orneklem, seed=20260821),
  iki yonlu %95 yuzdelik araligi.
- Asgari etki: DELTA_CAL = 0.0005 (projenin yerlesik kalibrasyon esigi).
- KARAR KURALI: |ortalama fark| >= DELTA_CAL VE %95 aralik 0'i dislarsa
  kazanan ilan edilir; aksi halde AYIRT EDILEMEZ -> yerlesik (Shin) kalir.
- Ikincil (BILGI, karara girmez): market ve lig kirilimi.
- Kapsam dokumu: (lig, market) mac sayilari ve tarih araligi basilir;
  calib satir sayilari YALNIZ BILGI olarak yanina konur (1x2 uc satir/mac,
  totals tek satir/mac orani ile) — evrenler bilincli farklidir.
- Protokol temizligi: --evren-kontrol bayragi yalniz evren + kapsami basar,
  metrik BASMAZ — evren hizalamasi sonuca bakmadan yapilabilsin (tek-bakis
  kurali metrik icindir, evren dogrulamasi icin degil).

SALT OKUR: DB'ye ve kanonik defterlere yazmaz; cikti data/shin_prop_sinav.csv
(mac bazli paired defter) + stdout.
"""

import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odds_sim.value import shin_probs  # noqa: E402

DB = Path("data/odds_sim.db")
CALIB = Path("data/roi_calib.csv")
CIKTI = Path("data/shin_prop_sinav.csv")
DELTA_CAL = 0.0005
SEED = 20260821
N_BOOT = 10_000
TOTALS_KEYS = ("over2.5", "under2.5")


def _evren(conn, ligler: set) -> pd.DataFrame:
    # Sezon dilimi YOK (protokol duzeltmesi, docstring): devig kiyasi
    # parametre ogrenmez, tam kume mesru ve daha guclu.
    raw = pd.read_sql_query(
        """SELECT m.id AS match_id, m.league,
                  date(m.match_date) AS gun, m.ftr, m.fthg, m.ftag,
                  o.market, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE o.fetched_at = 'closing' AND o.bookmaker = 'bet365'
                 AND m.ftr IS NOT NULL
                 AND o.market IN ('1x2', 'totals')""", conn)
    return raw[raw["league"].isin(ligler)]


def _ll_cifti(grup: pd.DataFrame) -> tuple[float, float] | None:
    """Tek mac+market: (LL_shin, LL_prop). Kume TAM degilse None."""
    fiyat = dict(zip(grup["outcome"], grup["price"]))
    market = grup["market"].iloc[0]
    if market == "1x2":
        keys = ["H", "D", "A"]
        gercek = grup["ftr"].iloc[0]
    else:
        keys = list(TOTALS_KEYS)
        fthg, ftag = grup["fthg"].iloc[0], grup["ftag"].iloc[0]
        if pd.isna(fthg) or pd.isna(ftag):
            return None
        gercek = "over2.5" if fthg + ftag >= 3 else "under2.5"
    if set(keys) - set(fiyat) or gercek not in keys:
        return None
    prices = [float(fiyat[k]) for k in keys]
    if min(prices) <= 1.0:
        return None
    shin = dict(zip(keys, shin_probs(prices)))
    inv = 1 / np.array(prices)
    prop = dict(zip(keys, inv / inv.sum()))
    return -float(np.log(shin[gercek])), -float(np.log(prop[gercek]))


def _gun_kumeli_ci(fark: pd.Series, gunler: pd.Series) -> tuple[float, float]:
    rng = np.random.default_rng(SEED)
    gun_gruplari = {g: v.to_numpy() for g, v in fark.groupby(gunler)}
    anahtarlar = np.array(list(gun_gruplari))
    ortalar = np.empty(N_BOOT)
    for i in range(N_BOOT):
        secim = rng.choice(anahtarlar, size=len(anahtarlar), replace=True)
        ortalar[i] = np.concatenate([gun_gruplari[g] for g in secim]).mean()
    return float(np.percentile(ortalar, 2.5)), float(np.percentile(ortalar, 97.5))


def main(yalniz_evren: bool = False) -> None:
    calib = pd.read_csv(CALIB)
    ligler = set(calib["league"].unique())
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    raw = _evren(conn, ligler)
    conn.close()

    satirlar = []
    for (mid, market), grup in raw.groupby(["match_id", "market"]):
        cift = _ll_cifti(grup)
        if cift is None:
            continue
        ll_shin, ll_prop = cift
        satirlar.append({
            "match_id": mid, "league": grup["league"].iloc[0],
            "gun": grup["gun"].iloc[0], "market": market,
            "ll_shin": ll_shin, "ll_prop": ll_prop,
            "fark": ll_prop - ll_shin})
    df = pd.DataFrame(satirlar)

    print("=== Shin vs proportional: ciftli proper-score sinavi ===")
    print(f"  evren: {len(df)} mac+market satiri | "
          f"{df['match_id'].nunique()} mac | {df['gun'].nunique()} gun")

    # Kapsam dokumu (BILGI): calib evreni bilincli farklidir (donmus
    # 2026-07-24 kesiti + model-egitim dilimi); yanyana yalniz olcek
    # karsilastirmasi icin basilir.
    print(f"  tarih araligi: {df['gun'].min()} -> {df['gun'].max()}")
    bizim = df.groupby(["league", "market"]).size()
    calib_satir = calib.groupby(["league", "market"]).size()
    bolen = pd.Series(
        [3 if m == "1x2" else 1 for _, m in calib_satir.index],
        index=calib_satir.index)
    calib_mac = (calib_satir / bolen).round().astype(int)
    kiyas = pd.DataFrame({"sinav": bizim, "calib_bilgi": calib_mac}) \
        .fillna(0).astype(int)
    print(kiyas.to_string())
    if yalniz_evren:
        print("  (--evren-kontrol: metrik basilmadi, csv yazilmadi)")
        return
    df.to_csv(CIKTI, index=False)

    ort = float(df["fark"].mean())
    lo, hi = _gun_kumeli_ci(df["fark"], df["gun"])
    print(f"\n  BIRINCIL: ortalama fark (LL_prop - LL_shin) = {ort:+.6f}")
    print(f"  %95 gun-kumeli bootstrap araligi: [{lo:+.6f}, {hi:+.6f}]"
          f"  (n_boot={N_BOOT}, seed={SEED})")
    print(f"  asgari etki DELTA_CAL = {DELTA_CAL}")
    anlamli = abs(ort) >= DELTA_CAL and (lo > 0 or hi < 0)
    if anlamli:
        kazanan = "SHIN" if ort > 0 else "PROPORTIONAL"
        print(f"  KARAR: {kazanan} ustun (on-kayitli kurala gore)")
    else:
        print("  KARAR: AYIRT EDILEMEZ -> yerlesik (Shin) kalir")

    print("\n  Ikincil kirilim (BILGI):")
    for market, g in df.groupby("market"):
        print(f"    {market:7s}: n={len(g):5d}  ort {g['fark'].mean():+.6f}")
    for lig, g in df.groupby("league"):
        print(f"    {lig:4s}: n={len(g):5d}  ort {g['fark'].mean():+.6f}")


if __name__ == "__main__":
    import sys
    main(yalniz_evren="--evren-kontrol" in sys.argv)
