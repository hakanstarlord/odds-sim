"""Çin Süper Ligi (CN1) — kapı sınavı (2026-08-29, Hakan kararı).

İskandinav kapı sınavının (arastirma/iskandinav_kapi_sinavi.py, 2026-08-12)
birebir kalıbı: kapılı ROI + Y-09 lig kapısı tablosu. Girdi ÖLÇÜM
defteridir (`data/cin.db` — CHN.csv'den kurulur, kimlik birleştirmeleri
raporda), üretim defteri DEĞİL. Çıktılar kanonik defterden AYRI
(`roi_cin.csv` / `roi_calib_cin.csv`); `cli backtest-roi` BİLEREK
kullanılmıyor (o komut kanonik `roi_results.csv`'ye yazar).

Model A saftır (`blend_alpha=None`): CN1'de xG yok.

ÖN-KAYIT ŞERHLERİ (koşumdan önce yazıldı):
- SINIR: CHN.csv'de alt/üst oranı yok → sınav YALNIZ 1X2 (İskandinav'la aynı).
- FİYAT EVRENİ: CHN fiyatları GERÇEK KAPANIŞ (PSC/MaxC/AvgC/B365C) — ana
  kanonik defter pre-closing'tir; konfaund CN1 ALEYHİNE muhafazakâr yönde
  (İskandinav raporu §4 ile aynı sınıf).
- DEVİG REFERANSI: roi._bets_for_match 'bet365' anahtarını okur ve ana
  yolda o anahtar FD Avg*'ı taşır (roi.py:81 belgeli). CHN'de B365C
  2014-2024'te YOK; ölçüm DB'sinde AvgC 'bet365' anahtarına hizalandı
  (gerçek B365C 'b365c' adıyla en-iyi-fiyat havuzunda durur) — böylece
  devig TÜM sezonlarda aynı büyüklükten ve ana yol semantiğiyle aynı.
  >>> ŞERH (2026-09-07, ONARILDI aynı gün): 2026-09-07 sabahı
  `roi._load_closing`'e `KAPANIS_BUROLARI` süzgeci eklendi (kanonik defterin
  fiyat evrenini pre-closing tutmak için) ve `b365c` o kümede. Bu betik
  `run_roi_backtest`'i YAMASIZ çağırdığı için `data/cin.db`'deki 807
  `b365c`/1x2 satırı havuzdan düşecekti — yön muhafazakâr (en iyi fiyat
  düşer → ROI düşer, KALIR hükmü sağlamlaşır) ama 2026-08-29 raporunun
  sayıları BİREBİR üremezdi. Aynı gün onarıldı: betik artık kendi
  yükleyicisini yamalıyor ve sınav evrenini `SINAV_BUROLARI` ile ÇİVİLİYOR
  (aşağıda). Üretimin süzgeci DEĞİŞTİRİLMEDİ.
- En-iyi fiyat 3-4 büro maksimumu (ana yol 17-büro max okur) — yine
  muhafazakâr yönde.

    python arastirma/cin_kapi_sinavi.py
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Windows konsolu cp1254'e düşebilir ve '≥' basımı ilk koşumda tabloyu
# kırdı (backtest bitmiş, kanıt yazılmıştı — yalnız basım). İskandinav
# betiği hiç Windows'ta koşmadığı için bu dal orada yok.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

KOK = Path(__file__).resolve().parent.parent
os.environ.setdefault("ODDS_DB_PATH", str(KOK / "data" / "cin.db"))

from odds_sim import backtest, db, roi  # noqa: E402

LIGLER = ["CN1"]

# >>> TEKRAR-URETILEBILIRLIK ONARIMI (2026-09-07) — EVREN DEGISMEDI.
#
# Bu betik `roi.run_roi_backtest`'i cagirir ve 2026-08-29'da `roi._load_closing`
# HICBIR suzgec tasimiyordu; sinav o gun bu DB'deki TUM 'closing' anahtarlarini
# gordu. 2026-09-07'de uretime `DEFTER_DISI_BUROLAR` suzgeci eklendi ve icinde
# `b365c` var — oysa BURADA `b365c` uretimin kapanis ailesi DEGIL, bu sinavin
# ON-KAYITLI fiyat havuzudur (modul docstring'i: "gercek B365C 'b365c' adiyla
# en-iyi-fiyat havuzunda durur"; CHN'de B365C 2014-2024 arasi YOK, o yuzden
# AvgC 'bet365' anahtarina hizalanmisti). Suzgecsiz kosumda o 807 satir
# havuzdan duserdi ve 2026-08-29 raporunun kapili ROI sayilari BIREBIR
# uremezdi.
#
# COZUM "suzgeci kaldirmak" DEGIL, sinavin evrenini CIVILEMEK: asagidaki
# kume 2026-08-29'da `data/cin.db`'de fiilen ne varsa ODUR (olculdu: 1x2'de
# avg 8.973 / bet365 8.973 / pinnacle 8.277 / b365c 807; totals satiri YOK,
# 'closing' disi satir YOK). Boylece ileride bir `--kur` kosumu DB'ye yeni
# anahtar yazsa da (orn. Adim 0'in `*fd` ailesi) sinav evreni SABIT kalir —
# fail-closed. Uretim tarafinin `roi.KAPANIS_BUROLARI` ayrimi BURAYA
# TASINMAZ: bu olcum DB'sinin ad uzayi uretiminkinden ayridir.
SINAV_BUROLARI = frozenset({"avg", "bet365", "pinnacle", "b365c"})


def kapanis_yukle(conn, league: str) -> dict:
    """`roi._load_closing`'in bu sinava ozgu esdegeri: YALNIZ SINAV_BUROLARI.

    Uretimin suzgecinden BAGIMSIZDIR (o, kanonik defterin fiyat rejimini
    korur; bu, 2026-08-29 kosumunun evrenini korur).
    """
    rows = conn.execute(
        """SELECT o.match_id, o.market, o.bookmaker, o.outcome, o.price
           FROM odds o JOIN matches m ON m.id = o.match_id
           WHERE m.league = ? AND o.fetched_at = 'closing'""",
        (league,)).fetchall()
    out: dict = {}
    for mid, market, book, outcome, price in rows:
        if book not in SINAV_BUROLARI:
            continue
        out.setdefault(mid, {}).setdefault(market, {}).setdefault(book, {})[outcome] = price
    return out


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
        # Sinav evreni civilenir (SINAV_BUROLARI); uretimin suzgeci bu yolda
        # calismaz — y09_gercek_kapanis'in monkeypatch kalibi, ters yonde.
        orijinal = roi._load_closing
        roi._load_closing = kapanis_yukle
        try:
            rec, cal = roi.run_roi_backtest(conn, goals_df, lig,
                                            retrain_days=args.retrain_days,
                                            blend_alpha=None)
        finally:
            roi._load_closing = orijinal
        print(f"{lig}: {len(rec)} bahis, {len(cal)} kalibrasyon kaydı "
              f"({time.time() - t0:.0f}s)", flush=True)
        roi.print_report(lig, rec)
        if not rec.empty:
            kayitlar.append(rec)
        if not cal.empty:
            calibler.append(cal)

    if not calibler:
        print("\nKalibrasyon kaydı yok — sınav üretilemedi.")
        return 0

    calib = pd.concat(calibler, ignore_index=True)
    if kayitlar:
        records = pd.concat(kayitlar, ignore_index=True)
    else:
        records = pd.DataFrame()
        print("\nHiç bahis açılmadı (kapılar eledi) — ROI ayağı boş, "
              "skill ayağı yine ölçülür.")

    veri = KOK / "data"
    records.to_csv(veri / "roi_cin.csv", index=False)
    calib.to_csv(veri / "roi_calib_cin.csv", index=False)
    print(f"\nKanıt yazıldı: {veri / 'roi_cin.csv'} ({len(records)} satır), "
          f"{veri / 'roi_calib_cin.csv'} ({len(calib)} satır)")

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
