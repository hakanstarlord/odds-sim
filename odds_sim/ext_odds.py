"""Harici tarihsel oran ici aktarici.

Kaynak: xgabora/Club-Football-Match-Data-2000-2025 (football-data.co.uk tabanli;
~17 sirket maksimumu + piyasa ortalamasi, 1X2 + alt/ust 2.5). Oranlar mevcut
maclara fetched_at='closing' satirlari olarak eklenir; eslesmeyen maclar
atlanir ve raporlanir. Kaynak dosya: data/Matches_ext.csv

>>> ARTIK TEK TOTALS KAYNAGI DEGIL (2026-08-24). Bu depo o gun OLUYDU (son
veri commit'i 2025-06-27) ve ODDS_COLUMNS yillarca yalniz 1X2 okudugu icin
2026-27'de totals kaniti HIC birikmiyordu (olculdu: SP1/I1/B1 hepsi 0).
football_data_uk.TOTALS_CLOSING_COLUMNS o gun eklendi: gunluk FD
tazelemesi artik GERCEK KAPANIS totals'ini da yaziyor ve buro anahtarlari
`c` SONEKLIDIR (b365c/maxc/avgc) — boylece buradaki PRE-CLOSING satirlarla
AYIRT EDILEBILIR.

>>> SERH 1 — "OLU" HUKMU BAYATLADI (olculdu 2026-09-07): depo 2026-09-05'te
yeniden guncellendi ("Update dataset through early 2026-27 season"), veri
2026-09-03'e kadar geliyor (238.858 satir; yerel kopyamiz 230.557 / 2025-06-01).
Yukaridaki gerekce O GUNUN fotografidir ve TOTALS_CLOSING_COLUMNS karari
bundan etkilenmez: FD'nin kendi C'li kolonu ileriye donuk kanit icin dogru
kaynaktir. Tazeleme yapilip yapilmayacagi AYRI ve acik bir karardir.

>>> SERH 2 — "kanonik defterin bilesimi DEGISMEDI" IDDIASI YANLISTI ve
2026-09-07'de duzeltildi. Burada eskiden "roi.py'nin bookmaker='max' secimi
`c` sonekli anahtarlari kendiliginden tuketmez" yaziyordu; roi.py'de oyle bir
SECIM yoktu — `_load_closing` bolumun tamamini yukluyor, `_bets_for_match` en
iyi fiyati tum burolar arasinda max() ile aliyordu ("max" bir yuklem degil,
buradaki Max* kolonlarindan gelen bir BURO ADI). Ayrim artik kodda:
roi.KAPANIS_BUROLARI + `_load_closing` suzgeci, testle kilitli. Olcum ve
etkisi o blokta. UZLASTIRMA: asagidaki "YON" paragrafinin 2026-08-18
olcumu (n=435, duz +%0,91 -> +%1,77) ile 09-07 olcumu (n=1.429 -> 1.230,
+%3,87 -> +%7,53) AYNI YONU gosterir, buyukluk farki PROTOKOL farkidir —
08-18 dar arsiv kesitinde SABIT secimle olctu, 09-07 defterin tamamini
yeniden fiyatlayip secimi yeniden kosturdu.

>>> PROVENANS OLCULDU VE ACIK SORU KAPANDI (2026-08-18, 7. bagimsiz inceleme).
Bu dosyanin okudugu kolonlar football-data.co.uk'nin C EKI TASIMAYAN, yani
PRE-CLOSING (acilistan sonra toplanan) setidir; GERCEK kapanis FD'de C'li
kolonlardadir (B365CH/MaxCH/AvgCH...). Uzun sure "acilis mi kapanis mi"
bilinmiyordu ve CLAUDE.md bunu bilincli olarak ACIK SORU ilan etmisti.

ALTIN STANDART OLCUM: FD'nin ham sezon dosyalari (ayni dosyada HEM C'siz HEM
C'li set vardir) web.archive.org uzerinden alindi (dogrudan erisim BTK
engelli), (Division, MatchDate, HomeTeam, AwayTeam) ile birebir join edildi.
Otantiklik once dogrulandi: eslesen 3.653 macin skorlari canli defterle %100
ayni. Sonuc (n=2.384 mac; bagimsiz ikinci kosumda da ayni):

    ext kolonu   FD C'siz (pre-closing)   FD C'li (kapanis)
    OddHome      AvgH        %100,00      AvgCH        %4,61
    MaxHome      MaxH        %100,00      MaxCH        %6,17
    Over25       Avg>2.5     %100,00      AvgC>2.5     %4,79
    MaxOver25    Max>2.5     %100,00      MaxC>2.5     %5,29

IKI SONUC — ikisi de deftere isler:
  (1) 'closing' ETIKETI YANLIS. Deger DEGISTIRILMEDI cunku bu dize kodda bir
      BOLUM ANAHTARIDIR: 16 karsilastirma yerinin 15'i `!= 'closing'` ile
      canli cekimi tarihsel defterden ayirir, yalniz roi.py `== 'closing'`
      ile secer. Bolum mantigi etiketin anlamindan BAGIMSIZ olarak dogru
      calisiyor; dizeyi degistirmek genis yaricapli ve kazancsiz olurdu.
      Duzeltme PROZADADIR: hicbir yuzey bu satirlara "kapanis" demez.
  (2) 'bet365' ETIKETI DE YANLIS. OddHome/Over25 gercek Bet365 DEGIL, FD'nin
      Avg* kolonudur — yani ~17 buronun ORTALAMASI (gercek B365* ile eslesme
      yalniz %7,04). Yani defterde tek gercek buronun fiyati HIC YOKTUR.
      Bookmaker adi burada da DEGISTIRILMEDI: db.py'de
      UNIQUE(match_id,bookmaker,market,outcome,fetched_at) + INSERT OR IGNORE
      var ve DB'de zaten 16.710 ayri 'avg' satiri bulunuyor; ad degisimi
      catisma uretir ve defteri yeniden uretmeyi gerektirir.
      HAFIFLETICI (olculdu): canli value._market_consensus da p_market'i
      buro basina shin + burolar arasi ORTALAMA ile kurar, yani backtest'in
      Avg kullanmasi canli davranisa gercek tek-buro fiyatindan DAHA YAKINDIR.
      Yanlis olan ISIMDIR, kullanilan buyukluk degil.

YON — RAPORUN IMA ETTIGININ TERSI (olculdu, sabit secimle, n=435 kapili
bahis): gercek kapanis fiyatiyla ROI DUSMUYOR, YUKSELIYOR (duz +%0,91 ->
+%1,77; kelly +%0,35 -> +%1,07). Sebep yapisal: 17-buro maksimumu kickoff'a
dogru GENISLER (daha cok buro fiyatlar). Yani defter fiyat SEVIYESINDE
muhafazakardir. AMA ayni degisim piyasayi da keskinlestirir ve evrensel
kriteri (skill = ll_piyasa - ll_blend) vurur — ayrintisi CLAUDE.md'de.
"""

import pandas as pd

from . import db, teams

LEAGUES = ["E0", "D1", "SP1", "I1", "F1", "T1", "N1", "P1", "B1", "G1"]

# csv kolonu -> (bookmaker, market, outcome)
#
# ADLANDIRMA SERHI (2026-08-18 olcumu, ayrinti dosya docstring'inde):
# "bet365" etiketli kolonlar (OddHome/OddDraw/OddAway/Over25/Under25)
# GERCEK Bet365 DEGIL, FD'nin Avg* kolonudur — ~17 buronun ORTALAMASI.
# "max" etiketi DOGRUDUR (FD Max* ile %100 esit). Ikisi de PRE-CLOSING.
# Etiketler bilerek degistirilmedi (UNIQUE + INSERT OR IGNORE catismasi ve
# defterin yeniden uretimi gerekirdi); yuzeyler dogru adi kullanir.
ODDS_MAP = {
    "OddHome": ("bet365", "1x2", "H"), "OddDraw": ("bet365", "1x2", "D"),
    "OddAway": ("bet365", "1x2", "A"),
    "MaxHome": ("max", "1x2", "H"), "MaxDraw": ("max", "1x2", "D"),
    "MaxAway": ("max", "1x2", "A"),
    "Over25": ("bet365", "totals", "over2.5"),
    "Under25": ("bet365", "totals", "under2.5"),
    "MaxOver25": ("max", "totals", "over2.5"),
    "MaxUnder25": ("max", "totals", "under2.5"),
}


def import_odds(conn, csv_path: str = "data/Matches_ext.csv",
                since: str = "2022-07-01") -> dict:
    df = pd.read_csv(csv_path, usecols=["Division", "MatchDate", "HomeTeam",
                                        "AwayTeam"] + list(ODDS_MAP))
    df = df[df["Division"].isin(LEAGUES) & (df["MatchDate"] >= since)]

    stats = {"eslesen": 0, "eslesmeyen": 0, "oran": 0}
    for league, group in df.groupby("Division"):
        # ligdeki mevcut maclar: (tarih, ev, dep) -> id
        rows = conn.execute(
            """SELECT id, date(match_date), home_team, away_team FROM matches
               WHERE league = ? AND ftr IS NOT NULL""", (league,)).fetchall()
        by_date: dict[str, list] = {}
        for mid, d, h, a in rows:
            by_date.setdefault(d, []).append((mid, h, a))

        for row in group.itertuples():
            cands = by_date.get(row.MatchDate, [])
            match_id = None
            for mid, h, a in cands:
                if h == row.HomeTeam and a == row.AwayTeam:
                    match_id = mid
                    break
            if match_id is None and cands:  # ad farklari (ozellikle T1): bulanik esle
                mh = teams.map_name(row.HomeTeam, [c[1] for c in cands])
                ma = teams.map_name(row.AwayTeam, [c[2] for c in cands])
                for mid, h, a in cands:
                    if h == mh and a == ma:
                        match_id = mid
                        break
            if match_id is None:
                stats["eslesmeyen"] += 1
                continue
            stats["eslesen"] += 1
            for col, (book, market, outcome) in ODDS_MAP.items():
                price = getattr(row, col)
                if price is not None and pd.notna(price) and float(price) > 1.0:
                    db.insert_odds(conn, match_id, book, market, outcome,
                                   float(price), "closing")
                    stats["oran"] += 1
        conn.commit()
        print(f"{league}: kumulatif eslesen {stats['eslesen']}, "
              f"eslesmeyen {stats['eslesmeyen']}")
    return stats
