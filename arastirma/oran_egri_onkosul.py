"""Oran-komşuluğu ("benzer oranlı geçmiş maçlar") ön-koşul sınavı (2026-08-30).

Hakan'ın gözlemi: "çok para tutturanlar Bet365 açılışını geçmiş maçlarla
karşılaştırıyor; oranlar aynıysa o maçta olan (2/1, bol gol) bu maçta da
olabilir sayıyor." Bu betik iddiayı İKİ katmana ayırıp ölçer:

  TEST 1 — ÇEKİRDEK EFSANE: benzer-oran dilimlerinde 1X2 gerçekleşme,
    oranın imasından sapıyor mu? (Sapmıyorsa yöntem piyasayı yeniden
    keşfeder; "kazananlar" hayatta kalma yanlılığıdır.)
  TEST 2 — DEĞERLİ ÇEKİRDEK: 1X2 oran profili (pH desili × pD tercili,
    24 hücre) → İY/MS 9-sınıf ampirik dağılımı. Canlı C1 modeli İY/MS'yi
    SALT gol modelinden türetir (piyasa bilgisi yok) — eğri o bilgiyi
    taşıyorsa C1'i yenebilir.
  TEST 3 — "BOL GOL": 1X2-koşullu O2.5 frekansı vs totals piyasa iması.

Veri: data/Matches_ext.csv (230K maç; oranlar + FT/HT skor) +
data/htft_f2.csv (F2 sınavının walk-forward C1 tahminleri, 5.612 maç).
Sızıntı yok: eğri YALNIZ 2023-08-01 öncesinden kurulur (F2 test başlangıcı);
C1 tarafı zaten walk-forward.

Eşleme (F2'de maç kimliği yok): (lig, tarih, İY/MS-gerçekleşme) üçlüsü
TEKİLSE bağlanır, çoklu aday düşer (fail-closed). Bu, yaygın sonuçları
eleyip kohortu nadir-sonuç-zengin yapar (SEÇİLİM — kıyas iki tarafa aynı
uygulanır ama mutlak kalibrasyon okumaları kohorta özgüdür); kontrol
olarak SEÇİLİMSİZ tekil-gün eşlemesi de koşulur (o gün o ligde iki tarafta
da tek maç → eşleme sonuca hiç bakmaz; tutarlılık %100 ölçüldü).

İLK KOŞUM (2026-08-30) SONUÇLARI:
  Test 1: dilim sapmaları marj ölçeğinde, 30 dilim-ROI hücresi ~hepsi
    negatif → efsane ÇÜRÜDÜ.
  Test 2: eğri C1'i 9-sınıf log-loss'ta yener — seçilimli kohort (n=2.323)
    +0,0132 %95 [+0,0086, +0,0173]; seçilimsiz kontrol (n=406) +0,0231
    %95 [+0,0035, +0,0431]. C1 2/1'i her tercilde ~1,8× azımsıyor
    (radar karnesinin canlı bulgusunun büyük-N teyidi).
  Test 3: totals piyasası 1X2-koşullu gol frekansını ~0,007 hassasiyetle
    zaten biliyor → "bol gol" ekseni kenar değil.

    python arastirma/oran_egri_onkosul.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

VERI = Path(__file__).resolve().parent.parent / "data"
SINIFLAR = ["1/1", "1/X", "1/2", "X/1", "X/X", "X/2", "2/1", "2/X", "2/2"]
EPS = 1e-12
KESIM = "2023-08-01"          # F2 test döneminin başı — eğri bundan öncesinden
ALFA = 1.0                    # Laplace
SEED = 20260829
H2S = {"H": "1", "D": "X", "A": "2"}


def yukle_me() -> pd.DataFrame:
    me = pd.read_csv(VERI / "Matches_ext.csv",
                     usecols=["Division", "MatchDate", "FTResult", "HTResult",
                              "FTHome", "FTAway", "OddHome", "OddDraw",
                              "OddAway", "MaxHome", "MaxDraw", "MaxAway",
                              "Over25", "Under25"])
    me = me.dropna(subset=["OddHome", "OddDraw", "OddAway", "FTResult"])
    me = me[(me.OddHome > 1.0) & (me.OddDraw > 1.0) & (me.OddAway > 1.0)]
    inv = 1 / me[["OddHome", "OddDraw", "OddAway"]].to_numpy()
    p = inv / inv.sum(axis=1)[:, None]
    me["pH"], me["pD"] = p[:, 0], p[:, 1]
    me["iyms"] = me.HTResult.map(H2S) + "/" + me.FTResult.map(H2S)
    return me


def egri_kur(egit: pd.DataFrame):
    ph_k = np.quantile(egit.pH, np.linspace(0, 1, 9))
    pd_k = np.quantile(egit.pD, np.linspace(0, 1, 4))

    def hucre(df):
        hi = np.clip(np.searchsorted(ph_k, df.pH, side="right") - 1, 0, 7)
        di = np.clip(np.searchsorted(pd_k, df.pD, side="right") - 1, 0, 2)
        return hi * 3 + di

    tab = {}
    e = egit.copy()
    e["hucre"] = hucre(e)
    for h, g in e.groupby("hucre"):
        s = g.iyms.value_counts().reindex(SINIFLAR).fillna(0).to_numpy()
        tab[h] = (s + ALFA) / (s.sum() + ALFA * 9)
    return hucre, tab


def ll9(pm, y):
    return float(-np.log(np.clip((pm * y).sum(axis=1), EPS, 1)).mean())


def gun_boot(fark: np.ndarray, gunler: pd.Series, n=10_000):
    rng = np.random.default_rng(SEED)
    gf = pd.DataFrame({"g": gunler.values, "f": fark}).groupby("g").f.agg(
        ["sum", "count"])
    idx = rng.integers(0, len(gf), size=(n, len(gf)))
    boot = (gf["sum"].to_numpy()[idx].sum(axis=1)
            / gf["count"].to_numpy()[idx].sum(axis=1))
    return np.percentile(boot, 2.5), np.percentile(boot, 97.5)


def main() -> int:
    me = yukle_me()
    print(f"evren: {len(me)} oranlı+sonuçlu maç, ort. marj "
          f"{(1/me[['OddHome','OddDraw','OddAway']]).sum(axis=1).mean():.4f}")

    # TEST 1
    print("\n=== TEST 1 — benzer-oran dilimlerinde ima vs gerçekleşme ===")
    df = me.copy()
    df["dilim"] = pd.qcut(df.pH, 10, labels=False)
    t = df.groupby("dilim").apply(lambda g: pd.Series({
        "n": len(g), "ima_pH": g.pH.mean(),
        "gercek_H": (g.FTResult == "H").mean(),
        "ROI_H%": 100 * ((g.FTResult == "H") * (g.MaxHome - 1)
                         - (g.FTResult != "H")).mean(),
        "ROI_A%": 100 * ((g.FTResult == "A") * (g.MaxAway - 1)
                         - (g.FTResult != "A")).mean()}),
        include_groups=False)
    t["sapma"] = t.gercek_H - t.ima_pH
    print(t.to_string(float_format=lambda x: f"{x:+.3f}" if abs(x) < 1
          else f"{x:.1f}"))

    # TEST 2 — eğri vs C1
    print("\n=== TEST 2 — oran-eğrisi vs C1 (İY/MS, iki kohort) ===")
    ht = me.dropna(subset=["HTResult"])
    egit = ht[ht.MatchDate < KESIM]
    hucre, tab = egri_kur(egit)
    print(f"eğri havuzu {len(egit)} maç (< {KESIM}), 24 hücre")
    f2 = pd.read_csv(VERI / "htft_f2.csv")
    test = ht[ht.MatchDate >= KESIM].copy()

    def kiyas(F, M, etiket):
        M = M.copy()
        M["hucre"] = hucre(M)
        amp = np.vstack([tab[h] for h in M.hucre])
        c1 = F[[f"C1|{s}" for s in SINIFLAR]].to_numpy()
        y = pd.get_dummies(F.gercek).reindex(
            columns=SINIFLAR, fill_value=0).to_numpy().astype(float)
        fark = (-np.log(np.clip((c1 * y).sum(axis=1), EPS, 1))
                + np.log(np.clip((amp * y).sum(axis=1), EPS, 1)))
        alt, ust = gun_boot(fark, F.tarih)
        print(f"  {etiket}: n={len(F)}  C1 ll={ll9(c1, y):.4f}  "
              f"eğri ll={ll9(amp, y):.4f}  kazanç {fark.mean():+.5f} "
              f"%95 [{alt:+.5f}, {ust:+.5f}]  gerçek 2/1 "
              f"%{100*y[:, SINIFLAR.index('2/1')].mean():.2f}")

    # (a) üçlü-anahtar eşleme (seçilimli — kıyas simetrik)
    idxler = test.groupby(["Division", "MatchDate", "iyms"]).indices
    es = [(i, v[0]) for i, r in f2.iterrows()
          for v in [idxler.get((r.lig, r.tarih, r.gercek))] if v is not None
          and len(v) == 1]
    F = f2.loc[[a for a, _ in es]].reset_index(drop=True)
    M = test.iloc[[b for _, b in es]].reset_index(drop=True)
    kiyas(F, M, "üçlü-anahtar (seçilimli)")
    # (b) tekil-gün (seçilimsiz)
    f2g = f2.groupby(["lig", "tarih"]).size()
    meg = test.groupby(["Division", "MatchDate"]).size()
    tekil = sorted(set(f2g[f2g == 1].index) & set(meg[meg == 1].index))
    F2 = f2.set_index(["lig", "tarih"]).loc[tekil].reset_index()
    M2 = test.set_index(["Division", "MatchDate"]).loc[tekil].reset_index()
    ayni = (F2.gercek == M2.iyms)
    print(f"  tekil-gün tutarlılık: %{100*ayni.mean():.1f}")
    kiyas(F2[ayni].reset_index(drop=True), M2[ayni].reset_index(drop=True),
          "tekil-gün (seçilimsiz)  ")

    # TEST 3
    print("\n=== TEST 3 — 1X2-koşullu O2.5 vs totals piyasası ===")
    tt = me.dropna(subset=["Over25", "Under25", "FTHome", "FTAway"])
    tt = tt[(tt.Over25 > 1.0) & (tt.Under25 > 1.0)].copy()
    invt = 1 / tt[["Over25", "Under25"]].to_numpy()
    tt["p_o25"] = invt[:, 0] / invt.sum(axis=1)
    tt["o25"] = (tt.FTHome + tt.FTAway) >= 3
    tt["dilim"] = pd.qcut(tt.pH, 8, labels=False)
    t3 = tt.groupby("dilim").agg(n=("o25", "size"),
                                 piyasa=("p_o25", "mean"),
                                 gercek=("o25", "mean"))
    t3["fark"] = t3.gercek - t3.piyasa
    print(t3.to_string(float_format=lambda x: f"{x:+.4f}" if abs(x) < 0.05
          else f"{x:.3f}"))
    print(f"|gerçek − ima| ort: {t3.fark.abs().mean():.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
