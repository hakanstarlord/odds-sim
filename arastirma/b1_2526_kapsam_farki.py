"""§4 adım 4 — B1 2526'daki 321 vs 311 maç farkı gerçek boşluk mu, yapı mı?

Kapsam denetimi (2026-07-25) api-football'da B1/2025 sezonunda 321 bitmiş maç
saymıştı; kendi defterimizde 311 football-data satırı var. Fark 10 maç.
İki olasılık: (a) football-data dosyası playoff/final-round maçlarını
taşımıyor (YAPI), (b) gerçek veri boşluğu.

Maliyet: TEK /fixtures isteği (league=144, season=2025). Pro penceresi
kapanınca ücretsiz planda 2025 sezonu erişilemez → bu soru sonra
cevaplanamaz.

Sunucuda koşulur (AF anahtarı orada):
    PYTHONDONTWRITEBYTECODE=1 python3 arastirma/b1_2526_kapsam_farki.py
"""
from __future__ import annotations

import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import find_dotenv, load_dotenv  # noqa: E402

from odds_sim import api_football as af  # noqa: E402
from odds_sim import db  # noqa: E402
from odds_sim import teams  # noqa: E402

# cli.py:792 ile ayni amac, ama usecwd=True SART: cipsiz load_dotenv()
# CAGIRAN DOSYANIN dizininden yukari yurur — betik /tmp'den kosarsa
# /opt/odds_simulator/.env'i HIC gormez ve "anahtar yok" der (birebir
# yasandi). CWD'den yurumek hem sunucuda (cd current) hem yerelde dogru.
load_dotenv(find_dotenv(usecwd=True))

BITMIS = {"FT", "AET", "PEN"}


def main() -> int:
    if not af.has_key():
        print("AF anahtarı yok — bu betik sunucuda koşulmalı.")
        return 1

    data = af._get("/fixtures", league=144, season=2025)
    fixtures = af.dogrula_fikstur(data, "B1/2025")["response"]
    print(f"AF yanıtı: {len(fixtures)} fikstür")

    bitmis = [f for f in fixtures
              if (f.get("fixture", {}).get("status", {}) or {}).get("short") in BITMIS]
    print(f"  bitmiş (FT/AET/PEN): {len(bitmis)}")
    print("  durum dağılımı:",
          dict(Counter((f.get("fixture", {}).get("status", {}) or {}).get("short")
                       for f in fixtures)))

    # Turlar: playoff yapısı buradan görünür.
    turlar = Counter(f.get("league", {}).get("round", "?") for f in bitmis)
    print("\n  BİTMİŞ maçların turları:")
    for tur, n in sorted(turlar.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"    {n:3d}  {tur}")

    conn = db.connect()
    rows = conn.execute(
        """SELECT match_date, home_team, away_team, source, status
           FROM matches WHERE league='B1' AND season='2526'"""
    ).fetchall()
    fd = [r for r in rows if r[3] == "football-data.co.uk"]
    print(f"\nDefterimiz (B1/2526): {len(rows)} satır, "
          f"{len(fd)} tanesi football-data")
    print("  kaynak dağılımı:", dict(Counter(r[3] for r in rows)))

    # AD ESLEMELI tam karsilastirma. Gun bazli sayim hangi macin eksik
    # oldugunu SOYLEMEZ (ayni gunde hem eksik hem mevcut mac olabilir);
    # AF adlari bizim evrene canonical_name ile cevrilir.
    evren = sorted({r[1] for r in fd} | {r[2] for r in fd})
    bizde = {(str(r[0])[:10], r[1], r[2]) for r in fd}
    # Gun toleransi +-1 GUN ile SINIRLI. "Ayni cift baska bir gunde var mi"
    # diye bakmak FAZLA GENIS: playoff yapisinda ayni ikili sezon icinde
    # birkac kez karsilasir, dolayisiyla gercek eksik mac sessizce yutulur
    # (ilk kosumda birebir oldu: 10 -> 8, ikisi yanlis muaf).
    def _yakin_var(ev: str, dep: str, gun: str) -> bool:
        try:
            d = date.fromisoformat(gun)
        except ValueError:
            return False
        return any((( d + timedelta(days=k)).isoformat(), ev, dep) in bizde
                   for k in (-1, 1))

    eksik = []
    for f in bitmis:
        t = f.get("teams", {})
        gun = (f.get("fixture", {}).get("date") or "")[:10]
        ev = teams.canonical_name(t.get("home", {}).get("name") or "", evren)
        dep = teams.canonical_name(t.get("away", {}).get("name") or "", evren)
        if (gun, ev, dep) in bizde:
            continue
        # AF tarihi UTC, FD tarihi yerel gun — gece yarisi cevresinde kayar.
        if _yakin_var(ev, dep, gun):
            continue
        eksik.append((gun, f.get("league", {}).get("round", "?"), ev, dep,
                      t.get("home", {}).get("name"), t.get("away", {}).get("name")))

    print(f"\n  AF'de olup defterde OLMAYAN maç: {len(eksik)}")
    tur_ozet = Counter(e[1] for e in eksik)
    for e in sorted(eksik):
        ham = "" if (e[2], e[3]) == (e[4], e[5]) else f"   (ham: {e[4]} - {e[5]})"
        print(f"    {e[0]}  [{e[1]:34s}] {e[2]} - {e[3]}{ham}")
    print("\n  Eksiklerin tur dağılımı:")
    for tur, n in sorted(tur_ozet.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"    {n:3d}  {tur}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
