"""O-11 skor-marj kalibrasyonu (2026-07-31).

FUZZY_MARGIN esigi kanitsiz atanamaz (proje ilkesi). Kalibrasyon evreni:
teams.ALIASES anahtarlari — hepsi GERCEK saglayici yazimidir ve dogru
hedefleri bilinir. Her anahtar icin alias yolu KAPALIYMIS gibi difflib'in
ilk iki adayi ve marji olculur:

1. difflib'in DOGRU cozdugu anahtarlarin marj dagilimi -> esik bu marjlarin
   ALTINDA kalmali ki (alias silinse bile) mesru cozumler dusmesin.
2. difflib'in YANLIS cozdugu/cozecegi anahtarlarda marj kucukse esik onlari
   None'a cevirir — riskin ta kendisi.
3. Yerel DB'deki tum lig evrenlerinde, mevcut difflib yolundan cozulen
   fikstur adi kalmadigi icin (hepsi ya exact/alias/normalize/subset)
   dusen mesru eslesme sayisi ayrica olculur.

Kosum: python -m arastirma.o11_marj_kalibrasyon  (ag istegi yok)
"""

import difflib
import sys

sys.path.insert(0, ".")

from odds_sim import backtest, db, teams  # noqa: E402


def marj_olc(anahtar: str, evren: list[str]):
    norm_known = {teams._normalize(t): t for t in evren}
    norm = teams._normalize(anahtar)
    close = difflib.get_close_matches(norm, list(norm_known), n=2,
                                      cutoff=teams.FUZZY_CUTOFF)
    if not close:
        return None
    s1 = difflib.SequenceMatcher(None, close[0], norm).ratio()
    s2 = (difflib.SequenceMatcher(None, close[1], norm).ratio()
          if len(close) > 1 else None)
    return (norm_known[close[0]], s1,
            norm_known[close[1]] if len(close) > 1 else None, s2,
            (s1 - s2) if s2 is not None else None)


def main() -> None:
    conn = db.connect()
    evrenler = {}
    for lg in ("E0", "D1", "SP1", "I1", "F1", "T1", "B1", "N1", "P1", "G1"):
        hist = backtest.load_league(conn, lg)
        if not hist.empty:
            evrenler[lg] = sorted(set(hist["home_team"])
                                  | set(hist["away_team"]))
    tum_evren = sorted({t for e in evrenler.values() for t in e})

    print(f"Kalibrasyon: {len(teams.ALIASES)} ALIAS anahtari, "
          f"{len(tum_evren)} kanonik ad ({len(evrenler)} lig)\n")
    print(f"{'anahtar':28s} {'difflib-1':22s} {'s1':>6s} "
          f"{'difflib-2':22s} {'s2':>6s} {'marj':>6s}  hukum")
    dogru_marjlar, riskli = [], []
    for anahtar, hedef in sorted(teams.ALIASES.items()):
        r = marj_olc(anahtar, tum_evren)
        if r is None:
            print(f"{anahtar:28s} {'—':22s} {'':>6s} {'—':22s} {'':>6s} "
                  f"{'—':>6s}  difflib esigi altinda (alias sart)")
            continue
        top1, s1, top2, s2, marj = r
        dogru = top1 == hedef
        if dogru and marj is not None:
            dogru_marjlar.append((marj, anahtar))
        if not dogru and (marj is None or marj >= teams.FUZZY_MARGIN):
            riskli.append((anahtar, top1, hedef))
        hukum = ("DOGRU cozum" if dogru else f"YANLIS (hedef: {hedef})")
        if marj is not None and marj < teams.FUZZY_MARGIN:
            hukum += " -> MARJ ALTINDA: artik None (belirsiz)"
        print(f"{anahtar:28s} {top1:22s} {s1:6.3f} {str(top2):22s} "
              f"{s2 if s2 is not None else 0:6.3f} "
              f"{marj if marj is not None else 9.999:6.3f}  {hukum}")

    print(f"\nDOGRU cozumlerin marjlari (esik {teams.FUZZY_MARGIN} bunlarin "
          "altinda kalmali):")
    for marj, anahtar in sorted(dogru_marjlar):
        isaret = "  <-- ESIGE TAKILIR" if marj < teams.FUZZY_MARGIN else ""
        print(f"  {marj:6.3f}  {anahtar}{isaret}")
    if riskli:
        print("\nDIKKAT — difflib YANLIS cozuyor ve marj esigi de "
              "yakalayamiyor (alias tek koruma):")
        for anahtar, top1, hedef in riskli:
            print(f"  {anahtar} -> {top1} (dogrusu {hedef})")

    # 3) fikstur regresyonu: mevcut scheduled adlarindan marj kurali
    # yuzunden None'a dusen var mi?
    print("\nFikstur regresyonu (yerel DB, scheduled adlar):")
    dusen = 0
    for lg, evren in evrenler.items():
        rows = conn.execute(
            "SELECT DISTINCT home_team FROM matches WHERE league=? AND "
            "status='scheduled' UNION SELECT DISTINCT away_team FROM matches "
            "WHERE league=? AND status='scheduled'", (lg, lg)).fetchall()
        for (ad,) in rows:
            sonuc, neden = teams.map_name_explain(ad, evren)
            if sonuc is None and neden.startswith(teams.BELIRSIZ_ONEKI):
                dusen += 1
                print(f"  [{lg}] {ad!r}: {neden}")
    if dusen == 0:
        print("  marj kurali hicbir mevcut fikstur adini dusurmedi.")


if __name__ == "__main__":
    main()
