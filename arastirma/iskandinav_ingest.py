"""İskandinav ek-lig verisini AYRI bir ölçüm veritabanına alır (yol haritası 7).

Neden ayrı DB: *"veri toplamak kapı açmak değildir."* Bu ligler kapı
sürecinden (ξ ayarı, kalibrasyon/skill, kapılı ROI) GEÇMEDEN üretim
defterine girmez. Ayrıca ek-lig ligleri feeder'sızdır ve hiçbir üst/alt lig
havuzuna bağlı değildir — kendi başlarına eğitilip ölçülebilirler.

Girdi CSV'leri `data/ek_lig/*.csv` altındadır; sunucudan (Finlandiya)
indirilmiştir çünkü football-data.co.uk Türkiye'den DNS engellidir.
Ağ isteği YOK — dosyadan okur (`fetch_extra_history(indir=...)` enjeksiyonu).

    python arastirma/iskandinav_ingest.py [--db data/iskandinav.db]
"""
from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from odds_sim import db, football_data_uk as fd  # noqa: E402

CSV_DIR = Path(__file__).resolve().parent.parent / "data" / "ek_lig"


def dosyadan_indir(file_code: str) -> pd.DataFrame:
    """download_extra'nın dosya karşılığı — AYNI doğrulama kapılarından geçer."""
    ham = (CSV_DIR / f"{file_code}.csv").read_bytes()
    try:
        raw = ham.decode("utf-8-sig")
    except UnicodeDecodeError:
        raw = ham.decode("latin-1")
    df = pd.read_csv(io.StringIO(raw), on_bad_lines="skip")
    missing = set(fd.EXTRA_REQUIRED) - set(df.columns)
    if missing:
        raise SystemExit(f"{file_code}: zorunlu kolonlar eksik: {sorted(missing)}")
    return df


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/iskandinav.db")
    ap.add_argument("--sezon", type=int, default=20)
    args = ap.parse_args()

    yol = Path(args.db)
    conn = db.connect(yol)
    db.init_db(conn)

    saved = fd.fetch_extra_history(conn, list(fd.EXTRA_LEAGUES), args.sezon,
                                   indir=dosyadan_indir)
    print("\n" + "=" * 64)
    print("KAPSAM ÖZETİ")
    print("=" * 64)
    print(f"  hedef DB: {yol}")
    for lig, n in saved.items():
        rows = conn.execute(
            """SELECT COUNT(*), MIN(match_date), MAX(match_date),
                      COUNT(DISTINCT season),
                      COUNT(DISTINCT home_team)
               FROM matches WHERE league = ?""", (lig,)).fetchone()
        oran = conn.execute(
            """SELECT COUNT(*) FROM odds o JOIN matches m ON m.id = o.match_id
               WHERE m.league = ?""", (lig,)).fetchone()[0]
        kapanisli = conn.execute(
            """SELECT COUNT(DISTINCT m.id) FROM matches m
               JOIN odds o ON o.match_id = m.id
               WHERE m.league = ? AND o.bookmaker = 'pinnacle'""", (lig,)).fetchone()[0]
        print(f"\n  {lig}: {rows[0]} maç ({rows[1]} → {rows[2]}), "
              f"{rows[3]} sezon, {rows[4]} takım")
        print(f"       {oran} oran satırı | Pinnacle kapanışı olan maç: "
              f"{kapanisli} (%{100 * kapanisli / max(rows[0], 1):.0f})")
    print("\n  NOT: bu DB ÜRETİM DEĞİLDİR — kapı süreci kanıtı için ölçüm defteridir.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
