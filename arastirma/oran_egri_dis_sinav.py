"""Oran-eğrisi karışımının DIŞ DOĞRULAMA sınavı (2026-08-30, ÖN-KAYITLI).

Ön-koşul ölçümü (arastirma/oran_egri_onkosul.py) oran→İY/MS eğrisinin
canlı C1'i F2 evreninde (E0/SP1/I1/F1/T1/B1) yendiğini gösterdi. Üretim
değişikliği kararı bu betikteki DIŞ evren sınavına bağlıdır — C2'nin
kabul/red emsali (htft_c1_c2 sınavı, 2026-07-29) gibi: karar, sayıları
görülmüş evrenle verilemez.

ÖN-KAYIT (koşumdan önce donduruldu):
- EVREN: data/htft_c1c2.csv — D1/N1/P1/G1, 2.630 maç, 2023-08-18+;
  F2'ye ve ön-koşul ölçümüne HİÇ girmemiş dış evren. C1 tahminleri
  walk-forward.
- EĞRİ: ön-koşuldakiyle AYNI kurulum — pH desili × pD tercili 24 hücre,
  Laplace α=1, havuz Matches_ext < 2023-08-01 (test dönemi öncesi;
  sızıntı yok). Kenarlar ve tablo havuzdan türetilir, optimize edilmez.
- ADAY: mix = 0.5·C1 + 0.5·eğri — ağırlık SABİT 0.5 (LIVE_XG_ALPHA
  emsali; ızgara araması YAPILMAZ).
- PLASEBO: mix_p = 0.5·C1 + 0.5·global9 (havuzun 9-sınıf marjinal
  frekansı — oran bilgisi taşımaz, yalnız shrinkage). Kazancın kaynağını
  ayırır.
- EŞLEME: (lig, tarih, gerçekleşme) üçlüsü TEKİLSE bağlanır (fail-closed,
  seçilimli ama iki tarafa simetrik); tekil-gün alt kümesi seçilimsiz
  kontrol olarak ayrıca raporlanır.
- BİRİNCİL KRİTER: ΔLL9(C1→mix), gün-kümeli tohumlu bootstrap (10.000,
  tohum 20260830) tek yönlü %95 alt sınırı ≥ δ = 0.0005 (F2 δ'sı).
- İKİNCİL KRİTER (dürüstlük): ΔLL9(C1→mix) > ΔLL9(C1→mix_p) nokta
  düzeyinde — kazanç oran BİLGİSİNDEN gelmeli; plasebo aynı kazancı
  veriyorsa doğru düzeltme genel shrinkage'dır ve eğri iddiası düşer.
- KARAR: iki kriter birden sağlanırsa GEÇER → üretimde ht_ft tahminine
  karışım (etiket `+htft-c1e`); aksi hâlde karışım üretime GİRMEZ
  (radar'ın ampirik kolonu panel bilgisidir, bu karardan bağımsız).

    python arastirma/oran_egri_dis_sinav.py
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
KESIM = "2023-08-01"
ALFA = 1.0
DELTA = 0.0005
SEED = 20260830
H2S = {"H": "1", "D": "X", "A": "2"}


def ll_vec(pm, y):
    return -np.log(np.clip((pm * y).sum(axis=1), EPS, 1))


def gun_boot_alt(fark, gunler, n=10_000):
    rng = np.random.default_rng(SEED)
    gf = pd.DataFrame({"g": gunler.values, "f": fark}).groupby("g").f.agg(
        ["sum", "count"])
    idx = rng.integers(0, len(gf), size=(n, len(gf)))
    boot = (gf["sum"].to_numpy()[idx].sum(axis=1)
            / gf["count"].to_numpy()[idx].sum(axis=1))
    return float(np.percentile(boot, 5)), float(np.percentile(boot, 2.5)), \
        float(np.percentile(boot, 97.5))


def main() -> int:
    me = pd.read_csv(VERI / "Matches_ext.csv",
                     usecols=["Division", "MatchDate", "FTResult", "HTResult",
                              "OddHome", "OddDraw", "OddAway"])
    me = me.dropna().query("OddHome>1 and OddDraw>1 and OddAway>1")
    me["iyms"] = me.HTResult.map(H2S) + "/" + me.FTResult.map(H2S)
    inv = 1 / me[["OddHome", "OddDraw", "OddAway"]].to_numpy()
    p = inv / inv.sum(axis=1)[:, None]
    me["pH"], me["pD"] = p[:, 0], p[:, 1]

    egit = me[me.MatchDate < KESIM].copy()
    ph_k = np.quantile(egit.pH, np.linspace(0, 1, 9))
    pd_k = np.quantile(egit.pD, np.linspace(0, 1, 4))

    def hucre(df):
        hi = np.clip(np.searchsorted(ph_k, df.pH, side="right") - 1, 0, 7)
        di = np.clip(np.searchsorted(pd_k, df.pD, side="right") - 1, 0, 2)
        return hi * 3 + di

    egit["hucre"] = hucre(egit)
    tab = {}
    for h, g in egit.groupby("hucre"):
        s = g.iyms.value_counts().reindex(SINIFLAR).fillna(0).to_numpy()
        tab[h] = (s + ALFA) / (s.sum() + ALFA * 9)
    say = egit.iyms.value_counts().reindex(SINIFLAR).fillna(0).to_numpy()
    global9 = (say + ALFA) / (say.sum() + ALFA * 9)
    print(f"eğri havuzu {len(egit)} maç (< {KESIM}); "
          f"global 2/1 %{100*global9[SINIFLAR.index('2/1')]:.2f}")

    dis = pd.read_csv(VERI / "htft_c1c2.csv")
    test = me[me.MatchDate >= KESIM].copy()

    def degerlendir(F, M, etiket):
        M = M.copy()
        M["hucre"] = hucre(M)
        amp = np.vstack([tab[h] for h in M.hucre])
        c1 = F[[f"C1|{s}" for s in SINIFLAR]].to_numpy()
        y = pd.get_dummies(F.gercek).reindex(
            columns=SINIFLAR, fill_value=0).to_numpy().astype(float)
        mix = 0.5 * c1 + 0.5 * amp
        mix_p = 0.5 * c1 + 0.5 * np.tile(global9, (len(F), 1))
        d_mix = ll_vec(c1, y) - ll_vec(mix, y)          # + = mix iyi
        d_pla = ll_vec(c1, y) - ll_vec(mix_p, y)
        alt5, a25, u975 = gun_boot_alt(d_mix, F.tarih)
        print(f"\n[{etiket}] n={len(F)}")
        print(f"  ll: C1={ll_vec(c1, y).mean():.4f}  mix={ll_vec(mix, y).mean():.4f}  "
              f"salt-eğri={ll_vec(np.asarray(amp), y).mean():.4f}  "
              f"plasebo-mix={ll_vec(mix_p, y).mean():.4f}")
        print(f"  ΔLL(C1→mix) nokta {d_mix.mean():+.5f}  tek yönlü %95 alt "
              f"{alt5:+.5f}  iki yönlü [{a25:+.5f}, {u975:+.5f}]")
        print(f"  ΔLL(C1→plasebo) nokta {d_pla.mean():+.5f}")
        j = SINIFLAR.index("2/1")
        print(f"  2/1: gerçek %{100*y[:, j].mean():.2f}  C1 %{100*c1[:, j].mean():.2f}  "
              f"mix %{100*mix[:, j].mean():.2f}")
        return d_mix.mean(), alt5, d_pla.mean()

    # birincil evren: üçlü-anahtar tekil eşleme
    idxler = test.groupby(["Division", "MatchDate", "iyms"]).indices
    es = [(i, v[0]) for i, r in dis.iterrows()
          for v in [idxler.get((r.lig, r.tarih, r.gercek))]
          if v is not None and len(v) == 1]
    F = dis.loc[[a for a, _ in es]].reset_index(drop=True)
    M = test.iloc[[b for _, b in es]].reset_index(drop=True)
    nokta, alt, pla = degerlendir(F, M, "BİRİNCİL — üçlü-anahtar")

    # seçilimsiz kontrol
    dg = dis.groupby(["lig", "tarih"]).size()
    mg = test.groupby(["Division", "MatchDate"]).size()
    tekil = sorted(set(dg[dg == 1].index) & set(mg[mg == 1].index))
    if tekil:
        F2 = dis.set_index(["lig", "tarih"]).loc[tekil].reset_index()
        M2 = test.set_index(["Division", "MatchDate"]).loc[tekil].reset_index()
        ayni = (F2.gercek == M2.iyms)
        print(f"\ntekil-gün tutarlılık: %{100*ayni.mean():.1f} "
              f"({int(ayni.sum())}/{len(ayni)})")
        degerlendir(F2[ayni].reset_index(drop=True),
                    M2[ayni].reset_index(drop=True), "KONTROL — tekil-gün")

    print("\n" + "=" * 70)
    k1 = alt >= DELTA
    k2 = nokta > pla
    print(f"KRİTER 1 (alt sınır {alt:+.5f} ≥ δ={DELTA}): "
          + ("SAĞLANDI" if k1 else "SAĞLANMADI"))
    print(f"KRİTER 2 (mix {nokta:+.5f} > plasebo {pla:+.5f}): "
          + ("SAĞLANDI" if k2 else "SAĞLANMADI"))
    print("KARAR: " + ("GEÇER — üretime karışım (+htft-c1e)"
                       if k1 and k2 else "KALIR — karışım üretime girmez"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
