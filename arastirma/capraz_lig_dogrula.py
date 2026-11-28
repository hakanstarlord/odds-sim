"""Ust lig / feeder ARASI kimlik birlesmesi icin ON DOGRULAMA (2026-07-28).

Birlestirme YAPMAZ — yalnizca her aday icin uc kosulu olcer:

  1. AYRI KULUP MU: iki ad ayni gun sahaya cikmis mi? (cikmissa AYRI kuluptur;
     lig ici taramadaki 'birbiriyle oynadi mi' testi capraz ligde tanimsiz,
     geriye bu kaliyor — bu yuzden ek olarak sezon ortusmesi de raporlanir)
  2. CAKISMA: hedef ad kaynak ligde ZATEN var mi? (varsa yeniden adlandirma
     iki kimligi ayni ligde carpistirir)
  3. GERI BOZULMA: birlestirmeden SONRA, bir sonraki ingest kaynak adi
     yeniden yazdiginda teams.canonical_name onu kanonik ada cozuyor mu?
     Cozemiyorsa migrasyon bir sonraki daily kosumunda GERI ALINIR ve
     ALIAS gerekir. En kritik kontrol budur.
"""


from odds_sim import db, teams
from odds_sim.football_data_uk import _known_history_teams

# (feeder_lig, feeder_adi, ust_lig, kanonik_ad)
# Kanonik ad = UST ligin yazimi: daily tazelemesi football-data'dan ust lige
# duser, sabit nokta orasidir.
ADAYLAR = [
    ("D1B", "Arminia Bielefeld",      "D1",   "Bielefeld"),
    ("D1B", "SV Darmstadt 98",        "D1",   "Darmstadt"),
    ("D1B", "1. FC Köln",             "D1",   "FC Koln"),
    ("D1B", "SpVgg Greuther Fürth",   "D1",   "Greuther Furth"),
    ("D1B", "Hamburger SV",           "D1",   "Hamburg"),
    ("D1B", "FC Heidenheim",          "D1",   "Heidenheim"),
    ("D1B", "Hertha BSC",             "D1",   "Hertha"),
    ("D1B", "FC Schalke 04",          "D1",   "Schalke 04"),
    ("D1B", "FC St. Pauli",           "D1",   "St Pauli"),
    ("E0B", "Sheffield Utd",          "E0",   "Sheffield United"),
    ("F1B", "Clermont Foot",          "F1",   "Clermont"),
    ("F1B", "Saint Etienne",          "F1",   "St Etienne"),
    ("F1B", "Estac Troyes",           "F1",   "Troyes"),
    ("SP1B", "Espanyol",              "SP1",  "Espanol"),
    ("SP1B", "Granada CF",            "SP1",  "Granada"),
    # 2026-08-25: B1B feeder'i 07-28 turundan SONRA eklendi, bu aday o turda
    # hic taranmadi. Yazim farki yalniz AKSAN.
    ("B1B", "RAAL La Louvière",       "B1",   "RAAL La Louviere"),
]


def gunler(conn, lig, ad):
    return {r[0] for r in conn.execute(
        """SELECT date(match_date) FROM matches
           WHERE league=? AND (home_team=? OR away_team=?) AND ftr IS NOT NULL""",
        (lig, ad, ad))}


def sezonlar(conn, lig, ad):
    return {r[0] for r in conn.execute(
        """SELECT season FROM matches
           WHERE league=? AND (home_team=? OR away_team=?) AND ftr IS NOT NULL""",
        (lig, ad, ad)) if r[0]}


def main():
    conn = db.connect()
    print(f"{'feeder':<6}{'kaynak ad':<24}{'->':^4}{'kanonik':<20}"
          f"{'ayni gun':>9}{'cakisma':>9}{'geri-boz':>10}")
    print("-" * 82)
    sorunlu = []
    for feeder, eski, ust, yeni in ADAYLAR:
        # 1. ayni gun sahaya cikmis mi
        ortak_gun = gunler(conn, feeder, eski) & gunler(conn, ust, yeni)
        # 2. hedef ad kaynak ligde zaten var mi
        n_hedef = conn.execute(
            """SELECT COUNT(*) FROM matches WHERE league=? AND (home_team=? OR away_team=?)""",
            (feeder, yeni, yeni)).fetchone()[0]
        # 3. birlestirmeden sonra ingest adi yeniden yazarsa ne olur
        known = set(_known_history_teams(conn, feeder))
        known.discard(eski)
        known.add(yeni)
        cozum = teams.canonical_name(eski, sorted(known))
        geri_bozar = cozum != yeni

        bayrak = []
        if ortak_gun:
            bayrak.append("AYRI-KULUP")
        if n_hedef:
            bayrak.append("CAKISMA")
        if geri_bozar:
            bayrak.append("GERI-BOZAR")
        if bayrak:
            sorunlu.append((feeder, eski, yeni, bayrak, cozum))

        print(f"{feeder:<6}{eski:<24}{'->':^4}{yeni:<20}"
              f"{len(ortak_gun):>9}{n_hedef:>9}{'EVET' if geri_bozar else 'hayir':>10}")
        s_f, s_u = sezonlar(conn, feeder, eski), sezonlar(conn, ust, yeni)
        ort_sezon = s_f & s_u
        print(f"       sezon  feeder={sorted(s_f)}  ust={sorted(s_u)}"
              + (f"  ORTAK={sorted(ort_sezon)}" if ort_sezon else ""))
        if geri_bozar:
            print(f"       !! canonical_name({eski!r}) -> {cozum!r} (kanonik degil)")

    print("\n" + "=" * 82)
    if not sorunlu:
        # Sayi ELLE yazilmaz: ADAYLAR buyudukce cumle kendiliginde guncellenir.
        # (Sabit "15/15" 2026-08-25'te RAAL eklenince bayat kaldi — makas /
        # 1X2 kuyrugu / ODDS_API_TAVAN turlarindaki ayni circir kalibi.)
        print(f"TUM ADAYLAR TEMIZ — {len(ADAYLAR)}/{len(ADAYLAR)} "
              "birlestirmeye uygun.")
    else:
        print(f"SORUNLU: {len(sorunlu)} aday")
        for feeder, eski, yeni, bayrak, cozum in sorunlu:
            print(f"  [{feeder}] {eski!r} -> {yeni!r}: {', '.join(bayrak)}"
                  + (f" (cozum: {cozum!r})" if "GERI-BOZAR" in bayrak else ""))


if __name__ == "__main__":
    main()
