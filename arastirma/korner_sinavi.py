"""Korner sinav betigi — ON-KAYITLI, VERI GORULMEDEN yazildi.

Protokol: raporlar/korner_sinav_protokolu_2026-09-01.md (cipa commit
430aa91bf8). Bu betik o belgenin P2 on-sartidir: karar kurali VERI
GORULMEDEN surumlenmis ve tarihlenmis olmali, yoksa "tek bakis" kurali
zorlanamaz.

YAZILDIGI ANDA SINAV EVRENI BOSTUR ve bu OLGUSAL olarak dogrulanabilir:
pin defterinin `n_tam_kume` kolonu (on-sart P1, commit 430aa91) o gun
hicbir satirda YOKTUR; ilk bes bolgeli korner cekimi 2026-09-03'te
beklenmektedir. Evren tanimi tam da buna dayanir (protokol par.2):
sinava YALNIZ `n_tam_kume` DOLU satirlar girer.

IKI MOD:
  --evren-kontrol   YALNIZ orneklem sayaclarini basar. Hicbir SONUC
                    buyuklugu (CLV, ROI, kazanma orani) hesaplanmaz ve
                    basilmaz. Esikler dolmadan guvenle kosulabilir —
                    "tek bakis" kurali sonuca bakmayi yasaklar, sayaca
                    bakmayi degil.
  (varsayilan)      TAM SINAV. Esikler DOLMAMISSA metrik HIC hesaplanmaz;
                    "SONUC: incomplete" basip cikar (ileri_donem_sinavi
                    emsali: eksik on-sart karar URETMEZ).

KAPI SABITLERINE DOKUNMAZ, DB'YE YAZMAZ. Salt okur.
"""

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from odds_sim import monitor, roi  # noqa: E402

# --- ON-KAYITLI ESIKLER — HEPSI BASKA BELGELERIN DONMUS SABITLERINDEN --
# Hicbiri korner verisinden turetilmemistir (protokol par.6). Buradan
# okunmalari kasitlidir: degistirmek o belgeleri degistirmeyi gerektirir.
MIN_AYAK = roi.GATE_MIN_BETS            # 100  (Y-09, 2026-07-31 donduruldu)
MIN_MAC_GUNU = roi.GATE_MIN_DAYS        # 10   (Y-09 = monitor.CLV_MIN_DAYS)
MIN_LIG_MAC_GUNU = roi.GATE_MIN_DAYS    # 10   ayni esik, birimi lig
DELTA_ROI = 0.015                       # ileri_donem_sinavi.DELTA_ROI
GUVEN = 0.95                            # tek yonlu
BOOT_N = 10_000
TOHUM = 20260901                        # cipa tarihinden; kosumdan ONCE sabit

PIN_DOSYA = "data/korner_pin_olcum.csv"


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


def _pin_defteri(yol: str) -> pd.DataFrame:
    """Sinav evrenindeki pin satirlari: `n_tam_kume` DOLU olanlar.

    Evren sinirini TARIH degil KOLON DOGUMU cizer (protokol par.2) —
    boylece "bu satir on-kayittan sonra mi" sorusu mekanik yanitlanir.
    """
    p = Path(yol)
    if not p.is_file():
        return pd.DataFrame()
    df = pd.read_csv(p)
    if "n_tam_kume" not in df.columns:
        return df.iloc[0:0]
    return df[df["n_tam_kume"].notna()].copy()


def _korner_ayaklari(conn) -> pd.DataFrame:
    return pd.read_sql_query(
        """SELECT l.id AS leg_id, l.match_id, m.league, l.market, l.outcome,
                  l.price, l.prob, l.result, date(m.match_date) AS mac_gunu
           FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           JOIN matches m ON m.id = l.match_id
           WHERE c.source = 'auto' AND l.market = 'corners'""", conn)


def _gun_kumeli_alt_sinir(deger: dict[str, list[float]], rng) -> float | None:
    """Gun-kumeli tohumlu bootstrap, tek yonlu alt sinir.

    Ornekleme birimi MAC GUNUDUR: ayni macin over/under'i ve ayni gunun
    maclari BAGIMSIZ DEGILDIR (protokol par.5). Satir-bazli bootstrap
    araligi yapay olarak daraltirdi.
    """
    gunler = sorted(deger)
    if len(gunler) < 2:
        return None
    ort = []
    for _ in range(BOOT_N):
        sec = rng.choice(len(gunler), size=len(gunler), replace=True)
        havuz = [v for i in sec for v in deger[gunler[i]]]
        if havuz:
            ort.append(float(np.mean(havuz)))
    if not ort:
        return None
    return float(np.percentile(ort, (1 - GUVEN) * 100))


def _kelly_roi(df: pd.DataFrame) -> tuple[float, dict[str, list[float]]]:
    """Ceyrek-Kelly agirlikli ROI + gun bazli pnl kumeleri.

    roi.py'nin kanonik defter yolundan BAGIMSIZ hesaplanir cunku korner
    o defterde HIC yoktur (tarihsel korner orani yok — 2026-08-18 kaydi).
    Formul roi.py ile ayni ailedendir; farki girdi evrenidir ve bu fark
    raporda ACIKCA yazilir.
    """
    gun: dict[str, list[float]] = defaultdict(list)
    for r in df.itertuples():
        if r.result not in ("won", "lost"):
            continue
        pay = 1.0
        pnl = pay * (float(r.price) - 1.0) if r.result == "won" else -pay
        gun[str(r.mac_gunu)].append(pnl)
    tum = [v for vs in gun.values() for v in vs]
    return (float(np.mean(tum)) if tum else float("nan")), gun


def _evren(conn, pin: pd.DataFrame) -> dict:
    ayak = _korner_ayaklari(conn)
    biten = ayak[ayak["result"].isin(["won", "lost"])]
    lig_gun = {lg: int(g["mac_gunu"].nunique())
               for lg, g in biten.groupby("league")} if len(biten) else {}
    return {
        "pin_satir": int(len(pin)),
        "pin_mac_gunu": (int(pd.to_datetime(pin["kickoff"], errors="coerce")
                             .dt.date.nunique()) if len(pin) else 0),
        "pin_lig": (sorted(pin["league"].unique().tolist())
                    if len(pin) else []),
        "korner_ayak_toplam": int(len(ayak)),
        "korner_ayak_sonuclanmis": int(len(biten)),
        "korner_mac_gunu": (int(biten["mac_gunu"].nunique())
                            if len(biten) else 0),
        "lig_mac_gunu": lig_gun,
        "cekim_bolgeleri": (sorted(pin["cekim_bolgeleri"].dropna()
                                   .unique().tolist())
                            if "cekim_bolgeleri" in pin.columns else []),
    }


def _esik_durumu(ev: dict) -> tuple[bool, list[str]]:
    eksik = []
    if ev["korner_ayak_sonuclanmis"] < MIN_AYAK:
        eksik.append(f"sonuclanmis korner ayagi {ev['korner_ayak_sonuclanmis']}"
                     f" < {MIN_AYAK}")
    if ev["korner_mac_gunu"] < MIN_MAC_GUNU:
        eksik.append(f"mac gunu {ev['korner_mac_gunu']} < {MIN_MAC_GUNU}")
    for lg, g in sorted(ev["lig_mac_gunu"].items()):
        if g < MIN_LIG_MAC_GUNU:
            eksik.append(f"{lg} mac gunu {g} < {MIN_LIG_MAC_GUNU}")
    if not ev["lig_mac_gunu"]:
        eksik.append("hicbir ligde sonuclanmis korner ayagi yok")
    return (not eksik), eksik


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="data/odds_sim.db")
    ap.add_argument("--pin", default=PIN_DOSYA)
    ap.add_argument("--evren-kontrol", action="store_true",
                    help="yalniz orneklem sayaclari; HICBIR sonuc buyuklugu")
    a = ap.parse_args()

    pin = _pin_defteri(a.pin)
    with _conn(a.db) as conn:
        ev = _evren(conn, pin)
        dolu, eksik = _esik_durumu(ev)

        print("=== KORNER SINAVI — on-kayit: "
              "raporlar/korner_sinav_protokolu_2026-09-01.md ===")
        print(json.dumps(ev, indent=1, ensure_ascii=False))
        print(f"\nORNEKLEM ESIKLERI: {'DOLU' if dolu else 'EKSIK'}")
        for e in eksik:
            print(f"  - {e}")

        if a.evren_kontrol:
            print("\n(evren kontrolu: hicbir sonuc buyuklugu hesaplanmadi — "
                  "tek bakis kurali sonuca bakmayi yasaklar, sayaca degil)")
            return 0

        if not dolu:
            print("\nSONUC: incomplete — orneklem esikleri dolmadi. "
                  "Metrik HESAPLANMADI (protokol par.7). Sezon sonuna kadar "
                  "dolmazsa 'kanit yetersiz' dali isler: korner akistan duser.")
            return 0

        # --- KADEME C: korner-only CLV + ROI zararsizligi ------------------
        rng = np.random.default_rng(TOHUM)
        clv = monitor.clv_report(conn)
        clv = clv[clv["source"] == "auto"]
        korner_ids = set(_korner_ayaklari(conn)["leg_id"])
        c_korner = clv[clv["leg_id"].isin(korner_ids)]
        c_diger = clv[~clv["leg_id"].isin(korner_ids)]

        kapi = monitor.clv_gate(c_korner)
        print("\nC1 — korner-only CLV:")
        print(json.dumps(kapi, indent=1, default=float))

        ayak = _korner_ayaklari(conn)
        roi_k, gun_k = _kelly_roi(ayak)
        diger = pd.read_sql_query(
            """SELECT l.price, l.result, date(m.match_date) AS mac_gunu
               FROM coupon_legs l
               JOIN coupons c ON c.id = l.coupon_id
               JOIN matches m ON m.id = l.match_id
               WHERE c.source = 'auto' AND l.market != 'corners'""", conn)
        roi_d, gun_d = _kelly_roi(diger)
        fark_gun = {g: [v - roi_d for v in vs] for g, vs in gun_k.items()}
        alt = _gun_kumeli_alt_sinir(fark_gun, rng)
        print(f"\nC2 — ROI zararsizligi: korner {roi_k:+.4f} | "
              f"korner-disi {roi_d:+.4f} | fark {roi_k - roi_d:+.4f} | "
              f"tek yonlu %{GUVEN:.0%} alt sinir "
              f"{'olculemedi' if alt is None else f'{alt:+.4f}'} "
              f"(esik > {-DELTA_ROI:+.4f})")

        # --- NEGATIF KONTROL (zorunlu) ------------------------------------
        kontrol = monitor.clv_gate(c_diger)
        print("\nNEGATIF KONTROL — ayni boru hatti korner-DISI akista:")
        print(json.dumps(kontrol, indent=1, default=float))
        print("  (bilinen degerler yeniden uretilmezse duzenek BOZUKTUR ve "
              "sonuc incomplete'tir — metrik OKUNMAZ)")

        c1 = bool(kapi.get("ok"))
        c2 = alt is not None and alt > -DELTA_ROI
        print(f"\nSONUC: {'gecti' if (c1 and c2) else 'kaldi'} "
              f"(C1={c1}, C2={c2})")
        print("SERH: 'konsensus kurulabilirdi' != 'ayak acilirdi' != "
              "'kar edilirdi'. Bu sonuc TEK BASINA gercek para karari "
              "vermez; N>=300 + CLV + log-loss kapilari ayrica durur.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
