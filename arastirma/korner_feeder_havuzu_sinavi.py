"""Korner modeli FEEDER HAVUZU sinavi — ON-KAYITLI, VERI GORULMEDEN yazildi.

Protokol: raporlar/korner_feeder_havuzu_onkayit_2026-09-06.md (bu betikle
AYNI commit'te; cipa = o commit). Soru: korner modelinin egitim cercevesine
feeder ligin kornerli maclari katilirsa (gol modelinin backtest.load_league
havuzuyla AYNI mekanik) uste yeni cikan takimlarin korner tahmini iyilesir
mi, yerlesik takimlarinki bozulmaz mi?

GIRDI: data/ikinci_lig.db — 2026-09-05'te uretim ingest yoluyla kurulmus
IZOLE olcum defteri (bes ust lig + feeder'lari, 2122-2526, FD adlariyla).
Uretim DB'ye ve kanonik deftere SIFIR dokunus; 0 kredi; ag yok.

KOLLAR (her lig icin AYNI test maclari, AYNI egitim kesimleri):
  A  yalniz ust lig                      (uretim davranisi: load_corner_data)
  B  ust lig + KENDI feeder'i            (backtest.FEEDER_LEAGUE)
  P  ust lig + YABANCI feeder (plasebo)  (PLASEBO rotasyonu; ortak takim yok)

IKI MOD:
  --evren-kontrol  YALNIZ orneklem sayaclarini basar (sezon, mac, ortak
                   kimlik, yeni-takim maci). Fit YOK, metrik YOK.
  (varsayilan)     TAM SINAV: kollari kosar, karar tablosunu basar, mac
                   bazli kanit CSV'sini yazar. Tek bakis: esikler bu
                   dosyada ve protokolde kilitlidir; taban dolmazsa
                   "SONUC: incomplete" — karar DEGILDIR.

KAPI SABITLERINE DOKUNMAZ, DB'YE YAZMAZ (yalniz kanit CSV'si). Kosum:
    PYTHONIOENCODING=utf-8 python arastirma/korner_feeder_havuzu_sinavi.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

from arastirma import ileri_donem_sinavi as ileri  # noqa: E402
from odds_sim import corners  # noqa: E402
from odds_sim.backtest import FEEDER_LEAGUE  # noqa: E402
from odds_sim.model import get_xi  # noqa: E402

PROTOKOL = "raporlar/korner_feeder_havuzu_onkayit_2026-09-06.md"
VARSAYILAN_DB = "data/ikinci_lig.db"
VARSAYILAN_KANIT = "data/korner_feeder_havuzu_2026-09-06.csv"

LIGLER = ("E0", "D1", "SP1", "I1", "F1")
# Plasebo: YABANCI feeder — ortak takim yok, yalniz mu/ev avantaji/k
# kirlenmesini olcer. Rotasyon on-kayitta sabit.
PLASEBO = {"E0": "SP1B", "D1": "I1B", "SP1": "E0B", "I1": "F1B", "F1": "D1B"}

# --- ON-KAYITLI SABITLER (protokol par.3-4) — delta DONMUS emsalden okunur --
DELTA_CAL = ileri.DELTA_CAL      # 0.0005, ileri donem protokolu 2026-07-25
GUVEN = ileri.GUVEN              # tek yonlu 0.95
BOOT_N = ileri.BOOT_N            # 10_000
TOHUM = 20260906                 # cipa tarihi; kosumdan ONCE sabit
RETRAIN_DAYS = 28                # corners.run_backtest sozlesmesi
YENI_TAKIM_ESIK = 10             # ust-lig kornerli mac < 10 -> yeni takim
MIN_YENI_MAC_LIG = 30            # altinda lig satiri 'veri-yetersiz'
MIN_YENI_MAC_HAVUZ = 150         # altinda SONUC: incomplete
LINES = corners.LINES
KOLLAR = ("A", "B", "P")


def konfig_ozeti() -> dict:
    ayarlar = {"delta_cal": DELTA_CAL, "guven": GUVEN, "boot_n": BOOT_N,
               "tohum": TOHUM, "retrain_days": RETRAIN_DAYS,
               "yeni_takim_esik": YENI_TAKIM_ESIK,
               "min_yeni_mac_lig": MIN_YENI_MAC_LIG,
               "min_yeni_mac_havuz": MIN_YENI_MAC_HAVUZ,
               "ligler": list(LIGLER), "plasebo": PLASEBO,
               "lines": list(LINES)}
    h = hashlib.sha256(json.dumps(ayarlar, sort_keys=True).encode())
    for yol in (KOK / PROTOKOL, Path(__file__)):
        try:
            h.update(yol.read_bytes())
        except OSError:
            h.update(b"?")
    return {"ayarlar": ayarlar, "sha256": h.hexdigest()}


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


def yukle(con: sqlite3.Connection, lig: str) -> pd.DataFrame:
    df = pd.read_sql_query(
        """SELECT season, match_date, home_team, away_team, hc, ac
           FROM matches
           WHERE league = ? AND hc IS NOT NULL AND ac IS NOT NULL
                 AND status = 'finished'
           ORDER BY match_date""", con, params=(lig,))
    if df.empty:
        return df
    df["match_date"] = pd.to_datetime(df["match_date"].str[:10])
    return df


def test_kesiti(top: pd.DataFrame) -> pd.DataFrame | None:
    """corners.run_backtest sozlesmesi: ilk iki sezon yalniz egitim."""
    if top.empty:
        return None
    sezonlar = sorted(top["season"].dropna().unique())
    if len(sezonlar) < 3:
        return None
    return top[top["season"].isin(sezonlar[2:])]


def parcalar(test: pd.DataFrame):
    bas = test["match_date"].min()
    son = test["match_date"].max()
    while bas <= son:
        bit = bas + timedelta(days=RETRAIN_DAYS)
        parca = test[(test["match_date"] >= bas) & (test["match_date"] < bit)]
        if len(parca):
            yield bas, parca
        bas = bit


def etiketle(top: pd.DataFrame, test: pd.DataFrame, lig: str) -> pd.DataFrame:
    """Her test maci icin taraflarin egitim kesimindeki UST-LIG mac sayisi.
    Kollardan bagimsizdir (feeder maci sayilmaz) ve fit istemez."""
    kayit = []
    for bas, parca in parcalar(test):
        egitim = top[top["match_date"] < bas]
        sayim = pd.concat([egitim["home_team"], egitim["away_team"]]).value_counts()
        for r in parca.itertuples():
            kayit.append({"lig": lig, "match_date": r.match_date,
                          "ev": r.home_team, "dep": r.away_team,
                          "total": float(r.hc + r.ac),
                          "n_ev": int(sayim.get(r.home_team, 0)),
                          "n_dep": int(sayim.get(r.away_team, 0))})
    d = pd.DataFrame(kayit)
    d["yeni"] = (d["n_ev"] < YENI_TAKIM_ESIK) | (d["n_dep"] < YENI_TAKIM_ESIK)
    return d


def kol_kos(top: pd.DataFrame, test: pd.DataFrame, ekstra: pd.DataFrame | None,
            xi: float, kol: str) -> tuple[pd.DataFrame, int]:
    """Bir kolun mac bazli log-loss kayitlari (etiketle ile AYNI sirada).
    Fit hatasi olan parca bos (NaN) kalir; hata sayisi doner."""
    kayit = []
    hata = 0
    for bas, parca in parcalar(test):
        egitim = top[top["match_date"] < bas]
        if ekstra is not None:
            egitim = pd.concat([egitim, ekstra[ekstra["match_date"] < bas]],
                               ignore_index=True)
        try:
            m = corners.CornerModel(xi=xi).fit(egitim, as_of=bas)
        except Exception as e:  # noqa: BLE001 — hata SAYILIR, sinav durmaz
            hata += 1
            print(f"  [{kol}] fit hatasi {bas.date()}: {type(e).__name__}: {e}")
            for r in parca.itertuples():
                kayit.append({f"ll_{kol}": np.nan, f"unknown_{kol}": np.nan,
                              **{f"ll{line}_{kol}": np.nan for line in LINES}})
            continue
        for r in parca.itertuples():
            p = m.predict_total(r.home_team, r.away_team)
            total = float(r.hc + r.ac)
            rec: dict = {f"unknown_{kol}": len(p["unknown"])}
            ll_list = []
            for line in LINES:
                y = 1.0 if total > line else 0.0
                pv = min(max(float(p[f"over{line}"]), 1e-12), 1 - 1e-12)
                ll = -(y * np.log(pv) + (1 - y) * np.log(1 - pv))
                rec[f"ll{line}_{kol}"] = float(ll)
                ll_list.append(ll)
            rec[f"ll_{kol}"] = float(np.mean(ll_list))
            kayit.append(rec)
    return pd.DataFrame(kayit), hata


def kume_bootstrap(d: pd.DataFrame, kol: str, rng: np.random.Generator) -> dict:
    """Delta = ll_kol - ll_A; kume = lig + mac gunu. Tek yonlu ust sinir ve
    iki yonlu %90 aralik. BOOT_N orneklem, parti parti (bellek)."""
    fark = (d[f"ll_{kol}"] - d["ll_A"]).to_numpy(dtype=float)
    kume = (d["lig"].astype(str) + "|" + d["match_date"].astype(str)).to_numpy()
    kodlar, idx = np.unique(kume, return_inverse=True)
    top = np.bincount(idx, weights=fark, minlength=len(kodlar))
    say = np.bincount(idx, minlength=len(kodlar)).astype(float)
    K = len(kodlar)
    orn = np.empty(BOOT_N)
    parti = 1000
    for i in range(0, BOOT_N, parti):
        w = rng.multinomial(K, np.full(K, 1.0 / K), size=min(parti, BOOT_N - i))
        orn[i:i + len(w)] = (w @ top) / (w @ say)
    return {"n": int(len(fark)), "kume": int(K), "ort": float(fark.mean()),
            "ust95": ileri.tek_yonlu_ust_sinir(orn, GUVEN),
            "aralik90": (float(np.percentile(orn, 5)),
                         float(np.percentile(orn, 95)))}


def _k1(b: dict) -> bool:
    return b["ust95"] < 0 and b["ort"] <= -DELTA_CAL


def _satir(ad: str, b: dict) -> str:
    a0, a1 = b["aralik90"]
    return (f"    {ad:<26} n={b['n']:5d} kume={b['kume']:4d}  "
            f"ort {b['ort']:+.5f}  ust95 {b['ust95']:+.5f}  "
            f"%90 [{a0:+.5f}, {a1:+.5f}]")


def evren_kontrol(con: sqlite3.Connection) -> None:
    print("EVREN KONTROLU - yalniz sayaclar (fit yok, sonuc buyuklugu yok)")
    havuz_yeni = 0
    for lig in LIGLER:
        top = yukle(con, lig)
        feeder = FEEDER_LEAGUE.get(lig)
        fed = yukle(con, feeder) if feeder else pd.DataFrame()
        pla = yukle(con, PLASEBO[lig])
        test = test_kesiti(top)
        if test is None:
            print(f"  {lig}: veri yok ya da < 3 sezon - atlandi")
            continue
        et = etiketle(top, test, lig)
        ortak = len(set(top["home_team"]) & set(fed["home_team"])) if len(fed) else 0
        n_yeni = int(et["yeni"].sum())
        havuz_yeni += n_yeni
        print(f"  {lig}: sezon {sorted(top['season'].unique())} | ust mac {len(top)} "
              f"(test {len(test)}) | feeder {feeder} {len(fed)} mac | "
              f"plasebo {PLASEBO[lig]} {len(pla)} mac | ortak kimlik {ortak} | "
              f"yeni-takim maci {n_yeni} | yerlesik {len(et) - n_yeni}"
              f"{'' if n_yeni >= MIN_YENI_MAC_LIG else '  (veri-yetersiz etiketi)'}")
    durum = "DOLU" if havuz_yeni >= MIN_YENI_MAC_HAVUZ else "DEGIL"
    print(f"  Orneklem esikleri: yeni-takim maci lig >= {MIN_YENI_MAC_LIG}, "
          f"havuz >= {MIN_YENI_MAC_HAVUZ}; havuz toplam {havuz_yeni} -> {durum}")


def tam_sinav(con: sqlite3.Connection, kanit: Path) -> int:
    konfig = konfig_ozeti()
    print("KONFIG SHA-256:", konfig["sha256"])
    print("Sabitler:", json.dumps(konfig["ayarlar"], ensure_ascii=True))
    rng = np.random.default_rng(TOHUM)
    parcalar_lig: list[pd.DataFrame] = []
    for lig in LIGLER:
        top = yukle(con, lig)
        feeder = FEEDER_LEAGUE.get(lig)
        fed = yukle(con, feeder) if feeder else pd.DataFrame()
        pla = yukle(con, PLASEBO[lig])
        test = test_kesiti(top)
        if test is None or fed.empty or pla.empty:
            print(f"  {lig}: veri eksik (ust/feeder/plasebo) - atlandi")
            continue
        xi = get_xi(lig)
        et = etiketle(top, test, lig)
        ortak = len(set(top["home_team"]) & set(fed["home_team"]))
        print(f"  {lig}: xi={xi} | test {len(test)} mac | feeder {feeder} "
              f"{len(fed)} | plasebo {PLASEBO[lig]} {len(pla)} | ortak kimlik {ortak}")
        cerceve = et
        hatalar = {}
        for kol, ekstra in (("A", None), ("B", fed), ("P", pla)):
            k, hata = kol_kos(top, test, ekstra, xi, kol)
            hatalar[kol] = hata
            if len(k) != len(et):
                raise SystemExit(f"{lig}/{kol}: kayit sayisi uyusmuyor "
                                 f"({len(k)} vs {len(et)})")
            cerceve = pd.concat([cerceve.reset_index(drop=True),
                                 k.reset_index(drop=True)], axis=1)
        cerceve["ortak_kimlik"] = ortak
        cerceve["fit_hatasi"] = json.dumps(hatalar)
        parcalar_lig.append(cerceve)

    if not parcalar_lig:
        print("Metrik HESAPLANMADI: hicbir ligde evren kurulamadi.")
        print("SONUC: incomplete")
        return 0

    tum = pd.concat(parcalar_lig, ignore_index=True)
    tam = tum.dropna(subset=[f"ll_{k}" for k in KOLLAR])
    dusen = len(tum) - len(tam)
    kanit.parent.mkdir(parents=True, exist_ok=True)
    tum.to_csv(kanit, index=False)
    print(f"\nKanit CSV: {kanit} ({len(tum)} mac; uc kolda da dolu {len(tam)}, "
          f"fit hatasiyla dusen {dusen})")

    yeni = tam[tam["yeni"]]
    yer = tam[~tam["yeni"]]
    if len(yeni) < MIN_YENI_MAC_HAVUZ:
        print(f"Metrik HESAPLANMADI: havuz yeni-takim maci {len(yeni)} < "
              f"{MIN_YENI_MAC_HAVUZ}.")
        print("SONUC: incomplete")
        return 0

    print("\n=== LIG KIRILIMI (bilgi; karar havuzda) ===")
    for lig, g in tam.groupby("lig"):
        gy, gr = g[g["yeni"]], g[~g["yeni"]]
        etiket = "" if len(gy) >= MIN_YENI_MAC_LIG else "  (veri-yetersiz)"
        print(f"  {lig}: n={len(g)} yeni={len(gy)} yerlesik={len(gr)} | "
              f"unknown yeni A/B/P = {int((gy['unknown_A'] > 0).sum())}/"
              f"{int((gy['unknown_B'] > 0).sum())}/{int((gy['unknown_P'] > 0).sum())} | "
              f"ll_A yeni {gy['ll_A'].mean():.4f} yerlesik {gr['ll_A'].mean():.4f}{etiket}")
        if len(gy):
            print(_satir("B-A yeni", kume_bootstrap(gy, "B", rng)))
            print(_satir("P-A yeni", kume_bootstrap(gy, "P", rng)))
        if len(gr):
            print(_satir("B-A yerlesik", kume_bootstrap(gr, "B", rng)))
            print(_satir("P-A yerlesik", kume_bootstrap(gr, "P", rng)))

    print("\n=== HAVUZ (bes lig) ===")
    print(f"  n={len(tam)} yeni={len(yeni)} yerlesik={len(yer)} | unknown yeni "
          f"A/B/P = {int((yeni['unknown_A'] > 0).sum())}/"
          f"{int((yeni['unknown_B'] > 0).sum())}/{int((yeni['unknown_P'] > 0).sum())}")
    b_yeni = kume_bootstrap(yeni, "B", rng)
    b_yer = kume_bootstrap(yer, "B", rng)
    b_tum = kume_bootstrap(tam, "B", rng)
    p_yeni = kume_bootstrap(yeni, "P", rng)
    p_yer = kume_bootstrap(yer, "P", rng)
    for ad, b in (("B-A yeni (birincil)", b_yeni), ("B-A yerlesik", b_yer),
                  ("B-A tum", b_tum), ("P-A yeni (plasebo)", p_yeni),
                  ("P-A yerlesik (plasebo)", p_yer)):
        print(_satir(ad, b))
    print("  Cizgi kirilimi (havuz, yeni-takim; ort log-loss A -> B):")
    for line in LINES:
        print(f"    {line}: {yeni[f'll{line}_A'].mean():.4f} -> "
              f"{yeni[f'll{line}_B'].mean():.4f}")

    k1 = _k1(b_yeni)
    k2 = b_yer["ust95"] < DELTA_CAL
    k3_ihlal = _k1(p_yeni)
    print("\n=== KARAR KURALI (protokol par.4) ===")
    print(f"  K1 ustunluk (yeni: ust95 < 0 ve ort <= -{DELTA_CAL}): "
          f"{'SAGLANDI' if k1 else 'SAGLANMADI'}")
    print(f"  K2 zararsizlik (yerlesik: ust95 < +{DELTA_CAL}): "
          f"{'SAGLANDI' if k2 else 'SAGLANMADI'}")
    print(f"  K3 negatif kontrol (plasebo K1'i saglamamali): "
          f"{'IHLAL' if k3_ihlal else 'TEMIZ'}")
    if k3_ihlal:
        print("SONUC: incomplete (negatif kontrol bozuk - iyilesme feeder "
              "kimligine atfedilemez)")
    elif k1 and k2:
        print("SONUC: GECER - load_corner_data(include_feeder=True) icin ADAY; "
              "karar Hakan'in, uygulama on-sarti protokol par.6")
    else:
        print("SONUC: KALIR - model dokunulmaz; CLAUDE.md REDDEDILENLER'e yazilir")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=VARSAYILAN_DB)
    ap.add_argument("--kanit", default=VARSAYILAN_KANIT)
    ap.add_argument("--evren-kontrol", action="store_true")
    args = ap.parse_args()
    con = _conn(args.db)
    try:
        if args.evren_kontrol:
            evren_kontrol(con)
            return 0
        return tam_sinav(con, Path(args.kanit))
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
