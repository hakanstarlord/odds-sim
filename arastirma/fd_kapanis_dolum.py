"""football-data 1X2 KAPANIS geriye dolumu — KONTROLLU tek seferlik surucu.

(2026-09-06, Hakan: "acilis ve kapanis oranlarini kaydedip arsiv olusturalim".)
`fetch-history` bu is icin UYGUN DEGIL — canli kopya provasinda olculdu:
football-data 503 dondurunce E0/SP1/I1/F1 sessizce GitHub AYNASINA (oransiz)
dustu, T1/B1 ise API-FOOTBALL'a dustu ve kopyada B1'e 17 yeni mac + 1 yeni
takim kimligi acildi (AF adlari; team_merge sinifi). Bu surucu:
  - yalniz `source == 'football-data.co.uk'` olan dosyayi isler; ayna/AF'ye
    ASLA dusmez (ayna donerse sezon ATLANIR, yazilmaz);
  - istekler arasinda bekler (site burst'te 503 veriyor);
  - `--kaynak arsiv`: football-data engelli/kapaliyken web.archive.org'un ham
    (`id_`) kopyasi — CLAUDE.md'de kayitli dogrulama yolu; sezon SONRASI bir
    damgaya en yakin anlik goruntu istenir (tamamlanmis sezon dosyasi);
  - once/sonra olcum basar: mac sayisi ve takim kimligi sayisi DEGISMEMELI,
    yalniz odds satiri artmali (store_season upsert + INSERT OR IGNORE).
KULLANIM (sunucuda, odds-panel olarak; canli kopya provasi icin ODDS_DB_PATH):
  python arastirma/fd_kapanis_dolum.py --lig E0 SP1 I1 F1 T1 B1 --sezon 2122 2223 2324 2425 2526
  python arastirma/fd_kapanis_dolum.py ... --kaynak arsiv   # football-data 503 ise
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

# Sunucuda /tmp'den kosulur: repo koku ODDS_SIM_KOK ile verilir
# (/opt/odds_simulator/current); yerelde dosyanin kendi konumundan turer.
sys.path.insert(0, os.environ.get("ODDS_SIM_KOK",
                                  str(Path(__file__).resolve().parents[1])))

from odds_sim import db, football_data_uk as fd  # noqa: E402

# TEK YAMA NOKTASI `fd.SEASON_URLS`tir (2026-09-08): modul artik www ->
# apex sirasiyla dener ve yalniz `BASE_URL`i yamalamak arsiv istegini
# SESSIZCE delerdi (arsiv damgasi 404 verince sira apex'e gelir ve
# betik CANLI dosyayi indirip "arsivden dolduruldu" diye yazardi).
FD_URLS = fd.SEASON_URLS
ARSIV_URL = ("https://web.archive.org/web/{ts}id_/"
             "https://www.football-data.co.uk/mmz4281/{season}/{league}.csv")
LIGLER = ("E0", "SP1", "I1", "F1", "T1", "B1")


def _sezon_sonrasi_damga(sezon: str) -> str:
    """'2425' -> '20251231' (sezon bitiminden ALTI AY sonra: arsiv 'en yakin'
    anlik goruntuyu verir; temmuz damgasiyla E0 2122 80 / I1 2324 200 satirlik
    YARIM dosyalar geldi — canli kopya provasi 2026-09-06)."""
    yil = 2000 + int(sezon[2:])
    return f"{yil}1231"


def olc(conn) -> dict:
    yer = ",".join("?" for _ in LIGLER)
    return {
        "mac": dict(conn.execute(
            f"SELECT league, COUNT(*) FROM matches WHERE league IN ({yer}) GROUP BY 1",
            LIGLER).fetchall()),
        "kimlik": dict(conn.execute(
            f"SELECT league, COUNT(DISTINCT home_team) FROM matches WHERE league IN ({yer}) GROUP BY 1",
            LIGLER).fetchall()),
        "avgc_1x2": dict(conn.execute(
            """SELECT m.league, COUNT(DISTINCT m.id) FROM odds o JOIN matches m ON m.id = o.match_id
               WHERE o.bookmaker = 'avgc' AND o.market = '1x2' GROUP BY 1""").fetchall()),
        "odds": conn.execute("SELECT COUNT(*) FROM odds").fetchone()[0],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lig", nargs="+", default=list(LIGLER))
    ap.add_argument("--sezon", nargs="+", default=["2122", "2223", "2324", "2425", "2526"])
    ap.add_argument("--kaynak", choices=("fd", "arsiv"), default="fd")
    ap.add_argument("--bekleme", type=float, default=4.0)
    ap.add_argument("--kuru", action="store_true", help="indir ve say, YAZMA")
    a = ap.parse_args()

    conn = db.connect()
    db.init_db(conn)
    once = olc(conn)
    print("ONCE :", once)
    toplam_mac = toplam_oran = 0
    for lig in a.lig:
        for sezon in a.sezon:
            if a.kaynak == "arsiv":
                fd.SEASON_URLS = (
                    ARSIV_URL.replace("{ts}", _sezon_sonrasi_damga(sezon)),)
            else:
                fd.SEASON_URLS = FD_URLS
            try:
                df, source = fd.download_season(lig, sezon)
            except Exception as e:  # noqa: BLE001 — tek sezon dusmesi turu kesmesin
                print(f"{lig} {sezon}: indirilemedi ({type(e).__name__}: {str(e)[:80]}) — ATLANDI")
                time.sleep(a.bekleme)
                continue
            if source != "football-data.co.uk":
                print(f"{lig} {sezon}: kaynak {source} — ORANSIZ, ATLANDI (yazilmadi)")
                time.sleep(a.bekleme)
                continue
            c_var = sum(1 for k in fd.CLOSING_1X2_COLUMNS if k in df.columns)
            if a.kuru:
                print(f"{lig} {sezon}: {len(df)} satir, kapanis kolonu {c_var}/{len(fd.CLOSING_1X2_COLUMNS)} — KURU")
            else:
                n_mac, n_oran = fd.store_season(conn, lig, sezon, df)
                toplam_mac += n_mac
                toplam_oran += n_oran
                print(f"{lig} {sezon}: {n_mac} mac islendi, {n_oran} YENI oran satiri, "
                      f"kapanis kolonu {c_var}/{len(fd.CLOSING_1X2_COLUMNS)}")
            time.sleep(a.bekleme)
    fd.SEASON_URLS = FD_URLS
    sonra = olc(conn)
    print("SONRA:", sonra)
    for lg in a.lig:
        if once["mac"].get(lg) != sonra["mac"].get(lg) or once["kimlik"].get(lg) != sonra["kimlik"].get(lg):
            print(f"UYARI {lg}: mac {once['mac'].get(lg)}->{sonra['mac'].get(lg)} "
                  f"kimlik {once['kimlik'].get(lg)}->{sonra['kimlik'].get(lg)} — yeni satir/kimlik acildi!")
    print(f"TOPLAM: {toplam_mac} mac islendi, {toplam_oran} yeni oran satiri; "
          f"odds {once['odds']} -> {sonra['odds']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
