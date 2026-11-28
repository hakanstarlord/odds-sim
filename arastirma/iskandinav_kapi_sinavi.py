"""İskandinav ligleri — kapı süreci (yol haritası 7, adım 2).

Kapılı ROI + Y-09 lig kapısı tablosu. Girdi ÖLÇÜM defteridir
(`data/iskandinav.db`), üretim defteri DEĞİL.

ÇIKTI DOSYALARI KANONİK DEFTERDEN AYRIDIR (`roi_iskandinav.csv` /
`roi_calib_iskandinav.csv`). Bu betik BİLEREK `cli backtest-roi`
kullanmıyor: o komut çıktıyı `db.DB_PATH.parent / "roi_results.csv"`
adresine yazar ve `ODDS_DB_PATH` ölçüm defterine çevrilse bile o yol
`data/` altında kalır — yani kapıdan geçmemiş ligler KANONİK A defterine
karışırdı.

Model A saftır (`blend_alpha=None`): bu liglerde xG yok, harman ağırlığı
zaten 0'a düşerdi; sınav yolunu gereksiz yere yavaşlatmıyoruz.

SINIR: ek-lig dosyalarında alt/üst oranı yok → sınav YALNIZ 1X2.

    python arastirma/iskandinav_kapi_sinavi.py
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

KOK = Path(__file__).resolve().parent.parent
os.environ.setdefault("ODDS_DB_PATH", str(KOK / "data" / "iskandinav.db"))

from odds_sim import backtest, db, roi  # noqa: E402

LIGLER = ["DK1", "SE1", "NO1", "FI1"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--leagues", nargs="+", default=LIGLER)
    ap.add_argument("--retrain-days", type=int, default=28)
    args = ap.parse_args()

    conn = db.connect()
    db.init_db(conn)

    kayitlar, calibler = [], []
    for lig in args.leagues:
        goals_df = backtest.load_league(conn, lig)
        if goals_df.empty:
            print(f"{lig}: veri yok, atlaniyor")
            continue
        t0 = time.time()
        rec, cal = roi.run_roi_backtest(conn, goals_df, lig,
                                        retrain_days=args.retrain_days,
                                        blend_alpha=None)
        print(f"{lig}: {len(rec)} bahis, {len(cal)} kalibrasyon kaydı "
              f"({time.time() - t0:.0f}s)", flush=True)
        roi.print_report(lig, rec)
        if not rec.empty:
            kayitlar.append(rec)
        if not cal.empty:
            calibler.append(cal)

    if not kayitlar:
        print("\nHiçbir ligde bahis açılmadı — kapı tablosu üretilemez.")
        return 0

    records = pd.concat(kayitlar, ignore_index=True)
    calib = pd.concat(calibler, ignore_index=True)
    roi.print_report("TÜM İSKANDİNAV", records)

    veri = KOK / "data"
    records.to_csv(veri / "roi_iskandinav.csv", index=False)
    calib.to_csv(veri / "roi_calib_iskandinav.csv", index=False)
    print(f"\nKanıt yazıldı: {veri / 'roi_iskandinav.csv'} "
          f"({len(records)} satır), {veri / 'roi_calib_iskandinav.csv'} "
          f"({len(calib)} satır)")

    print("\n" + "=" * 78)
    print("Y-09 LİG KAPISI TABLOSU (dondurulmuş eşikler: bahis≥100 / gün≥10 / maç≥150)")
    print("=" * 78)
    tablo = roi.league_gate_table(records, calib)
    with pd.option_context("display.width", 200, "display.max_columns", 50):
        print(tablo.to_string(index=False))
    print("\nKARAR DAĞILIMI:", dict(tablo["karar"].value_counts())
          if "karar" in tablo.columns else "(kolon yok)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
