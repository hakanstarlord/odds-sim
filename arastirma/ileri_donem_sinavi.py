"""ILERI DONEM NON-INFERIORITY SINAVI — karar betigi (DONDURULMUS protokol).

raporlar/ileri_donem_sinav_protokolu_2026-07-25.md'nin CALISAN uygulamasi.
Karar kurali asagidaki sabitlerde KILITLIDIR (tests/test_ileri_sinav.py
pinler); degisiklik yalniz sinav verisi gorulmeden mesrudur.

REVIZYON (25 Tem gece, kapanis-notu degerlendirmesinin iki karar-kritik
bulgusu uzerine — holdout hala baslamamisken):
1. SENARYO YENIDEN KURULUMU: her fiyat senaryosu roi.scenario_frame ile
   EV penceresini, MIN_PROB'u ve Kelly payini SENARYO FIYATINDAN yeniden
   kurar; tek secim senaryo EV'sine (ev_eff) gore yapilir. Ozgun fiyatla
   secilip senaryoda eksi-EV'ye dusen satir artik ELENIR.
2. GERCEKLESEN FIYAT ZORUNLU: dosya yoksa veya kapsam esigin altindaysa
   sonuc 'incomplete'tir (gecti DEGIL) — eniyi/b365 tablolari yalniz BILGI
   olarak basilir. Eksik-gerceklesen ayaklar diger senaryolarin orneklemini
   KIRPMAZ; dahil/haric iki uc ayri senaryo olarak kosulur.

Durumlar: gecti | kaldi | incomplete. Kosum (repo kokunden):
python arastirma/ileri_donem_sinavi.py --gerceklesen data/gerceklesen.csv
"""

import argparse
import hashlib
import json
import sys

sys.path.insert(0, ".")  # repo kokunden calistirin

import numpy as np
import pandas as pd

from odds_sim import roi
from odds_sim.settle import SLIP_RATE
from odds_sim.value import ACTIVE_LEAGUES

# ---- DONDURULMUS KARAR SABITLERI (protokol 2026-07-25 + ayni gun revizyonlari) ----
HOLDOUT_BASLANGIC = "2026-08-01"
DELTA_CAL = 0.0005
DELTA_ROI = 0.015
GUVEN = 0.95                    # tek yonlu
BOOT_N = 10_000
TOHUM = 20260801
BIRINCIL, GOLGE = "harman0.5", "harman0.25"
N_ORAN_TABANI = 0.70
GERCEKLESEN_MIN_KAPSAM = 0.80   # gated akis ayaklarinin en az %80'inde kayit
# dahil ucu: gerceklesen kaydi olmayan ayaklar B365 fiyati + slip vekiliyle
# oynanmis sayilir (tek-yumusak-buro emsali); haric ucu: yalniz kayitlilar.
# Slip yalnizca gerceklesen-OLMAYAN fiyatlara uygulanir (gerceklesen fiyat
# tanimi geregi slipsizdir).


def tek_yonlu_alt_sinir(ornekler, guven: float = GUVEN) -> float:
    return float(np.percentile(np.asarray(ornekler, dtype=float),
                               100 * (1 - guven)))


def tek_yonlu_ust_sinir(ornekler, guven: float = GUVEN) -> float:
    return float(np.percentile(np.asarray(ornekler, dtype=float), 100 * guven))


def konfig_ozeti() -> dict:
    ayarlar = {"holdout": HOLDOUT_BASLANGIC, "delta_cal": DELTA_CAL,
               "delta_roi": DELTA_ROI, "guven": GUVEN, "boot_n": BOOT_N,
               "tohum": TOHUM, "birincil": BIRINCIL, "golge": GOLGE,
               "n_oran_tabani": N_ORAN_TABANI,
               "gerceklesen_min_kapsam": GERCEKLESEN_MIN_KAPSAM}
    h = hashlib.sha256(json.dumps(ayarlar, sort_keys=True).encode())
    for yol in ("raporlar/ileri_donem_sinav_protokolu_2026-07-25.md", __file__):
        try:
            with open(yol, "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"?")
    return {"ayarlar": ayarlar, "sha256": h.hexdigest()}


def gerceklesen_yukle(yol: str) -> pd.DataFrame:
    """match_id,market,outcome,price kolonlu CSV; yinelenen anahtar SON
    kayitla cozulur (olcum guncellemesi) ve uyari basilir."""
    g = pd.read_csv(yol)
    once = len(g)
    g = g.drop_duplicates(["match_id", "market", "outcome"], keep="last")
    if len(g) < once:
        print(f"UYARI: {once - len(g)} yinelenen gerceklesen-fiyat anahtari "
              "SON kayitla tekillesti")
    return g.rename(columns={"price": "price_gerceklesen"})


def senaryo_gorunumu(df: pd.DataFrame, fiyatlar: pd.Series,
                     slip_maskesi=None) -> pd.DataFrame:
    """Uretim GORUNUMU (mac basina tek secim) — SENARYO FIYATIYLA kurulur.

    "Uretim esdegeri" DENMEZ (M2, 2026-08-15): fiyat evreni senaryonun
    kendisidir, canli tarama degil — roi.py'deki ayni etiket duzeltmesi.

    roi.apply_gates (yapisal kapilar) + roi.scenario_frame (EV penceresi,
    MIN_PROB ve Kelly payi senaryo fiyatindan — negatif/eksik EV'li satir
    DUSER) + ev_eff'e gore mac basina tek secim. slip_maskesi: True olan
    satirlara %1 slip uygulanir (gerceklesen fiyatlar slipsiz)."""
    g = roi.apply_gates(df)
    g = g[g["league"].isin(ACTIVE_LEAGUES)]
    fiyat = fiyatlar.reindex(g.index)
    g = g[fiyat.notna()]
    fiyat = fiyat[fiyat.notna()]
    f = roi.scenario_frame(g, fiyat)
    if f.empty:
        return f.assign(pnl_slip=pd.Series(dtype=float))
    tek = f.sort_values("ev_eff", ascending=False).drop_duplicates("match_id")
    eff = tek["price_eff"].astype(float)
    if slip_maskesi is None:
        slipli = (eff * (1 - SLIP_RATE)).clip(lower=1.01)
    else:
        maske = slip_maskesi.reindex(tek.index).fillna(True)
        slipli = eff.where(~maske, (eff * (1 - SLIP_RATE)).clip(lower=1.01))
    pnl = np.where(tek["won"], slipli - 1.0, -1.0)
    return tek.assign(pnl_slip=pnl)


def kelly_roi(t: pd.DataFrame) -> float:
    if t.empty:
        return 0.0
    s = t["stake_eff"].sum()
    return float((t["stake_eff"] * t["pnl_slip"]).sum() / s) if s > 0 else 0.0


def roi_fark_orneklemleri(a, h, rng, n: int | None = None) -> list:
    n = BOOT_N if n is None else n  # cagri aninda cozulur (test/kilit ayrimi)
    gunler = sorted(set(a["date"]) | set(h["date"]))
    if not gunler:
        return [0.0]
    a_gun = {g: t for g, t in a.groupby("date")}
    h_gun = {g: t for g, t in h.groupby("date")}
    farklar = []
    for _ in range(n):
        sec = rng.choice(gunler, size=len(gunler), replace=True)
        aa = [a_gun[g] for g in sec if g in a_gun]
        hh = [h_gun[g] for g in sec if g in h_gun]
        aa = pd.concat(aa, ignore_index=True) if aa else a.iloc[:0]
        hh = pd.concat(hh, ignore_index=True) if hh else h.iloc[:0]
        farklar.append(kelly_roi(hh) - kelly_roi(aa))
    return farklar


def blend_ll(g: pd.DataFrame, market: str) -> float:
    eps = 1e-12
    p = np.clip(0.5 * g["p_model"] + 0.5 * g["p_market"], eps, 1 - eps)
    if market == "1x2":
        return float(-np.log(p[g["won"].astype(bool)]).mean())
    y = g["won"].astype(float)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def ll_fark_orneklemleri(a, h, market, rng, n: int | None = None) -> list:
    n = BOOT_N if n is None else n
    ga, gh = a[a["market"] == market], h[h["market"] == market]
    gunler = sorted(set(ga["date"]) & set(gh["date"]))
    if not gunler:
        return [0.0]
    a_gun = {g: t for g, t in ga.groupby("date")}
    h_gun = {g: t for g, t in gh.groupby("date")}
    farklar = []
    for _ in range(n):
        sec = rng.choice(gunler, size=len(gunler), replace=True)
        aa = pd.concat([a_gun[g] for g in sec], ignore_index=True)
        hh = pd.concat([h_gun[g] for g in sec], ignore_index=True)
        farklar.append(blend_ll(hh, market) - blend_ll(aa, market))
    return farklar


def senaryolari_kur(kayit: pd.DataFrame, gerceklesen: pd.DataFrame | None):
    """(ad, fiyat_serisi, slip_maskesi, karar_senaryosu_mu) listesi.

    eniyi/b365 TAM kumede kosar (gerceklesen eksikligi orneklemi KIRPMAZ).
    Gerceklesen varsa: 'ger_haric' yalniz kayitli ayaklar (slipsiz),
    'ger_dahil' tam kume (eksikler B365+slip vekili). Kapsam, gated akis
    uzerinden main'de ayrica olculur.

    >>> ADLANDIRMA SERHI (2026-08-18 provenans olcumu; PROTOKOL DONMUSTUR,
    HICBIR ESIK/FORMUL DEGISMEDI — yalniz okuma serhi): "b365" senaryosunun
    fiyati defterin price_b365 kolonudur ve o kolon GERCEK Bet365 DEGIL,
    ~17 buronun ORTALAMASIDIR (FD Avg*; olcum ext_odds.py docstring'inde).
    Dolayisiyla bu senaryo "TEK BUROYA dustugumuzde de gecti" diye
    OKUNAMAZ — gercek tek-buro fiyati defterde YOKTUR. Sinav bir
    NON-INFERIORITY karsilastirmasidir (aday vs A) ve fiyat serisi IKI KOLA
    DA ayni uygulanir, yani yanlis adlandirma kararin KENDISINI degil
    ETIKETINI etkiler; ayni sey 'ger_dahil' doldurucusu icin de gecerlidir
    (olculdu: Avg, gercek B365'ten ortalama yalnizca %+0,23 yuksek)."""
    senaryolar = [("eniyi", kayit["price"], None, True),
                  ("b365", kayit["price_b365"], None, True)]
    if gerceklesen is not None:
        k = kayit.merge(gerceklesen, on=["match_id", "market", "outcome"],
                        how="left")
        ger = pd.Series(k["price_gerceklesen"].to_numpy(), index=kayit.index)
        var = ger.notna()
        senaryolar.append(("ger_haric", ger.where(var), pd.Series(False, index=kayit.index), True))
        dahil = ger.fillna(kayit["price_b365"])
        senaryolar.append(("ger_dahil", dahil, ~var, True))
    return senaryolar


def aday_sinavi(kayit, calib, aday: str, senaryolar) -> dict:
    rng = np.random.default_rng(TOHUM)
    sonuc = {"aday": aday, "kriterler": {}}

    h_cal = calib[calib["variant"] == aday]
    aktif = set(h_cal[h_cal["w"] > 0]["match_id"])
    a_cal = calib[(calib["variant"] == "A") & calib["match_id"].isin(aktif)]
    h_cal = h_cal[h_cal["match_id"].isin(aktif)]
    cal_ok = True
    for market in ("1x2", "totals"):
        ust = tek_yonlu_ust_sinir(ll_fark_orneklemleri(a_cal, h_cal, market, rng))
        gecer = ust < DELTA_CAL
        sonuc["kriterler"][f"cal_{market}"] = {"ust_sinir": ust, "gecti": gecer}
        cal_ok &= gecer

    roi_ok = True
    a_kayit = kayit[kayit["variant"] == "A"]
    h_kayit = kayit[kayit["variant"] == aday]
    for ad, fiyat, slip_m, karar_mi in senaryolar:
        a_t = senaryo_gorunumu(a_kayit, fiyat.reindex(a_kayit.index),
                               None if slip_m is None else slip_m.reindex(a_kayit.index))
        h_t = senaryo_gorunumu(h_kayit, fiyat.reindex(h_kayit.index),
                               None if slip_m is None else slip_m.reindex(h_kayit.index))
        alt = tek_yonlu_alt_sinir(roi_fark_orneklemleri(a_t, h_t, rng))
        n_oran = len(h_t) / max(1, len(a_t))
        gecer = (alt > -DELTA_ROI) and (n_oran >= N_ORAN_TABANI)
        sonuc["kriterler"][f"roi_{ad}"] = {
            "alt_sinir": alt, "n_oran": n_oran, "gecti": gecer,
            "karar_senaryosu": karar_mi,
            "kelly_a": kelly_roi(a_t), "kelly_h": kelly_roi(h_t),
            "n_a": len(a_t), "n_h": len(h_t)}
        if karar_mi:
            roi_ok &= gecer

    sonuc["durum"] = "gecti" if (cal_ok and roi_ok) else "kaldi"
    return sonuc


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kayit", default="data/roi_results_sinav.csv")
    ap.add_argument("--calib", default="data/roi_calib_sinav.csv")
    ap.add_argument("--gerceklesen", default=None,
                    help="match_id,market,outcome,price kolonlu gerceklesen "
                         "fiyat CSV'si (kagit donemi makas defterinden). "
                         "ZORUNLU karar bacagi: yoksa sonuc 'incomplete'")
    args = ap.parse_args()

    konfig = konfig_ozeti()
    print("KONFIG:", json.dumps(konfig["ayarlar"], sort_keys=True))
    print("KONFIG SHA-256:", konfig["sha256"])

    try:
        kayit = pd.read_csv(args.kayit)
        calib = pd.read_csv(args.calib)
    except FileNotFoundError as e:
        print(f"SONUC: incomplete — sinav kanit dosyasi yok ({e.filename})")
        return
    kayit = kayit[kayit["date"] >= HOLDOUT_BASLANGIC].reset_index(drop=True)
    calib = calib[calib["date"] >= HOLDOUT_BASLANGIC]
    if kayit.empty or calib.empty:
        print(f"SONUC: incomplete — holdout verisi yok (>= {HOLDOUT_BASLANGIC})")
        return

    gerceklesen = None
    eksik_gerekce = None
    if args.gerceklesen:
        try:
            gerceklesen = gerceklesen_yukle(args.gerceklesen)
        except FileNotFoundError:
            eksik_gerekce = f"gerceklesen fiyat dosyasi yok: {args.gerceklesen}"
    else:
        eksik_gerekce = "gerceklesen fiyat dosyasi verilmedi (--gerceklesen)"

    kapsam = None
    if gerceklesen is not None:
        gated = roi.apply_gates(kayit)
        gated = gated[gated["league"].isin(ACTIVE_LEAGUES)]
        m = gated.merge(gerceklesen, on=["match_id", "market", "outcome"],
                        how="left")
        kapsam = float(m["price_gerceklesen"].notna().mean()) if len(m) else 0.0
        print(f"gerceklesen fiyat kapsami (gated akis): %{100 * kapsam:.0f}")
        if kapsam < GERCEKLESEN_MIN_KAPSAM:
            eksik_gerekce = (f"gerceklesen kapsam %{100 * kapsam:.0f} < "
                             f"%{100 * GERCEKLESEN_MIN_KAPSAM:.0f} esigi")
            gerceklesen = None

    if eksik_gerekce is not None:
        # KARAR YOK ve uretilmez: gerceklesen bacagi protokolde zorunlu.
        # (Bilgi tablolari istenirse betik --gerceklesen'le tam kosulur.)
        print(f"SONUC: incomplete — {eksik_gerekce}. Gercek para karari "
              "uretilemez; eniyi/b365 tablolari ancak tam kosumda BILGI "
              "olarak raporlanir.")
        return

    senaryolar = senaryolari_kur(kayit, gerceklesen)
    birincil = aday_sinavi(kayit, calib, BIRINCIL, senaryolar)
    print(json.dumps(birincil, indent=1, default=float))
    print(f"SONUC ({BIRINCIL}): {birincil['durum']}")
    if birincil["durum"] == "gecti":
        golge = aday_sinavi(kayit, calib, GOLGE, senaryolar)
        print(json.dumps(golge, indent=1, default=float))
        print(f"SONUC ({GOLGE}): {golge['durum']}")
    else:
        print(f"{GOLGE}: birincil kalmadan degerlendirilmez (hiyerarsik kural)")


if __name__ == "__main__":
    main()
