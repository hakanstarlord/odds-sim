"""The Odds API takim adlarini football-data.co.uk adlarina esler.

Odds API uzun resmi adlar kullanir ("Manchester United"), gecmis veri kisa adlar
("Man United"). Once bilinen eslemeler denenir, sonra normalize edilmis adlarla
bulanik eslestirme yapilir. Eslesmeyen adlar None doner (cagiran taraf raporlar).
"""

import difflib
import re
import unicodedata

# NFKD ayrisimi ile cozulemeyen harfler (Turkce noktasiz i dahil)
_CHAR_MAP = str.maketrans({"ı": "i", "ß": "ss", "ø": "o", "đ": "d",
                           "æ": "ae", "ð": "d", "þ": "th", "ł": "l"})


def _fold(name: str) -> str:
    """Aksanli/Turkce karakterleri ASCII'ye indirger: Başakşehir -> basaksehir."""
    name = name.lower().translate(_CHAR_MAP)
    name = unicodedata.normalize("NFKD", name)
    return "".join(ch for ch in name if not unicodedata.combining(ch))

# kaynak adi -> DB'deki gecmis-veri adi (bulanik eslestirmenin
# tutturamadiklari). Cogu odds-api -> football-data yonunde; T1/B1 gecmisi
# api-football adlariyla kurulu oldugundan orada yon football-data -> AF'dir
# (daily tarihsel tazeleme, 2026-07-24).
ALIASES = {
    # Ingiltere
    "Manchester United": "Man United",
    "Manchester City": "Man City",
    "Wolverhampton Wanderers": "Wolves",
    "Nottingham Forest": "Nott'm Forest",
    # Almanya
    "Borussia Monchengladbach": "M'gladbach",
    "Eintracht Frankfurt": "Ein Frankfurt",
    "FC Cologne": "FC Koln",
    "FC St. Pauli": "St Pauli",
    "1. FC Heidenheim": "Heidenheim",
    "1. FC Union Berlin": "Union Berlin",
    # Understat Bundesliga adlari (2026-09-05 D1 xG cift sinavi; 2021-2025
    # bes sezonda 27 ayrik ad olculdu, ucu koprulenemiyordu): Leipzig'in
    # 'RasenBallsport' yazimi hicbir yola uymaz (None), Hertha/Fuerth
    # difflib'e kaliyordu ('ue' -> 'u' normalize'da yok). Ayni kulubun
    # farkli yazimi -> ALIAS (Parma Calcio 1913 emsali).
    "RasenBallsport Leipzig": "RB Leipzig",
    "Greuther Fuerth": "Greuther Furth",
    # 'Hertha Berlin' asagida (bolunmus kimlik onarimi blogu) — hedefi
    # 2026-09-05'te 'Hertha BSC' -> 'Hertha' oldu, gerekce orada.
    # Ispanya
    "Atletico Madrid": "Ath Madrid",
    "Athletic Bilbao": "Ath Bilbao",
    "Celta Vigo": "Celta",
    "Espanyol": "Espanol",
    "Athletic Club": "Ath Bilbao",   # Understat adi
    # Italya
    # 2026-09-04: Understat 2026-27 sezonunda Parma'yi "Parma Calcio 1913"
    # yaziyor; '1913' ve 'Calcio' token'lari gurultu listesinde degil ->
    # subset kapali, difflib marji yetmiyor (olculdu: None; I1 iki mac
    # xG'siz kaldi). Ayni kulubun farkli yazimi -> ALIAS (Club Brugge KV emsali).
    "Parma Calcio 1913": "Parma",
    "Inter Milan": "Inter",
    "AC Milan": "Milan",
    # Fransa
    "Paris Saint Germain": "Paris SG",
    "AS Saint-Etienne": "St Etienne",
    "Saint-Etienne": "St Etienne",
    "Olympique Lyonnais": "Lyon",
    "Olympique Marseille": "Marseille",
    # api-football 2021/22 adi; 'stade' NOISE_TOKENS'ta oldugu icin
    # {brestois, 29} kaliyor ve tek-token 'Brest'e subset kapali (P0)
    "Stade Brestois 29": "Brest",
    # Turkiye (football-data adi -> api-football gecmis adi)
    "Buyuksehyr": "Başakşehir",
    # FD 2026-27'de Amed'i 'Amedspor' yaziyor; AF (T1 + T1B gecmisi) 'Amed'.
    # difflib r=0,67 ile katlamaz -> alias olmadan her FD tazelemesi IKINCI
    # bir kimlik acar. Olculdu (2026-08-24): 2026-08-16 Erzurumspor FK maci
    # defterde IKI 'finished' satir olarak duruyordu ve ikisi de
    # backtest.load_league egitim cercevesine giriyordu (Y-02 cift sayim);
    # tek maclik 'Amedspor' kimliginin ratingleri modelin UC degerleriydi
    # (attack +1,21 en yuksek / defense -4,72 en iyi) ve Takim Gucleri
    # sayfasi onu Super Lig'in 1 NUMARASI olarak ciziyordu.
    # Gecmis satirlar team_merge.SPLIT_IDENTITIES ile katlandi; bu alias
    # ILERIYE DONUK kapidir (o olmadan migrasyon bir sonraki daily'de
    # GERI BOZULUR — tests/test_team_merge.py::test_split_geri_bozulmaz).
    "Amedspor": "Amed",
    # odds-api adi -> AF gecmis adi (P0 duzeltmesi tek-token subset'i
    # kapatinca bu mesru eslesme aciga dustu — alias'la kalici kapatildi)
    "Istanbul Basaksehir": "Başakşehir",
    "Boluspor": "Bodrum FK",   # football-data 24-25'te Bodrum'u boyle yazar
    # Nesine -> olasi odds-api adi (sezon bulteni gelince dogrulanacak;
    # alias hedefi evrende yoksa devreye girmez, zararsizdir)
    "Başakşehir FK": "Istanbul Basaksehir",
    # Belcika (football-data adi -> api-football gecmis adi)
    "Oud-Heverlee Leuven": "OH Leuven",
    "Standard": "Standard Liege",
    "Waregem": "Zulte Waregem",
    # B1 2026-27 terfileri (2026-07-25 ikiz-fikstur vakasi: odds-api ayni
    # maci once Waasland-Beveren sonra SK Beveren adiyla IKI AYRI event
    # olarak yayinladi — ikiz kayit ayni gercek maca iki acik kupon acilmasina
    # izin verirdi. Kimlik, aktif odds olayi + api-football 2026-27 adi olan
    # SK Beveren'de birlestirildi; Lommel ayni riskin onlenmis ikizi: AF adi
    # Lommel United, DB kimligi odds-api'nin actigi Lommel SK):
    "Waasland-Beveren": "SK Beveren",
    "Lommel United": "Lommel SK",
    # B1B feeder yan etkisi (2026-08-09 ad-denetimi): 8 Agu B1B ingest'i
    # 'Club Brugge II'yi (U23 — AYRI takim, birlestirilmez) evrene ekleyince
    # fikstur adi 'Club Brugge' iki adaya ESIT difflib skoru verdi
    # (0.880/0.880, marj 0.000) ve O-11 kurali mesru eslesmeyi belirsize
    # dusurdu — 15 Agu 'Leuven - Club Brugge' tahminden dislandi (dogru
    # davranis, yanlis kalici durum). Alias ana takimi api-football gecmis
    # yazimina sabitler; 'Club Brugge II' exact-match'le kendine esler,
    # etkilenmez. FD 2627 acildiginda ingest'in ayni adi kanonige cevirmesi
    # de buna bagli (cevrilmezse feeder tazelemesi ikinci kimlik acardi).
    "Club Brugge": "Club Brugge KV",
    # P0 duzeltmesinin (tek-token subset kapatma) aciga dusurdugu mesru
    # eslesme (2026-07-26 sunucu taramasi — 6 ligde kirilan TEK cekirdek ad;
    # difflib 0.70 < 0.75 yetmiyordu):
    "Royal Antwerp": "Antwerp",
    # Nesine bulten yazimlari (2026-08-07 canli bulten olcumu — B1 sezon
    # acilisinda makas olcumu ayaklari hic fiyatlayamiyordu; ucu de P0
    # tek-token subset kapatmasinin bilinen sinifi, difflib esik alti).
    # 'Antwerp' girdisi ustteki "Royal Antwerp"->"Antwerp"in TERSI ve
    # BILEREK oyle: Nesine kisa ad yazar, odds-api FIKSTUR satiri uzun adla
    # durur (nesine.quote_open_legs fikstur adina esler). Dongu yok:
    # exact-match alias'tan once kazanir, alias hedefi evrende yoksa
    # devreye girmez (tarihsel evrende 'Antwerp' kendine exact esler).
    "KAA Gent": "Gent",
    "KRC Genk": "Genk",
    "Antwerp": "Royal Antwerp",
    # Ayni P0 yan etkisinin T1 ayagi (2026-07-27): T1 fiksturu odds-api'den
    # ILK KEZ o gun dustu ve sponsorlu/uzun adlar tarihsel (api-football)
    # adlara eslesemedi — 'Rizespor' ve 'Gaziantep FK' normalize'da TEK
    # token'a iner (fk gurultu), subset yolu kapali, difflib 0.696 ve 0.643
    # esik alti. Iki takim da lig sonu VARSAYILAN gucuyle derecelendi
    # (Rizespor'un gercek hucum reytingi +0.173, varsayilan -0.223; ev
    # olasiligi %63.9 -> %42.2 kayiyordu). Fallback-dislama gorevini yapti,
    # bozuk tahmin kupona girmedi.
    "Çaykur Rizespor": "Rizespor",
    "Gazişehir Gaziantep": "Gaziantep FK",
    # T1 2026-27 terfileri (2026-08-08 ad-denetimi uyarisi; odds-api fikstur
    # adi -> api-football T1B gecmis adi). Ikisi de T1B egitim havuzunda:
    # alias'la GERCEK maclarla derecelenirler, alias'siz lig sonu varsayilani
    # + fallback-dislama. 'Amed SK': 'sk' NOISE'ta yok + hedef tek token ->
    # P0 subset kapali, difflib 0.727 esik alti. 'Erzurum BB' (eski ad
    # BB Erzurumspor): AF gecmisi 'Erzurumspor FK' yazar, difflib 0.667.
    "Amed SK": "Amed",
    "Erzurum BB": "Erzurumspor FK",
    # Feeder ligler + aday ligler (football-data adi -> AF gecmis adi;
    # 2026-07-24 feeder tazelemesi dry-run'inda yakalanan kacaklar)
    "Bielefeld": "Arminia Bielefeld",
    "Braunschweig": "Eintracht Braunschweig",
    "Santander": "Racing Santander",
    "Sp Gijon": "Sporting Gijon",
    "Troyes": "Estac Troyes",
    "Sp Lisbon": "Sporting CP",
    "AEK": "AEK Athens FC",
    "Olympiakos": "Olympiakos Piraeus",
    "Aris": "Aris Thessalonikis",
    # Bolunmus kimlik onarimi (2026-07-28, team_merge.SPLIT_IDENTITIES).
    # Cogu varyant zaten _normalize/difflib ile cozulur (aksan farki, "1. FC"
    # oneki, "SSV" oneki); ALIAS yalnizca o iki yolun da YETMEDIGI ciftler
    # icin gerekir — asagidakiler olcuten dusuyordu:
    #   'Hertha Berlin' -> 'Hertha BSC': _normalize'da 'bsc' gurultu dusunce
    #     bilinen ad TEK token'a ('hertha') iner, subset yolu P0'dan kapali,
    #     difflib 0.63 < 0.75.
    #     >>> HEDEF 2026-09-05'te 'Hertha' OLDU (D1 xG cift sinavi): capraz
    #     birlestirme (CROSS_LEAGUE, 2026-07-28) feeder yazimini UST LIGIN
    #     yazimina ('Hertha') tasidi — sabit nokta orasi; 'Hertha BSC' artik
    #     hicbir evrende yok ve alias hedefi evrende bulunmayinca None
    #     donuyordu: Understat 'Hertha Berlin' 2021-22/2022-23'te 34+34 mac
    #     xG'siz kaldi (olculdu, %88,9 kapsam). Ayni ad AF'den gelse de
    #     dogru kimlige ('Hertha') iner. Bolunmus-kimlik tablosu
    #     (team_merge.SPLIT_IDENTITIES) acik ciftlerle calisir, etkilenmez.
    #   'Nuova Cosenza' -> 'Cosenza': bilinen ad yine tek token, difflib 0.70.
    "Hertha Berlin": "Hertha",
    "Nuova Cosenza": "Cosenza",
    # Ust lig / feeder ARASI birlestirme (2026-07-28, team_merge.CROSS_LEAGUE).
    # Digerleri _normalize ile kendiliginden cozulur; bu ikisinde fazladan
    # token NOISE_TOKENS'ta degil ('arminia', 'estac') ve hedef TEK token
    # oldugundan subset yolu P0'dan kapali — difflib 0.69/0.67 < 0.75.
    # ALIAS olmadan birlestirme bir sonraki daily alimida GERI BOZULURDU
    # (arastirma/capraz_lig_dogrula.py bunu olcer).
    "Arminia Bielefeld": "Bielefeld",
    "Estac Troyes": "Troyes",
}

# P0 (bagimsiz teknik inceleme, 2026-07-25): alias sozlugu exact anahtarla
# bakiyordu — AKSANLI varyant ("Atlético Madrid") sozlugu kacirip asagidaki
# bulanik yollara dusuyordu. Katlanmis-anahtar indeksi ayni aliaslari aksan
# bagimsiz yakalar.
_ALIASES_FOLDED = {_fold(k): v for k, v in ALIASES.items()}

# Normalizasyonda atilan kulup on/son ekleri
_NOISE_TOKENS = {
    "fc", "fk", "cf", "afc", "ac", "as", "ss", "ssc", "us", "rc", "rcd", "ud", "ca",
    "cd", "sc", "aj", "sco", "hsc", "losc", "ogc", "tsg", "vfb", "vfl", "fsv",
    "sv", "bsc", "1", "05", "04", "1899", "deportivo", "real", "stade", "olympique",
    "united", "city", "town", "hotspur", "albion", "wanderers", "rovers",
    "county", "and", "hove", "borussia", "bayer", "hellas",
}


def _normalize(name: str) -> str:
    tokens = re.sub(r"[^a-z0-9 ]", " ", _fold(name)).split()
    kept = [t for t in tokens if t not in _NOISE_TOKENS]
    return " ".join(kept) if kept else " ".join(tokens)


# Bulanik eslesme esikleri. FUZZY_MARGIN (O-11 skor-marj, 2026-07-31):
# difflib yolunda birinci-ikinci aday skor farki bu esikten kucukse eslesme
# BELIRSIZDIR ve None donulur — "belirsizlikte eslesmeme" ilkesinin
# (nesine benzersizlik sarti + subset coklu-aday ertelemesi) difflib'e
# genisletilmesi. Yakin yazimli iki tarihsel ad varken yalniz en iyisini
# almak yanlis kulubu SESSIZCE secebilirdi (yanlis rating dogrudan kupon
# akisina girerdi; None ise gorunur fallback + kapi dislamasi — "eksik
# olcum yanlis olcumden iyidir"). Esik kalibrasyonu:
# arastirma/o11_marj_kalibrasyon.py — ALIASES anahtarlari (gercek
# saglayici yazimlari) uzerinden dogru-cozumlerin marj dagilimi olculdu.
FUZZY_CUTOFF = 0.75
FUZZY_MARGIN = 0.05
# Belirsizlik gerekcesinin on-eki — tuketiciler (predict.print_name_audit,
# canonical_name, kalibrasyon betigi) bu sabitle ayirt eder; serbest metin
# yeniden yazilirsa sozlesme kopmasin
BELIRSIZ_ONEKI = "belirsiz"


def normalize_key(name: str) -> str:
    """`_normalize`'in PUBLIC yuzu — ad evreninin normalize anahtari.

    Neden var: map_name_explain'in 'normalize' dali `{_normalize(t): t}`
    sozlugu kurar, yani AYNI anahtara inen iki bilinen ad varsa biri
    SESSIZCE kaybolur ve o dal difflib'den ONCE dondugu icin O-11 marj
    kurali bu sinifi hicbir evren buyuklugunde goremez. Gercek ornek (E0):
    'Man City' ve 'Man United' — 'city' ve 'united' ikisi de _NOISE_TOKENS'ta
    oldugu icin ikisi de 'man'e iner.

    twin.norm_collisions bu fonksiyonla cakisma kumesini kurup o dali
    KENDI tarafinda reddeder. `_normalize`'in KENDISI degistirilmedi:
    norm_known'i dict yerine dict[str, list] yapmak settle/predict/ingest/
    xg yollarinin hepsini etkiler ve uretim etkisi OLCULMEDI — ayri karar.
    """
    return _normalize(name)


def map_name_explain(odds_api_name: str,
                     known_teams: list[str]) -> tuple[str | None, str]:
    """map_name + karar gerekcesi (O-11 karantina gorunurlugu).

    None'un 'aday yok' mu yoksa 'belirsiz: iki yakin aday' mi oldugunu
    ayirt eder — belirsizlik audit ciktisinda gorunur olmali ki alias is
    akisi tetiklensin (yeni takimsa alias EKLENMEZ, ayni takimin farkli
    yazimiysa ALIASES'a alinir)."""
    if odds_api_name in known_teams:
        return odds_api_name, "exact"
    alias = ALIASES.get(odds_api_name) or _ALIASES_FOLDED.get(_fold(odds_api_name))
    if alias and alias in known_teams:
        return alias, "alias"

    norm_known = {_normalize(t): t for t in known_teams}
    # ALIAS HEDEFI EVRENDE YOKSA (2026-09-05): hedefin normalize karsiligi
    # aranir — tek hop, YALNIZ exact-norm (subset/difflib yok, yani yalniz
    # ayni kulubun gurultu-token farkli yazimi tutar). Gerekce: ayni alias
    # anahtari iki evrende iki hedefe cikabiliyor — 'Hertha Berlin' AF/D1B
    # evreninde 'Hertha BSC', FD/Understat evreninde 'Hertha' (capraz
    # birlestirme sonrasi sabit nokta). Tek hedefle biri kaciniliyordu:
    # Understat 2021-23'te 68 mac xG'siz kaldi (%88,9 kapsam, olculdu).
    # Sozluk tipi ve mevcut alias'larin davranisi degismedi; bu dal ancak
    # eskiden None'a dusen (ya da alt yollara sarkan) durumlarda konusur.
    if alias:
        hedef = norm_known.get(_normalize(alias))
        if hedef is not None:
            return hedef, "alias"   # ayni sozluk: gerekce vokabuleri sabit
    norm = _normalize(odds_api_name)
    if norm in norm_known:
        return norm_known[norm], "normalize"

    # token altkumesi: bilinen adin tum kelimeleri odds adinin icinde geciyorsa
    # esle. TEK-token bilinen adlar bilerek DISLANIR (P0, 2026-07-25):
    # 'Real Madrid' normalize'da 'madrid'e iner ve 'Atlético Madrid'in
    # {atletico, madrid} kumesine altkume cikardi — sehir adi tasiyan her
    # yanlis takima eslerdi. Tek-token bilinenler icin exact-norm (ustte)
    # ve difflib (altta, 0.75) yollari acik kalir. Ayni uzunlukta birden
    # cok aday varsa uydurmak yerine difflib'e birakilir.
    odds_tokens = set(norm.split())
    subsets = [(len(k.split()), k) for k in norm_known
               if len(k.split()) >= 2 and set(k.split()) <= odds_tokens]
    if subsets:
        en_uzun = max(subsets)[0]
        adaylar = [k for n, k in subsets if n == en_uzun]
        if len(adaylar) == 1:
            return norm_known[adaylar[0]], "subset"

    close = difflib.get_close_matches(norm, list(norm_known), n=2,
                                      cutoff=FUZZY_CUTOFF)
    if not close:
        return None, "eslesme yok"
    if len(close) == 2:
        # get_close_matches skoru SequenceMatcher(None, aday, hedef)
        # yonuyle hesaplar — marj ayni yonle olculur
        s1 = difflib.SequenceMatcher(None, close[0], norm).ratio()
        s2 = difflib.SequenceMatcher(None, close[1], norm).ratio()
        if s1 - s2 < FUZZY_MARGIN:
            return None, (f"{BELIRSIZ_ONEKI}: '{norm_known[close[0]]}' "
                          f"{s1:.3f} / '{norm_known[close[1]]}' {s2:.3f} — "
                          f"marj {s1 - s2:.3f} < {FUZZY_MARGIN}")
    return norm_known[close[0]], "difflib"


def map_name(odds_api_name: str, known_teams: list[str]) -> str | None:
    """Odds API adini known_teams (DB'deki gecmis veri adlari) icinden eslestirir."""
    return map_name_explain(odds_api_name, known_teams)[0]


def canonical_name(name: str, known: list[str]) -> str:
    """Kaynak adini bilinen gecmis-veri evrenine cevirir; eslesmezse AYNEN doner.

    Ingest yollarinin ORTAK kanoniklestirmesi. Eskiden yalniz
    football_data_uk.store_season'da vardi; api_football.fetch_season adi HAM
    yaziyordu ve ayni kulup iki kimlige bolunuyordu (2026-07-28: D1B'de 8,
    I1B'de 2 vaka — bkz. team_merge). Eslesmeyen ad YENI takimdir (terfi) ve
    oldugu gibi girer; uydurma eslesme yapilmaz.

    ALIAS on-cevirisi map_name'den ONCE uygulanir: 'Boluspor' hem gercek bir
    T1B takimi hem Bodrum FK'nin football-data adidir — map_name'in exact-match
    kisayolu feeder adina yapisip alias'i atlardi. Cevirinin hedefi evrende
    yoksa ad degismez (gercek Boluspor etkilenmez).
    """
    name = name.strip()
    alias = ALIASES.get(name)
    kaynak = alias if (alias and alias in known) else name
    sonuc, neden = map_name_explain(kaynak, known)
    if sonuc is None and neden.startswith(BELIRSIZ_ONEKI):
        # O-11 karantina gorunurlugu, INGEST ayagi: belirsiz ad YENI kimlik
        # olarak girer (yanlis birlesme geri alinamaz, bolunme onarilabilir —
        # bilincli yon) ama bu SESSIZ olmamali: ad evrene bir kez girince
        # sonraki denetimler ona 'exact' der ve iz kaybolur. Uyari daily
        # ciktisiyla data/daily.log'a duser; duz 'eslesme yok' (terfi eden
        # takim) normaldir, uyari BASILMAZ.
        print(f"  UYARI takim-adi karantinasi (ingest): {name!r} yeni kimlik "
              f"olarak giriyor — {neden}. Ayni takimin farkli yazimiysa "
              "teams.ALIASES'a ekleyin.")
    return sonuc or kaynak


# ---- grafik icin kisa etiket (2026-07-27) ----------------------------------
# Guc haritasinda 16 takimin TAM adi cakisiyordu (olculdu: 2 cift ust uste).
# Referans ekran 3 harfli resmi kodlar kullaniyor (STVV/CLU/GENK) ama bizde
# o kodlarin kaynagi YOK ve ilk-3-harf CAKISIR (Manchester City / United ->
# ikisi de "MAN"). Bu yuzden kod UYDURULMAZ: ekrandaki adlardan deterministik
# olarak turetilir ve GOSTERILEN KUME ICINDE benzersizlestirilir; tam ad
# tooltip'te durur (DESIGN.md §8.7 "gerekirse hover'da tam takim adi").

_LABEL_SPLIT = re.compile(r"[^0-9A-Za-zÇĞİÖŞÜçğıöşü]+")


def _label_tokens(name: str) -> list[str]:
    return [w for w in _LABEL_SPLIT.split(str(name)) if w]


def _label_at(name: str, level: int, max_len: int) -> str:
    """Tek adin `level` derinligindeki etiketi (level buyudukce uzar)."""
    toks = _label_tokens(name)
    if not toks:
        return str(name)[:max_len].upper() or "?"
    if len(toks) == 1:
        return toks[0][:min(max(2, 2 + level), max_len)].upper()
    if level == 0:
        bas = "".join(t[0] for t in toks)
        return (bas if len(bas) >= 2 else toks[0][:2])[:max_len].upper()
    # uzatma: ilk kelimeden fazladan harf + diger kelimelerin bas harfleri
    n_first = min(1 + level, len(toks[0]))
    return (toks[0][:n_first] + "".join(t[0] for t in toks[1:]))[:max_len].upper()


def short_labels(names, max_len: int = 6) -> dict[str, str]:
    """{tam ad: kisa etiket} — verilen kume icinde CAKISMASIZ.

    Cakisan adlar birlikte uzatilir (Genk/Gent -> GENK/GENT). Uzatma
    yetmezse son care olarak sira numarasi eklenir; sessizce ayni etiket
    DONMEZ — yanlis kimlik gostermek gostermemekten kotudur.
    """
    uniq = list(dict.fromkeys(str(n) for n in names))
    if not uniq:
        return {}
    level = dict.fromkeys(uniq, 0)
    for _ in range(max_len + 4):
        lab = {n: _label_at(n, level[n], max_len) for n in uniq}
        gruplar: dict[str, list[str]] = {}
        for n, lb in lab.items():
            gruplar.setdefault(lb, []).append(n)
        cakisan = [g for g in gruplar.values() if len(g) > 1]
        if not cakisan:
            return lab
        for grup in cakisan:
            for n in grup:
                level[n] += 1
    # son care: hala benzersiz degilse ayirt edici numara
    lab = {n: _label_at(n, level[n], max_len) for n in uniq}
    sayac: dict[str, int] = {}
    for n in uniq:
        lb = lab[n]
        sayac[lb] = sayac.get(lb, 0) + 1
        if sayac[lb] > 1:
            lab[n] = f"{lb[:max_len - 1]}{sayac[lb]}"
    return lab
