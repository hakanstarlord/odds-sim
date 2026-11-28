"""Bolunmus takim kimliklerini tek kanonik ada indirger (idempotent migrasyon).

Ayni kulubun iki ayri adla kaydedilmesi modelin hucum/savunma ratingini
ikiye boler: her yari, takimin gercek mac sayisinin yarisiyla derecelenir ve
lige yeni cikan takimlarin gucu bozulur. Feeder ligler (I1B/SP1B ... ->
backtest.FEEDER_LEAGUE) ust ligin EGITIM havuzuna girdiginden hata ust lige
de tasinir.

Kok neden (2026-07-28 taramasi): api_football.fetch_season saglayici adini
HAM yaziyordu — football_data_uk.store_season'daki map_name kanoniklestirmesi
o yolda yoktu. 2024-25 sezonu D1B ingest'i uzun resmi adlari kullaninca
("1. FC Kaiserslautern"), onceki sezonlarin kisa adlarindan ("FC
Kaiserslautern") ayri sekiz kimlik olustu. Ayrica football_data_uk
CSV'yi kosulsuz latin-1 cozuyordu; UTF-8 sunulan D2 2025-26 dosyasi
'PreuÃ\x9fen MÃ¼nster' mojibake'sini uretip dokuzuncu kimligi acti.
Iki yol da bu turla duzeltildi; bu modul GECMIS veriyi onarir.

Betik iki tarafta da kosulabilir olmalidir: yerel data/ kopyasi BAYATTIR,
canli veritabani Hetzner sunucusundadir ve deploy_server.bat data/ gondermez.
Bu yuzden migrasyon CLI komutudur (kod deploy'uyla sunucuya gider):

    python -m odds_sim.cli takim-birlestir            # kuru kosum (rapor)
    python -m odds_sim.cli takim-birlestir --uygula   # yazar
"""

import difflib
import unicodedata
from collections import defaultdict

from .teams import _fold, _normalize

# (lig, birlestirilecek ad, kanonik ad)
#
# KANONIK AD SECIMI: o ligde football-data.co.uk ingest'inin HALEN cozdugu
# yazim secildi (2025-26 sezonu FD kaynakli satirlarda gorulen ad). Boylece
# kanonik ad bir SABIT NOKTADIR — sonraki daily tazelemesi ayni kimlige
# duser, kimlik yeniden bolunmez. FD karsiligi olmayan iki vakada (Jahn
# Regensburg 3. Lig'e dustu; Cosenza/Como AF-only I1B kayitlari) en uzun
# gecmise sahip ve ust ligle tutarli yazim secildi — 'Como' ayni zamanda
# I1'in (Serie A) yazimidir, feeder-ust lig kopruleri o kimlik uzerinden
# kurulur.
#
# Her cift IKI testten gecti: (1) birbiriyle hic oynamamislar, (2) hic ayni
# gun sahaya cikmamislar. Bir kulup kendiyle oynayamaz; bu iki kosul
# saglanmadan birlestirme YAPILMAZ.
SPLIT_IDENTITIES = [
    # --- D1B (2. Bundesliga) — 2024-25 AF ingest'i uzun resmi adlar kullandi
    ("D1B", "1. FC Kaiserslautern", "FC Kaiserslautern"),
    ("D1B", "1. FC Magdeburg", "FC Magdeburg"),
    ("D1B", "1. FC Nürnberg", "FC Nurnberg"),
    ("D1B", "Fortuna Düsseldorf", "Fortuna Dusseldorf"),
    ("D1B", "Hertha Berlin", "Hertha BSC"),
    ("D1B", "SSV Jahn Regensburg", "Jahn Regensburg"),
    # ters yon: 2025-26 FD satiri aksanli yazimi cozuyor, eski AF adi tasinir
    ("D1B", "SpVgg Greuther Furth", "SpVgg Greuther Fürth"),
    # mojibake (UTF-8 baytlari latin-1 okunmus) -> dogru yazim
    ("D1B", "PreuÃ\x9fen MÃ¼nster", "Preußen Münster"),
    # --- I1B (Serie B) — I1'in (ACTIVE_LEAGUES) egitim havuzuna girer
    ("I1B", "como", "Como"),
    # 2022-23 duzenli sezonu 'Nuova Cosenza', ayni sezonun PLAYOUT iki maci
    # 'Cosenza' adiyla kaydedilmis; sonraki sezonlar 'Cosenza'. Ayni kulup.
    ("I1B", "Nuova Cosenza", "Cosenza"),
    # --- T1 (Super Lig) — CAPRAZ KAYNAK bolunmesi, ustteki vakalardan
    # FARKLI SINIF. FD 2026-27'de 'Amedspor', api-football 'Amed' yaziyor
    # ve upsert anahtari (lig, tarih, ev, dep) oldugu icin AYNI MAC defterde
    # IKI 'finished' satir olarak durdu (Y-02 cift sayim; ikisi de
    # backtest.load_league egitim cercevesine giriyordu).
    #
    # YUKARIDAKI IKI STANDART TEST BURADA UYGULANAMAZ ve uygulanmamalidir:
    # "hic ayni gun sahaya cikmamis" olcutu iki adin AYRI kulup oldugunu
    # gosterir, ama burada iki satir AYNI MACIN iki kaynaktaki kaydidir —
    # yani ayni gun olmalari tam da KIMLIK KANITIDIR, karsi kanit degil.
    # Yerine gecen kanit (2026-08-24 canli defterde olculdu): ayni lig,
    # ayni tarih (2026-08-16), ayni rakip (Erzurumspor FK), ayni skor (3-0),
    # farkli 'source'. Bir kulup ayni gun ayni rakibe karsi iki mac oynayamaz.
    #
    # KANONIK AD 'Amed': T1'in gecmis evreni api-football'dan beslenir,
    # T1B'de (feeder) zaten 'Amed' var ve canli fikstur adi 'Amed SK' de
    # ona cozulur. Ileriye donuk kapi teams.ALIASES['Amedspor'] = 'Amed'
    # (o olmadan bir sonraki FD tazelemesi kimligi YENIDEN acardi).
    ("T1", "Amedspor", "Amed"),
]


# --- IKINCI SINIF: ust lig / feeder ARASI bolunme (2026-07-28) --------------
#
# backtest.load_league ust ligi ve feeder'ini TEK egitim cercevesine havuzlar;
# ayni kulup iki ligde farkli yaziliyorsa rating yine bolunur — ustelik tam da
# feeder'in var olma sebebi olan inip/cikan takimlarda.
#
# YON: her zaman FEEDER satirlari UST LIGIN yazimina cevrilir. Ust lig
# football-data kapsamindadir (backtest.FOOTBALL_DATA_COVERED) ve daily
# tazelemesi oraya duser — sabit nokta orasidir. Feeder api-football'dan
# beslenir ve teams.canonical_name onu artik kanonik ada cozer.
#
# Her aday UC testten gecti (arastirma/capraz_lig_dogrula.py):
#   1. iki ad hic ayni gun sahaya cikmamis (ciksaydi AYRI kulup olurdu)
#   2. hedef ad feeder ligde zaten yok (cakisma olmaz)
#   3. birlestirmeden SONRA canonical_name kaynak adi kanonige cozuyor —
#      yoksa migrasyon bir sonraki daily kosumunda GERI BOZULURDU.
#      'Arminia Bielefeld' ve 'Estac Troyes' bu testte kaldi, ALIAS eklendi.
# Sezon desenleri de terfi/kume dusmeyle tutarli (ayrik sezonlar).
CROSS_LEAGUE_IDENTITIES = [
    # D1/D1B: Bundesliga football-data KISA adlari, 2. Bundesliga
    # api-football UZUN adlari tasiyordu — ortak kimlik ('cipa') 2'ye dusmustu
    # (E0/E0B 9, F1/F1B 10, SP1/SP1B 9).
    ("D1B", "Arminia Bielefeld", "Bielefeld"),
    ("D1B", "SV Darmstadt 98", "Darmstadt"),
    ("D1B", "1. FC Köln", "FC Koln"),
    ("D1B", "SpVgg Greuther Fürth", "Greuther Furth"),
    ("D1B", "Hamburger SV", "Hamburg"),
    ("D1B", "FC Heidenheim", "Heidenheim"),
    ("D1B", "Hertha BSC", "Hertha"),
    ("D1B", "FC Schalke 04", "Schalke 04"),
    ("D1B", "FC St. Pauli", "St Pauli"),
    # ACTIVE liglere dokunanlar
    ("E0B", "Sheffield Utd", "Sheffield United"),
    ("F1B", "Clermont Foot", "Clermont"),
    ("F1B", "Saint Etienne", "St Etienne"),
    ("F1B", "Estac Troyes", "Troyes"),
    ("SP1B", "Espanyol", "Espanol"),
    ("SP1B", "Granada CF", "Granada"),
    # --- B1/B1B (2026-08-25). B1B 2026-08-08'de feeder olarak eklendi, yani
    # 07-28 capraz turundan SONRA — bu bolunme o turda hic taranmadi ve
    # canliya kadar acik kaldi. Yazim farki YALNIZ AKSAN: football-data
    # (ust lig, sabit nokta) 'RAAL La Louviere', api-football (feeder)
    # 'RAAL La Louvière'.
    #
    # ZARAR OLCULDU (2026-08-24, canli defter): canli fikstur adi aksanli
    # oldugu icin havuzlanmis evrende B1B kimligine 'exact' ile dusuyordu —
    # yani RAAL, 2024-25 Challenger Pro League'in 29 maciyla derecelendi ve
    # ust ligin 37 maci KULLANILMADI. Gercek fitle: attack +0,1146 ->
    # +0,0291, defense -0,2515 -> -0,1885; 29 Agustos RAAL-KV Mechelen
    # macinda P(1) 0,4196 yerine 0,3587 (6,1 PUAN, yon modeli RAAL LEHINE
    # sisiriyor). Ikinci eksen: B1B satirlarinin 29/29'unda xG BOS, B1
    # football-data satirlarinin 37/37'sinde DOLU -> bolunmus kimlikli
    # maclarda w_eff=0.00, yani cift sinavla onaylanmis a=0,5 harmani
    # fiilen devre disi kaliyordu.
    #
    # UC ON KOSUL CANLI VERIDE OLCULDU (arastirma/capraz_lig_dogrula.py):
    #   1. ortak gun 0 (B1B'de 29 gun, B1'de 37 gun) -> ayni kulup
    #   2. 'RAAL La Louviere' B1B'de 0 satir -> cakisma yok
    #   3. birlestirmeden SONRA map_name aksanli adi 'normalize' daliyla
    #      cozuyor -> ALIAS GEREKMEZ (Bielefeld/Troyes'in aksine)
    # B1'deki 4 odds-api satiri (aksanli, scheduled/settled) DOKUNULMAZ:
    # B1 FOOTBALL_DATA_COVERED'da oldugu icin backtest.load_league yalniz
    # 'finished' alir, yani o satirlar egitim evrenine hic girmez.
    ("B1B", "RAAL La Louvière", "RAAL La Louviere"),
]


def _rename_one(conn, league: str, eski: str,
                yeni: str) -> tuple[int, int, list[str]]:
    """Tek adi kanoniklestirir.

    (yeniden_adlandirilan, birlestirilen, katlamada_dolan_kolonlar) doner.

    matches UNIQUE(league, match_date, home_team, away_team) oldugundan
    yeniden adlandirma teorik olarak CAKISABILIR (ayni mac iki adla iki kez
    kaydedilmisse). O satirlar korumasiz UPDATE ile IntegrityError verirdi;
    burada db.merge_match_records ile hedefe katlanirlar — bagli oran/tahmin/
    kupon kayitlari korunur.
    """
    from . import db

    rows = conn.execute(
        """SELECT id, match_date, home_team, away_team FROM matches
           WHERE league=? AND (home_team=? OR away_team=?)""",
        (league, eski, eski)).fetchall()
    n_ad = n_cakisma = 0
    dolan: set[str] = set()
    for mid, tarih, ev, dep in rows:
        y_ev = yeni if ev == eski else ev
        y_dep = yeni if dep == eski else dep
        hedef = conn.execute(
            """SELECT id FROM matches
               WHERE league=? AND match_date=? AND home_team=? AND away_team=?
                     AND id != ?""",
            (league, tarih, y_ev, y_dep, mid)).fetchone()
        if hedef:
            dolan.update(db.merge_match_records(conn, hedef[0], mid))
            n_cakisma += 1
        else:
            conn.execute("UPDATE matches SET home_team=?, away_team=? WHERE id=?",
                         (y_ev, y_dep, mid))
            n_ad += 1
    return n_ad, n_cakisma, sorted(dolan)


def merge_team_names(conn, mappings=None, *, uygula: bool = False) -> list[dict]:
    """Bolunmus kimlikleri birlestirir. Her eslesme icin sonuc satiri doner.

    IDEMPOTENT: birlesmis bir veritabaninda ikinci kosum hicbir sey degistirmez
    (eski ad artik yok -> 0 satir). Iki tarafta (yerel + sunucu) ayri ayri
    kosulmak uzere tasarlandi.

    uygula=False (varsayilan) KURU KOSUM'dur: degisiklik gercekten uygulanip
    SAVEPOINT ile geri alinir, boylece raporlanan sayilar tahmin degil olcumdur.
    """
    mappings = SPLIT_IDENTITIES if mappings is None else mappings
    sonuc: list[dict] = []
    conn.execute("SAVEPOINT takim_birlestir")
    try:
        for league, eski, yeni in mappings:
            n_ad, n_cakisma, dolan = _rename_one(conn, league, eski, yeni)
            # dolan_kolon GORUNURLUK icindir: katlama, silinen satirin
            # olcumlerini hedefteki BOSLUKLARA tasir (db._merge_stat_backfill)
            # ve bu eskiden hicbir yere yazilmiyordu — kuru kosum "cakisan=1"
            # derken NE kazanildigini soylemiyordu. Operator migrasyonu bu
            # ciktiyla dogruluyor.
            sonuc.append({"lig": league, "eski": eski, "yeni": yeni,
                          "tasinan": n_ad, "cakisan": n_cakisma,
                          "dolan_kolon": dolan})
        if uygula:
            conn.execute("RELEASE takim_birlestir")
            conn.commit()
        else:
            conn.execute("ROLLBACK TO takim_birlestir")
            conn.execute("RELEASE takim_birlestir")
    except Exception:
        conn.execute("ROLLBACK TO takim_birlestir")
        conn.execute("RELEASE takim_birlestir")
        raise
    return sonuc


# ---- tarayici (gelecekteki bolunmeleri yakalamak icin) ---------------------

def _league_index(conn, league: str):
    """(sezonlar, oynadigi_rakipler, oynadigi_gunler) — yalniz ARSIV satirlari.

    KAYNAK SUZGECI SART (2026-08-24 olcumu). Sorgu eskiden yalnizca
    `ftr IS NOT NULL` diyordu; o, docstring'in soz verdigi "yalniz finished"
    icin bir VEKILDI ve vekil YANLISTI: canli (odds-api) satirlar sonuclanunca
    `status='settled'` + ftr dolu olur, yani fikstur YAZIMLARI da kimlik
    kumesine giriyordu. Iki ayri zarar olculdu:

      YANLIS POZITIF — terfi eden takimin fikstur yazimi ust ligde bir
      "kimlik" gibi gorunur ve feeder arsivindeki gercek yazimla eslesir
      (E0 'Coventry City' vs E0B 'Coventry', F1 'Le Mans FC' vs F1B
      'Le Mans'). Ikisinin de ARSIVDE 0 satiri var; sorun kimlik bolunmesi
      degil, kopru meselesidir ve onun araci `ad-denetimi`dir (temiz cikti).

      MASKELEME (daha agiri) — ayni fikstur yazimi feeder'daki adla BIREBIR
      ayniysa `ortak` (cipa) kumesine duser ve `set(s_ust) - ortak` /
      `set(s_alt) - ortak` cifti ARTIK HIC KURULAMAZ. Canli vaka: B1 arsivi
      'RAAL La Louviere' (aksansiz), B1B arsivi 'RAAL La Louvière'
      (aksanli), fikstur de aksanli. 21 Agustos Standard-RAAL maci
      SONUCLANINCA aksanli yazim B1'in kumesine girdi ve tarama, 21
      Agustos'ta GORDUGU bolunmeyi 24 Agustos'ta ARTIK GORMUYORDU. Yani
      teshis araci, tam da bolunme zarar vermeye basladiginda korlesiyordu.

    Bolunme ARSIV kimlikleri arasindadir (model o evrende egitilir;
    backtest.load_league zaten yalniz 'finished' satirlari havuzlar), yani
    dogru evren burasidir — `_known_history_teams`'in konvansiyonuyla da ayni.
    """
    sezon: defaultdict[str, defaultdict[str, int]] = defaultdict(lambda: defaultdict(int))
    rakip: defaultdict[str, set[str]] = defaultdict(set)
    gun: defaultdict[str, set[str]] = defaultdict(set)
    for s, tarih, ev, dep in conn.execute(
            """SELECT season, match_date, home_team, away_team FROM matches
               WHERE league=? AND status='finished' AND ftr IS NOT NULL""",
            (league,)):
        if not s:                       # sezon kodu yoksa tarihten turet
            yil, ay = int(tarih[:4]), int(tarih[5:7])
            b = yil if ay >= 7 else yil - 1
            s = f"{b % 100:02d}{(b + 1) % 100:02d}"
        for takim, rk in ((ev, dep), (dep, ev)):
            sezon[takim][s] += 1
            rakip[takim].add(rk)
            gun[takim].add(tarih[:10])
    return sezon, rakip, gun


def scan_split_candidates(conn, leagues=None) -> list[dict]:
    """Ayni kulubun iki adla kaydedilmis olabilecegi ciftleri listeler.

    ASLA kendiliginden birlestirmez — 'yakin ad' yanlis pozitif uretir
    (Sheffield Utd/Sheffield Wednesday, Racing Ferrol/Racing Santander,
    Reggiana/Reggina AYRI kuluplerdir). Iki KESIN ayirt edici uygulanir:
    birbiriyle oynamis ya da ayni gun sahaya cikmis adlar elenir — bir kulup
    kendiyle oynayamaz, ayni anda iki maca cikamaz.

    Kalan ciftler 'kesin' (aksan/buyuk-kucuk harf disinda ayni yazim) ve
    'aday' (bulanik benzerlik; INSAN KARARI gerekir) olarak isaretlenir.
    """
    if leagues is None:
        from .backtest import FEEDER_LEAGUE
        leagues = sorted(FEEDER_LEAGUE.values())
    bulgular: list[dict] = []
    for lg in leagues:
        sezon, rakip, gun = _league_index(conn, lg)
        adlar = sorted(sezon)
        for i in range(len(adlar)):
            for j in range(i + 1, len(adlar)):
                a, b = adlar[i], adlar[j]
                if b in rakip[a] or (gun[a] & gun[b]):
                    continue                      # KESIN ayri kulup
                if _fold(a) == _fold(b):
                    tur, oran = "kesin", 1.0
                else:
                    na, nb = _normalize(a), _normalize(b)
                    ta, tb = set(na.split()), set(nb.split())
                    oran = difflib.SequenceMatcher(None, na, nb).ratio()
                    if not (oran >= 0.70 or ta <= tb or tb <= ta):
                        continue
                    tur = "aday"
                bulgular.append({
                    "lig": lg, "tur": tur, "oran": round(oran, 2),
                    "adlar": (a, b),
                    "sezonlar": (dict(sezon[a]), dict(sezon[b])),
                    "bilinen": (a, b) in _BILINEN or (b, a) in _BILINEN,
                })
    return bulgular


# scan_split_candidates'in bildigimiz/karara baglanmis ciftleri: rapor
# gurultusunu azaltir (birlestirilmisler ve incelenip REDDEDILENLER).
_BILINEN = {(e, y) for _, e, y in SPLIT_IDENTITIES} | {
    # incelendi, AYRI kulup oldugu icin reddedildi (yeniden onerilirse kanit
    # iste): farkli sehir/kulup, sezonlarin ayrik olmasi tesadufidir
    ("Reggiana", "Reggina"),          # Reggio Emilia vs Reggio Calabria
    ("Adana Demirspor", "Adanaspor"),
    ("Adanaspor", "Vanspor FK"),
    ("Rizespor", "Ümraniyespor"),
    ("Samsunspor", "Sivasspor"),
    ("Samsunspor", "Vanspor FK"),
    ("FC Saarbrücken", "VfL Osnabruck"),
    ("Le Havre", "Le Mans"),
}


def scan_cross_league_candidates(conn) -> list[dict]:
    """Ust lig / feeder lig ARASINDA bolunmus kimlik adaylari.

    Ikinci bir bolunme sinifidir (2026-07-28 taramasinda bulundu; o turun 15
    adayi AYNI GUN birlestirildi, RAAL/B1B ise 2026-08-25'te — "HENUZ
    BIRLESTIRILMEDI" ifadesi uzun sure burada bayat kaldi, tarama bir SINIFI
    tarar, adaylarin durumunu DEGIL): backtest.load_league ust ligi ve feeder'ini TEK egitim
    cercevesine havuzlar, dolayisiyla ayni kulup iki ligde farkli yaziliyorsa
    rating yine bolunur — ustelik tam da feeder'in var olma sebebi olan
    inip/cikan takimlarda. Belirti, ortak kimlik ('cipa') sayisinin
    dusuklugudur: D1/D1B'de 2, digerlerinde 9-16.

    Ayirt edici yine KESIN testtir: ayni gun sahaya cikmis adlar elenir —
    yedek takimlari (Sociedad B, Villarreal II) ve tesadufen benzer adlari
    (Celta/Ceuta, Lecce/Lecco) bu test temizler.
    """
    from .backtest import FEEDER_LEAGUE

    bulgular: list[dict] = []
    for ust, alt in sorted(FEEDER_LEAGUE.items()):
        s_ust, _, g_ust = _league_index(conn, ust)
        s_alt, _, g_alt = _league_index(conn, alt)
        ortak = set(s_ust) & set(s_alt)
        for a in sorted(set(s_ust) - ortak):
            for b in sorted(set(s_alt) - ortak):
                if g_ust[a] & g_alt[b]:
                    continue                      # KESIN ayri kulup
                na, nb = _normalize(a), _normalize(b)
                ta, tb = set(na.split()), set(nb.split())
                oran = difflib.SequenceMatcher(None, na, nb).ratio()
                if _fold(a) == _fold(b):
                    tur, oran = "kesin", 1.0
                elif oran >= 0.78 or ta <= tb or tb <= ta:
                    tur = "aday"
                else:
                    continue
                bulgular.append({
                    "ust": ust, "alt": alt, "tur": tur, "oran": round(oran, 2),
                    "adlar": (a, b), "cipa": len(ortak),
                })
    return bulgular


def mojibake_onar(ad: str) -> str | None:
    """UTF-8 baytlari latin-1 okunmus adi duzeltir; degilse None.

    'PreuÃ\x9fen MÃ¼nster' -> 'Preußen Münster'. football_data_uk'nin kosulsuz
    latin-1 cozumunden kalan tek vakayi teshis etmek icin (kok neden o yolda
    duzeltildi; bu yardimci gecmis veriyi taramak icindir).
    """
    try:
        duzeltilmis = ad.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return None
    if duzeltilmis == ad:
        return None
    # gercek bir duzelme mi: mojibake'de kombinasyon disi 'Ã/Â' isaretleri olur
    if not any(c in ad for c in "ÃÂÅ"):
        return None
    return unicodedata.normalize("NFC", duzeltilmis)
