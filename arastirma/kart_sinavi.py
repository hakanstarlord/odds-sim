"""Kart sinav betigi — ON-KAYITLI, VERI GORULMEDEN yazildi (2026-09-06).

Protokol: raporlar/kart_sinav_protokolu_2026-09-06.md (korner protokolunun
ikizi; bu betik onun P2 on-sartidir ve arastirma/korner_sinavi.py'nin
market-parametreli kardesidir). YAZILDIGI ANDA SINAV EVRENI BOSTUR:
odds tablosunda kart marketi 0 satir, kart kuponu 0, kart pin defteri YOK
(defter bu commit'le dogar; evren `n_tam_kume` DOLU satirlardir).

IKI MOD:
  --evren-kontrol   YALNIZ orneklem sayaclarini basar; HICBIR sonuc
                    buyuklugu (CLV, ROI, kazanma orani) hesaplanmaz.
  (varsayilan)      TAM SINAV. Esikler DOLMAMISSA metrik HIC hesaplanmaz;
                    "SONUC: incomplete" basip cikar.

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
MIN_AYAK = roi.GATE_MIN_BETS            # 100  (Y-09, 2026-07-31 donduruldu)
MIN_MAC_GUNU = roi.GATE_MIN_DAYS        # 10   (Y-09 = monitor.CLV_MIN_DAYS)
MIN_LIG_MAC_GUNU = roi.GATE_MIN_DAYS    # 10   ayni esik, birimi lig
DELTA_ROI = 0.015                       # ileri_donem_sinavi.DELTA_ROI
GUVEN = 0.95                            # tek yonlu
BOOT_N = 10_000
TOHUM = 20260906                        # cipa tarihinden; kosumdan ONCE sabit
MARKET = "cards"
PIN_DOSYA = "data/kart_pin_olcum.csv"
EV_BANTLARI = ((0.02, 0.05), (0.05, 0.10), (0.10, 9.99))  # protokol par.0-6


def _conn(db: str) -> sqlite3.Connection:
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    return c


def _pin_defteri(yol: str) -> pd.DataFrame:
    """Sinav evrenindeki pin satirlari: `n_tam_kume` DOLU olanlar."""
    p = Path(yol)
    if not p.is_file():
        return pd.DataFrame()
    df = pd.read_csv(p)
    if "n_tam_kume" not in df.columns:
        return df.iloc[0:0]
    return df[df["n_tam_kume"].notna()].copy()


def _kart_ayaklari(conn) -> pd.DataFrame:
    return pd.read_sql_query(
        """SELECT l.id AS leg_id, l.match_id, m.league, l.market, l.outcome,
                  l.price, l.prob, l.result, date(m.match_date) AS mac_gunu
           FROM coupon_legs l
           JOIN coupons c ON c.id = l.coupon_id
           JOIN matches m ON m.id = l.match_id
           WHERE c.source = 'auto' AND l.market = ?""", conn, params=(MARKET,))


def _gun_kumeli_alt_sinir(deger: dict[str, list[float]], rng) -> float | None:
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
    gun: dict[str, list[float]] = defaultdict(list)
    for r in df.itertuples():
        if r.result not in ("won", "lost"):
            continue
        pnl = (float(r.price) - 1.0) if r.result == "won" else -1.0
        gun[str(r.mac_gunu)].append(pnl)
    tum = [v for vs in gun.values() for v in vs]
    return (float(np.mean(tum)) if tum else float("nan")), gun


def _evren(conn, pin: pd.DataFrame) -> dict:
    ayak = _kart_ayaklari(conn)
    biten = ayak[ayak["result"].isin(["won", "lost"])]
    lig_gun = {lg: int(g["mac_gunu"].nunique())
               for lg, g in biten.groupby("league")} if len(biten) else {}
    return {
        "pin_satir": int(len(pin)),
        "pin_mac_gunu": (int(pd.to_datetime(pin["kickoff"], errors="coerce")
                             .dt.date.nunique()) if len(pin) else 0),
        "pin_lig": (sorted(pin["league"].unique().tolist()) if len(pin) else []),
        "kart_ayak_toplam": int(len(ayak)),
        "kart_ayak_sonuclanmis": int(len(biten)),
        "kart_mac_gunu": (int(biten["mac_gunu"].nunique()) if len(biten) else 0),
        "lig_mac_gunu": lig_gun,
        "cekim_bolgeleri": (sorted(pin["cekim_bolgeleri"].dropna().unique().tolist())
                            if "cekim_bolgeleri" in pin.columns else []),
    }


def _esik_durumu(ev: dict) -> tuple[bool, list[str]]:
    eksik = []
    if ev["kart_ayak_sonuclanmis"] < MIN_AYAK:
        eksik.append(f"sonuclanmis kart ayagi {ev['kart_ayak_sonuclanmis']} < {MIN_AYAK}")
    if ev["kart_mac_gunu"] < MIN_MAC_GUNU:
        eksik.append(f"mac gunu {ev['kart_mac_gunu']} < {MIN_MAC_GUNU}")
    for lg, g in sorted(ev["lig_mac_gunu"].items()):
        if g < MIN_LIG_MAC_GUNU:
            eksik.append(f"{lg} mac gunu {g} < {MIN_LIG_MAC_GUNU}")
    if not ev["lig_mac_gunu"]:
        eksik.append("hicbir ligde sonuclanmis kart ayagi yok")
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
        print("=== KART SINAVI — on-kayit: raporlar/kart_sinav_protokolu_2026-09-06.md ===")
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
                  "dolmazsa 'kanit yetersiz' dali isler: kart akistan duser.")
            return 0

        rng = np.random.default_rng(TOHUM)
        clv = monitor.clv_report(conn)
        clv = clv[clv["source"] == "auto"]
        ayak = _kart_ayaklari(conn)
        kart_ids = set(ayak["leg_id"])
        c_kart = clv[clv["leg_id"].isin(kart_ids)]
        c_diger = clv[~clv["leg_id"].isin(kart_ids)]
        kapi = monitor.clv_gate(c_kart)
        print("\nC1 — kart-only CLV:")
        print(json.dumps(kapi, indent=1, default=float))

        roi_k, gun_k = _kelly_roi(ayak)
        diger = pd.read_sql_query(
            """SELECT l.price, l.result, date(m.match_date) AS mac_gunu
               FROM coupon_legs l
               JOIN coupons c ON c.id = l.coupon_id
               JOIN matches m ON m.id = l.match_id
               WHERE c.source = 'auto' AND l.market != ?""", conn, params=(MARKET,))
        roi_d, gun_d = _kelly_roi(diger)
        fark_gun = {g: [v - roi_d for v in vs] for g, vs in gun_k.items()}
        alt = _gun_kumeli_alt_sinir(fark_gun, rng)
        print(f"\nC2 — ROI zararsizligi: kart {roi_k:+.4f} | kart-disi {roi_d:+.4f} | "
              f"fark {roi_k - roi_d:+.4f} | tek yonlu %{GUVEN:.0%} alt sinir "
              f"{'olculemedi' if alt is None else f'{alt:+.4f}'} (esik > {-DELTA_ROI:+.4f})")

        # EV bandi kirilimi (protokol par.0-6, ZORUNLU bilgi): ust bant tek
        # basina kaybediyorsa rapor yazmak zorunda — ust ceyrek asiri guveni
        biten = ayak[ayak["result"].isin(["won", "lost"])].copy()
        if len(biten) and "prob" in biten.columns:
            biten["ev"] = biten["prob"].astype(float) * biten["price"].astype(float) - 1
            print("\nEV bandi kirilimi (kart, bilgi):")
            for lo, hi in EV_BANTLARI:
                b = biten[(biten["ev"] >= lo) & (biten["ev"] < hi)]
                r, _ = _kelly_roi(b)
                print(f"  EV [{lo:.0%}, {hi:.0%}): n={len(b)} ROI {r:+.4f}")

        kontrol = monitor.clv_gate(c_diger)
        print("\nNEGATIF KONTROL — ayni boru hatti kart-DISI akista:")
        print(json.dumps(kontrol, indent=1, default=float))
        c1 = bool(kapi.get("ok"))
        c2 = alt is not None and alt > -DELTA_ROI
        print(f"\nSONUC: {'gecti' if (c1 and c2) else 'kaldi'} (C1={c1}, C2={c2})")
        print("SERH: 'konsensus kurulabilirdi' != 'ayak acilirdi' != 'kar edilirdi'. "
              "Bu sonuc TEK BASINA gercek para karari vermez.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
