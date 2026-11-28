"""football-data.co.uk'dan gecmis mac sonuclari ve tarihsel oranlari indirir.

FIYAT SERHI (olculdu 2026-08-18): ANA lig dosyalarindan ODDS_COLUMNS'un
okudugu kolonlar (B365H/PSH/AvgH) C EKSIZDIR, yani PRE-CLOSING; deftere
yine de fetched_at='closing' ile yazilir cunku o dize bir BOLUM
ANAHTARIDIR. GERCEK kapanis yalniz EK-LIG dosyalarindadir
(EXTRA_COLUMN_MAP: PSCH/B365CH/AvgCH). Ayrinti ext_odds.py docstring'inde.
2026-09-06'DAN BERI 1X2 KAPANIS DA OKUNUR (CLOSING_1X2_COLUMNS): ana lig
dosyalarinin C'li seti `c` SONEKLI buro anahtarlariyla (b365c/maxc/avgc/
pinnaclec) ayni 'closing' bolumune yazilir — erken (C'siz) ile kapanis
(C'li) ayni macta yan yana durur ve anahtar adindan ayirt edilir.

CSV format referansi: https://www.football-data.co.uk/notes.txt
URL sablonu: https://www.football-data.co.uk/mmz4281/{sezon}/{lig}.csv  (sezon: 2526 gibi)
"""

import csv
import io
from datetime import date, datetime, timezone

import pandas as pd
import requests

from . import http_client
from . import ingest_validation
from . import zaman

BASE_URL = "https://www.football-data.co.uk/mmz4281/{season}/{league}.csv"
# 2026-09-08: `www.` vhost'u UC GUN boyunca 503 dondurdu (nginx "The page is
# temporarily unavailable", `x-ws-origin: available`, `retry-after: 246`, 5/5
# deterministik) — AYNI IP'de (217.160.0.246) `www`suz apex ayni Apache'den
# 200 verdi ve dosya guncelydi. Ayna oran kolonlarini SILER, yani www duserken
# dogrudan aynaya dusmek SESSIZ bir veri kaybidir; apex ARADA denenir.
# Apex'in Apache'si www ile AYNI davranir (olculdu: olmayan kod SP3/I3 -> 300
# Multiple Choices, ZZ9 -> 404), yani 2026-08-15'in E0->EC sinifi yeni bir risk
# EKLEMEZ ve `_div_dogrula` orada da AYNI sekilde baglar.
APEX_URL = "https://football-data.co.uk/mmz4281/{season}/{league}.csv"
# TEK YAMA NOKTASI: sirali deneme listesi. Arastirma betikleri (ornegin
# arastirma/fd_kapanis_dolum.py) kendi kaynagini secmek icin BU demeti
# degistirir — konak eklendiginde betigin yamasi kendiliginden kapsar.
# Eskiden yamalanan sey `BASE_URL`di ve ikinci bir konak sabiti eklemek onu
# sessizce delerdi (arsivi isteyen betik CANLI apex'ten indirirdi).
SEASON_URLS = (BASE_URL, APEX_URL)

# football-data.co.uk Turkiye'den DNS seviyesinde engelli olabildigi icin GitHub'daki
# resmi ayna (datasets/football-datasets) yedek kaynak olarak kullanilir.
# Not: ayna CSV'lerinde oran kolonlari yoktur, sadece sonuc + mac istatistikleri bulunur.
MIRROR_URL = ("https://raw.githubusercontent.com/datasets/football-datasets/main/"
              "datasets/{folder}/season-{season}.csv")
MIRROR_FOLDERS = {
    "E0": "premier-league",
    "D1": "bundesliga",
    "SP1": "la-liga",
    "I1": "serie-a",
    "F1": "ligue-1",
}

# Feeder liglerimizin football-data.co.uk kodlari: bizim kod -> site kodu.
# T1B (TFF 1. Lig) sitede YOK — kaynagi api-football (2022-24 kisiti),
# guncel sezonu kapatilamaz (bilinen sinir; 2026-07-24 feeder tazelemesi).
FD_CODES = {"E0B": "E1", "D1B": "D2", "SP1B": "SP2", "I1B": "I2", "F1B": "F2"}


def _http_durum(e: requests.HTTPError) -> str:
    """HTTPError'un durum kodu; yanit YOKSA da basilabilir bir metin.

    `HTTPError.response` tipce `Response | None`dir ve kod bunu dogrudan
    `e.response.status_code` diye okuyordu. Vaka DAR (raise_for_status
    yaniti her zaman baglar) ama sonucu AGIR: burasi bir HATA YOLUDUR ve
    None gelirse yakalanan ag hatasi, aciklayici mesaj yerine
    AttributeError traceback'ine donusup cmd_daily'i oldururdu — 533.
    satirdaki yorumun 2026-08-01'de kapattigi sinifin ta kendisi.

    CI'DA YAKALANDI, YERELDE YAKALANAMAZDI: kilit requests==2.34.2 py.typed
    tasir (tipler gercek), yerel ortamda 2.32.3 vardi ve mypy `requests`i
    Any goruyordu. Ders: "yerelde mypy yesil" ancak ortam KILITLE ayni
    oldugunda kanittir.
    """
    return str(e.response.status_code) if e.response is not None else "yanitsiz"


def _site_yanit(urls: tuple[str, ...], timeout: int) -> requests.Response:
    """Ana kaynagi SIRAYLA dener; ilk basarili yanit doner.

    Hepsi duserse SON hata yeniden firlatilir — yani aynasi olmayan ligde
    gunluge sitenin KENDI durumu basilir (2026-09-08'de gorulen tuzagin
    tersi: aynali liglerde basilan "404" aynanin durumuydu, sitenin degil).

    Yalnizca TASIMA hatasi (RequestException) siradaki konaga gecirir; govde
    dogrulamasi (ingest_validation) BILEREK cagirana birakildi — bozuk ya da
    asiri buyuk govde KARANTINA konusudur, baska konakta yeniden denenecek
    bir sey degil.

    Ayni URL iki kez verilirse (arastirma betigi listeyi tek kaynaga
    indirdiginde olur) BIR kez denenir.
    """
    son: requests.RequestException | None = None
    for url in dict.fromkeys(urls):
        try:
            resp = http_client.get(
                url, timeout=timeout,
                max_response_bytes=ingest_validation.MAX_RESPONSE_BYTES)
            resp.raise_for_status()
            return resp
        except requests.RequestException as e:
            son = e
    if son is None:                       # cagiran bos demet vermez
        raise RuntimeError("football-data konak listesi bos")
    raise son


def is_supported(league: str) -> bool:
    """football-data.co.uk'dan indirilebilir mi (ust lig, feeder veya ek-lig)."""
    return league in LEAGUES or league in FD_CODES or league in EXTRA_LEAGUES


# Desteklenen lig kodlari (football-data.co.uk kodlari)
LEAGUES = {
    "E0": "Ingiltere Premier Lig",
    "D1": "Almanya Bundesliga",
    "SP1": "Ispanya La Liga",
    "I1": "Italya Serie A",
    "F1": "Fransa Ligue 1",
    "N1": "Hollanda Eredivisie",
    "P1": "Portekiz Primeira Liga",
    "B1": "Belcika Pro Lig",
    "T1": "Turkiye Super Lig",
    "G1": "Yunanistan Super Lig",
}

# CSV'deki 1X2 oran kolonlari -> (bookmaker adi, sonuc)
ODDS_COLUMNS = {
    "B365H": ("bet365", "H"), "B365D": ("bet365", "D"), "B365A": ("bet365", "A"),
    "PSH": ("pinnacle", "H"), "PSD": ("pinnacle", "D"), "PSA": ("pinnacle", "A"),
    "AvgH": ("avg", "H"), "AvgD": ("avg", "D"), "AvgA": ("avg", "A"),
}

# ALT/UST KAPANIS ORANLARI (2026-08-24, Hakan karari) --------------------
#
# NEDEN EKLENDI: totals kanit boru hatti OLMUSTU ve kimse fark etmemisti.
# Kanonik defterdeki totals kaniti xgabora'dan (`ext_odds.py`) gelir; o depo
# O TARIHTE OLUYDU (son veri commit'i 2025-06-27; 2026-09-05'te yeniden
# guncellendi — olculdu 2026-09-07, serh ext_odds.py'de. Bu, asagidaki karari
# DEGISTIRMEZ: ileriye donuk kanit icin dogru kaynak FD'nin kendi C'li
# kolonudur, ucuncu partinin yeniden paketlemesi degil).
# ODDS_COLUMNS ise YALNIZ 1X2 okur.
# Olculdu (2026-08-24, canli defter): 2026-27 sezonunda totals kapanis orani
# SP1 0 / I1 0 / B1 0 — yani MODEL-05'in (sezon sonu TOTALS_VALUE_LEAGUES
# yeniden onayi) dayanacagi YENI kanit UC LIGDE DE birikmiyordu. Sorun veri
# yoklugu DEGILDI: her gun indirdigimiz dosya 113 kolon tasiyor ve bunlar
# icinde. Yani kanit elimizdeydi, okunmuyordu.
#
# NEDEN C'Li (GERCEK KAPANIS): 1X2 tarafi tarihsel olarak C EKSIZ kolonlari
# okur (modul docstring'indeki FIYAT SERHI) ve `fetched_at='closing'` etiketi
# orada YANLISTIR — deger pre-closing'tir. Yeni bir eksen acarken ayni hatayi
# TEKRARLAMAK icin sebep yok; totals GERCEK kapanistan okunur.
#
# PROVENANS VERIDE GORUNUR, YALNIZ PROZADA DEGIL: bu satirlarin buro
# anahtarlari `c` SONEKLIDIR (`b365c`/`maxc`/`avgc`). Boylece ayni
# `fetched_at='closing'` bolumu altinda "pre-closing 1X2" ile "gercek
# kapanis totals" BIRBIRINDEN AYIRT EDILEBILIR ve hicbir tuketici ikisini
# sessizce karistiramaz. Defterin bu satirlarla yeniden uretilip
# uretilmeyecegi AYRI ve acik bir karardir (bugunku durus: hayir).
#
# >>> DUZELTME (2026-09-07): burada eskiden "yeni anahtarlar oldugu icin
# mevcut hicbir sorgu (roi.py `bookmaker='max'` vb.) bunlari KENDILIGINDEN
# tuketmez — kanonik defterin bilesimi DEGISMEZ" yaziyordu. YANLISTI:
# roi._load_closing bolumun TAMAMINI yukluyor ve `_bets_for_match` en iyi
# fiyati tum burolar arasinda max() ile aliyordu; anahtarin YENI olmasi onu
# disarida tutmaz. "Bugunku durus: hayir" artik BEYAN degil KOD:
# roi.KAPANIS_BUROLARI + `_load_closing` suzgeci (testle kilitli). Ayrimin
# veride gorunur olmasi gerekli sarttir, YETERLI degil — tuketicinin de
# ayrimi UYGULAMASI gerekir.
#
# PINNACLE YOK: dosyalarda totals icin Pinnacle kolonu bulunmuyor
# (yalniz B365/Max/Avg/BFE). BFE (Betfair Exchange) BILEREK alinmadi —
# borsa fiyati komisyon yapisi yuzunden buro fiyatiyla ayni eksende degil
# ve 1X2 setinde de yok.
TOTALS_CLOSING_COLUMNS = {
    "B365C>2.5": ("b365c", "over2.5"), "B365C<2.5": ("b365c", "under2.5"),
    "MaxC>2.5": ("maxc", "over2.5"), "MaxC<2.5": ("maxc", "under2.5"),
    "AvgC>2.5": ("avgc", "over2.5"), "AvgC<2.5": ("avgc", "under2.5"),
}

# 1X2 KAPANIS ORANLARI (2026-09-06, Hakan: "acilis ve kapanis oranlarini
# kaydedip arsiv olusturalim"). Totals kapanisiyla AYNI kalip: C'li set,
# `c` sonekli buro anahtarlari, ayni 'closing' bolumu — erken (C'siz
# ODDS_COLUMNS: avg/bet365/pinnacle) ile kapanis (avgc/b365c/maxc/pinnaclec)
# ayni macta yan yana ve anahtar adindan ayirt edilebilir. Tuketici:
# benzer_oran 'kapanis' havuzu + hareket (erken -> kapanis) — PANEL
# BILGISI. Karar akisi bu anahtarlari IKI AYRI mekanizmayla gormez ve
# ikisini karistirmamak onemli: value/kupon kendi sorgularinda
# `fetched_at != 'closing'` suzer (value.py, coupon.py — yani BOLUMUN
# TAMAMINI atlar, anahtar adina hic bakmaz); roi ise ayni bolumu okudugu
# icin ACIK anahtar suzgeci tasir (roi.KAPANIS_BUROLARI). 2026-09-07'den once
# burada "roi/value/kupon KENDILIGINDEN tuketmez" yaziyordu; value/kupon
# yarisi dogruydu, ROI yarisi YANLISTI (olcum roi.py'de).
# Kapsam: ana lig dosyalarinda 2019-20'den beri.
CLOSING_1X2_COLUMNS = {
    "B365CH": ("b365c", "H"), "B365CD": ("b365c", "D"), "B365CA": ("b365c", "A"),
    "MaxCH": ("maxc", "H"), "MaxCD": ("maxc", "D"), "MaxCA": ("maxc", "A"),
    "AvgCH": ("avgc", "H"), "AvgCD": ("avgc", "D"), "AvgCA": ("avgc", "A"),
}
# Pinnacle kapanisi AYRI grup: 2026-27 dosyalarinda PSH gibi PSCH de YOK
# (2026-08-24 olcumu, saglayici kaldirdi); ayni gruba konsa 'kismen eksik'
# uyarisi her daily'de lig basina bir satir daha basardi. Tumden eksik grup
# sessiz kalir; eski sezon dosyalarinda (2019-20 .. 2025-26) okunur.
CLOSING_1X2_PINNACLE_COLUMNS = {
    "PSCH": ("pinnaclec", "H"), "PSCD": ("pinnaclec", "D"), "PSCA": ("pinnaclec", "A"),
}
# C'SIZ (PRE-CLOSING) AILE — ADIM 0, 2026-09-07 -------------------------
# On-kayit: raporlar/fd_on_kapanis_kolonlari_onkayit_2026-09-07.md
#
# NEDEN: kanonik defterin PRE-CLOSING serisini yazan tek yol
# ext_odds.import_odds'tur ve kapsami 2025-06-01'de biter (xgabora). Sonuc:
# roi._bets_for_match totals'ta `bet365` tam setini sart kostugu icin
# 2025-26'dan itibaren totals bahsi YAPISAL olarak uretilemiyordu. Bosluk
# VERI boslugu DEGIL, PARSER boslugu: her gun indirdigimiz dosya bu kolonlari
# ZATEN tasiyor — olculdu (2026-09-07, ingest enstantanesinden, kaynaga YENI
# istek atilmadan): 2026-27 dosyasinda MaxH/MaxD/MaxA + Max>2.5/Max<2.5 +
# Avg>2.5/Avg<2.5 yedisi de VAR. 2026-08-18 altin standardi bu kolonlarin
# xgabora'nin degerleriyle AYNI oldugunu olcmustu (MaxHome<->MaxH %100).
#
# ADLAR NEDEN YENI (`*fd`): mevcut `max`/`bet365` adlari KULLANILAMAZ.
# `bet365` bugun ZATEN iki yaziciyi paylasiyor (ext_odds -> FD Avg;
# buradaki ODDS_COLUMNS -> gercek B365) ve donem sinirinda anlam
# degistiriyor — ayni hucrede `bet365` ile `avg` <=2025-06-01'de %76,
# sonrasinda %6 birebir esit (olculdu). Ayni hatayi `max`ta tekrarlamak
# dikisi mac seviyesine indirirdi. `c` soneki kurali BOZULMAZ: hicbiri
# `c` ile bitmez.
#
# 1X2'de yalnizca Max ailesi eksikti: Avg*/B365* zaten ODDS_COLUMNS'ta.
PRECLOSING_1X2_COLUMNS = {
    "MaxH": ("maxfd", "H"), "MaxD": ("maxfd", "D"), "MaxA": ("maxfd", "A"),
}
# Totals'ta C'siz ailenin TAMAMI eksikti (TOTALS_CLOSING_COLUMNS yalniz C'li).
PRECLOSING_TOTALS_COLUMNS = {
    "Max>2.5": ("maxfd", "over2.5"), "Max<2.5": ("maxfd", "under2.5"),
    "Avg>2.5": ("avgfd", "over2.5"), "Avg<2.5": ("avgfd", "under2.5"),
    "B365>2.5": ("b365fd", "over2.5"), "B365<2.5": ("b365fd", "under2.5"),
}
# KARAR AKISINA KAPALI: roi.BEKLEYEN_BUROLAR bu anahtarlari `_load_closing`'de
# DISLAR. Suzulmeselerdi `_bets_for_match`in max()'i defterin fiyat evrenini
# K1 karari alinmadan genisletirdi — 2026-09-07'de kapatilan hatanin ayni
# sinifi. value/kupon zaten `fetched_at != 'closing'` suzer.
ORAN_GRUPLARI = (("1x2", ODDS_COLUMNS), ("totals", TOTALS_CLOSING_COLUMNS),
                 ("1x2", CLOSING_1X2_COLUMNS),
                 ("1x2", CLOSING_1X2_PINNACLE_COLUMNS),
                 ("1x2", PRECLOSING_1X2_COLUMNS),
                 ("totals", PRECLOSING_TOTALS_COLUMNS))


# --------------------------------------------------------------------------
# EK-LIG DOSYALARI (yol haritasi 7 — Iskandinav kanit zinciri)
#
# football-data.co.uk ana lig disindaki ligleri AYRI bir semada yayinlar:
# tek dosya = TUM sezonlar + o ulkenin ligleri (mmz4281'in
# sezon-basina-dosya duzeninden farkli), kolonlar Country/League/Season/
# Date/Time/Home/Away/HG/AG/Res + YALNIZ kapanis oranlari.
#
# OLCULMUS (2026-08-12, sunucudan): dort dosya da HTTP 200, 2012'den beri
# dolu, onceki gunun macina kadar guncel. Satir sayilari DNK 2.968 /
# SWE 3.511 / NOR 3.511 / FIN 2.658.
#
# UC ONEMLI FARK — sessizce gecilirse yanlis veri uretir:
#   (1) SEZON BICIMI LIGE GORE DEGISIR. Danimarka Superliga AVRUPA
#       takvimindedir ('2025/2026'), Isvec/Norvec/Finlandiya TAKVIM YILI
#       kullanir ('2026'). "Iskandinav = Ocak-Aralik" varsayimi Danimarka
#       icin YANLISTIR.
#   (2) Country/League/Sezon hucrelerinde SONDA BOSLUK olan satirlar var
#       ('Superliga ' 1.050 satir, 'Denmark ', 'Allsvenskan ',
#       'Veikkausliiga ', 'Finland ') — strip edilmezse ayni lig iki koda
#       bolunur ve kapsamin ucte biri kaybolur.
#   (3) Bu dosyalarda ACILIS orani YOKTUR, yalniz kapanis (PSC/MaxC/AvgC/
#       BFEC/B365C) vardir. Ana dosyalar (mmz4281) ise IKISINI de tasir ve
#       ODDS_COLUMNS ACILIS kolonlarini (B365H/PSH/AvgH) okuyup deftere
#       fetched_at='closing' ile yazar. Yani bu iki yolun 'closing'
#       kayitlari AYNI SEY DEGILDIR; ek-lig oranlari GERCEK kapanistir ve
#       kapanis fiyati daha keskindir. Lig kapisi karsilastirmasinda bu bir
#       KONFAUNDDUR (Iskandinav ligleri aleyhine muhafazakar yonde) ve
#       raporda acikca yazilmalidir. Ana yolun etiketi BILEREK
#       degistirilmedi: tum backtest tabani ona dayali.
EXTRA_URL = "https://www.football-data.co.uk/new/{file}.csv"
EXTRA_APEX_URL = "https://football-data.co.uk/new/{file}.csv"   # bkz. APEX_URL
EXTRA_URLS = (EXTRA_URL, EXTRA_APEX_URL)

# bizim kod -> (dosya, dosyadaki League degeri)
EXTRA_LEAGUES = {
    "DK1": ("DNK", "Superliga"),
    "SE1": ("SWE", "Allsvenskan"),
    "NO1": ("NOR", "Eliteserien"),
    "FI1": ("FIN", "Veikkausliiga"),
    # CN1 2026-08-29 (yeni lig arastirmasi + Hakan "kapi sinavini kos"):
    # CHN.csv olculdu — 2.997 mac, 2014-2026 takvim yili, Iskandinav
    # semasiyla birebir; sonda-bosluk yok, BOM var (utf-8-sig yer).
    # DIKKAT: PSC 2026'da TUMDEN bos (B365C/MaxC/AvgC dolu) — Pinnacle
    # Cin'den cekilmis. Iskandinav gibi YALNIZ olcum/kapi-sinavi yolu;
    # uretim akisina girisi Y-09 GECER karari ister.
    "CN1": ("CHN", "Super League"),
}

# Ek-lig kolonlari standart adlara cevrilir ki _gecerli_satirlar ve
# store_season DEGISMEDEN calissin (ikisi de dogrulanmis, testli yollar).
EXTRA_COLUMN_MAP = {
    "Home": "HomeTeam", "Away": "AwayTeam",
    "HG": "FTHG", "AG": "FTAG", "Res": "FTR",
    "PSCH": "PSH", "PSCD": "PSD", "PSCA": "PSA",
    "AvgCH": "AvgH", "AvgCD": "AvgD", "AvgCA": "AvgA",
    "B365CH": "B365H", "B365CD": "B365D", "B365CA": "B365A",
}
EXTRA_REQUIRED = ["Country", "League", "Season", "Date", "Home", "Away",
                  "HG", "AG", "Res"]


def is_extra(league: str) -> bool:
    return league in EXTRA_LEAGUES


def extra_season_code(raw: str) -> str | None:
    """Dosyadaki sezon hucresini defter koduna cevirir.

    '2025/2026' -> '2526' (Avrupa takvimi, ana yolla AYNI kod uzayi)
    '2026'      -> '2026' (takvim yili ligleri; 4 hane, ana kodlarla
                           karismaz cunku lig kodu hangi takvim oldugunu
                           zaten belirler)
    Cozulemeyen deger None doner ve satir ATLANIR (sessiz kabul yok).
    """
    raw = str(raw).strip()
    if "/" in raw:
        bas, _, bit = raw.partition("/")
        if bas.isdigit() and bit.isdigit() and len(bas) == 4 and len(bit) == 4:
            return f"{int(bas) % 100:02d}{int(bit) % 100:02d}"
        return None
    return raw if raw.isdigit() and len(raw) == 4 else None


def download_extra(file_code: str) -> pd.DataFrame:
    """Ek-lig dosyasini indirir (TUM sezonlar tek dosyada).

    Ayna YOKTUR: GitHub aynasi yalniz bes buyuk ligi tasir. Turkiye'den DNS
    engeli varsa bu yol calismaz — sunucudan (Finlandiya) calisir.
    """
    resp = _site_yanit(tuple(u.format(file=file_code) for u in EXTRA_URLS),
                       timeout=25)
    raw_bytes = ingest_validation.response_bytes(resp, "football-data.co.uk")
    ingest_validation.snapshot_bytes("football-data-ek", raw_bytes, suffix="csv")
    # Dosya BOM'lu UTF-8 sunuluyor (olculdu). utf-8-sig BOM'u yer; gercekten
    # cp1252 olan bir dosyada aksanli baytlar gecersiz UTF-8'dir ve latin-1'e
    # duseriz — download_season'daki ayni kayipsiz sira.
    try:
        raw = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        raw = raw_bytes.decode("latin-1")
    try:
        df = pd.read_csv(io.StringIO(raw), on_bad_lines="skip")
    except (pd.errors.ParserError, UnicodeError) as exc:
        raise ingest_validation.IngestValidationError(
            f"football-data ek-lig {file_code}: CSV ayrisma hatasi") from exc
    missing = set(EXTRA_REQUIRED) - set(df.columns)
    if missing:
        raise ingest_validation.IngestValidationError(
            f"football-data ek-lig {file_code}: zorunlu kolonlar eksik: "
            f"{sorted(missing)}")
    if len(df) > ingest_validation.MAX_EVENTS:
        raise ingest_validation.IngestValidationError(
            f"football-data ek-lig {file_code}: satir siniri asildi")
    return df


def extra_league_frame(df: pd.DataFrame, league: str) -> pd.DataFrame:
    """Dosyadan tek ligi suzer, kolonlari standart semaya cevirir.

    'Season' kolonu defter koduna cevrilmis olarak KALIR (store_season'a
    sezon basina verilecek).
    """
    _, league_name = EXTRA_LEAGUES[league]
    # strip: dosyada sonda bosluklu varyantlar var (bkz. yukaridaki not 2)
    secili = df[df["League"].astype(str).str.strip() == league_name].copy()
    secili["Season"] = secili["Season"].map(extra_season_code)
    secili = secili[secili["Season"].notna()]
    return secili.rename(columns=EXTRA_COLUMN_MAP).reset_index(drop=True)


def fetch_extra_history(conn, leagues: list[str], n_seasons: int,
                        indir=None) -> dict[str, int]:
    """Ek-lig kodlari icin gecmisi ice aktarir. Lig basina mac sayisi doner.

    Dosya lig basina BIR kez indirilir; sezonlara bolup store_season'a
    verilir (dogrulama ve kanoniklestirme o yolda kaliyor).
    """
    from . import db

    indir = indir or download_extra
    saved: dict[str, int] = {}
    for league in leagues:
        saved[league] = 0
        file_code, _ = EXTRA_LEAGUES[league]
        try:
            ham = indir(file_code)
        except requests.HTTPError as e:
            print(f"{league}: ek-lig dosyasi indirilemedi "
                  f"(HTTP {_http_durum(e)})")
            continue
        except (requests.ConnectionError, requests.Timeout):
            print(f"{league}: football-data.co.uk'a baglanilamadi "
                  "(ek-lig dosyalarinin aynasi YOK; site Turkiye'den engelli "
                  "olabilir — sunucudan calisir).")
            continue
        except ingest_validation.IngestValidationError as exc:
            print(f"{league}: ek-lig dogrulamasi basarisiz - {exc}")
            continue

        df = extra_league_frame(ham, league)
        if df.empty:
            print(f"{league}: ek-lig dosyasinda '{EXTRA_LEAGUES[league][1]}' "
                  "satiri bulunamadi")
            continue
        for season in sorted(df["Season"].unique())[-n_seasons:]:
            sezon_df = df[df["Season"] == season].reset_index(drop=True)
            ham_satir = len(sezon_df)
            try:
                sezon_df = _gecerli_satirlar(
                    sezon_df, ["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"],
                    f"football-data ek-lig {league}/{season}", 0, ham_satir)
                n_matches, n_odds = store_season(conn, league, season, sezon_df)
            except ingest_validation.IngestValidationError as exc:
                # store_season commit'i sonda yapar — yarim sezon bekleyen
                # upsert olarak kalmasin (fetch_history ile ayni gerekce).
                conn.rollback()
                print(f"{league} {season}: veri dogrulamasi basarisiz - {exc}")
                continue
            saved[league] += n_matches
            print(f"{league} {season}: {n_matches} mac, {n_odds} oran "
                  "kaydedildi [football-data.co.uk ek-lig]")
    if any(saved.values()):
        db.set_meta(conn, "history_updated_at", zaman.utc_now_iso())
    return saved


# --------------------------------------------------------------------------


def latest_season_code(today: date | None = None) -> str:
    """Icinde bulunulan sezonun kodu. Sezonlar Agustos'ta baslar: 2025-26 -> '2526'."""
    today = today or date.today()
    start_year = today.year if today.month >= 8 else today.year - 1
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def season_codes(n: int, today: date | None = None) -> list[str]:
    """Son n sezonun kodlari, eskiden yeniye."""
    latest = latest_season_code(today)
    start = int(latest[:2])
    return [f"{(start - i) % 100:02d}{(start - i + 1) % 100:02d}" for i in range(n - 1, -1, -1)]


# --------------------------------------------------------------------------
# FD ARSIV UFKU — "football-data VERISI nereye kadar ULASTI"
# --------------------------------------------------------------------------
# Asagidaki IKI fonksiyon bu sorunun TEK KAYNAGIDIR ve IKI tuketicisi vardir:
#   1) odds_api.corner_targets  RAPOR — arsiv gecikmesi BASILIR ama cekim
#      DURDURULMAZ. [DUZELTME 2026-09-01: bu satir "KAPI — 72 saatten geride
#      ise korner kesfi atlanir" diyordu; kapi 2026-08-31'de (8a16cce)
#      CEKIMDEN AYAK ACMAYA tasindi ve artik coupon.save_coupon'dadir
#      (CornerSettlementError). Olcu ayni (72 saat), yeri degisti.]
#   2) monitor.fd_tazelik       SERH  — kesinti gorunur olsun
# Birlestirilmeden once (1) kendi satir-ici sorgusunu tasiyordu; (2) yazilirken
# IKINCI kopya olusacakti ve iki yuzey SESSIZCE ayrisirdi (kaynak suzgeci ya da
# sezon kodlamasi birinde degisip otekinde kalirdi). Kilit:
# tests/test_docs.py::test_fd_arsiv_ufku_TEK_KAYNAK_ucuncu_kopya_acilmaz
#
# panel.season_results DE bir "arsiv ufku" hesaplar ama O AYRI BIR BUYUKLUKTUR
# ve BILEREK burayi cagirmaz — karistirmak hata olur:
#   - evreni GENISTIR (source <> 'the-odds-api', yani api-football satirlari
#     dahil), cunku panelin ikiz ADAYLARI da o evrenden gelir. Ufku FD-only
#     yapmak, o gun bir AF satiri VARKEN "arsiv geride" demek olurdu ve
#     GERCEK bir ad hatasini gizlerdi.
#   - sezon PENCERESIYLE sinirlidir ve sorgu ACMAZ (satirlar zaten elde).
# Yani buradaki ufuk "FD VERISI nereye ulasti", oradaki "elimizdeki HERHANGI
# bir arsiv nereye geldi" sorusunun cevabidir.

def arsiv_ufku(conn, league: str, season: str) -> str | None:
    """Ligin o sezonda FD VERISI tasiyan EN YENI macinin match_date'i.

    OLCU KAYNAK ETIKETI DEGIL VERI PARMAK IZIDIR (2026-08-29 duzeltmesi).
    Eski sorgu source='football-data.co.uk' suzuyordu; ama upsert_match
    `source`'u GUNCELLEMEZ (etiket ILK yazana yapisir), yani once
    api-football'un actigi satira FD sonradan kart/korner yazinca ufuk o
    maci GOREMIYORDU. Canli vaka (B1, 25 Agu AF zorlamasi): alti mac kor
    bolgede kaldi, monitor 318 saatlik HAYALET gecikme basti (gercek
    ~157 — alti FD dosyasi ayni partide yayinlanmisti).

    Parmak izi `hy IS NOT NULL`: kart kolonlarini canli boru hattinda
    YALNIZ FD yazar (api_football.fetch_season kart gecmez; xg.py AF
    istatistik yanitindan karti ALMAZ — o eksen ACIK karardir ve
    ACILIRSA bu olcu yeniden ele alinmalidir; kilit:
    test_football_data.py'daki parmak izi testi). SQL IS NOT NULL oldugu
    icin hy=0 SAYILIR (sifir gecerli bir kart olcumudur, falsy tuzagi
    yok). BILINCLI TEK KOLON: hc de FD-only'dir ve ayni dosyanin ayni
    satiriyla gelir; tek hucre boslugu ufku en fazla bir mac geri
    gosterir — yon MUHAFAZAKARDIR (gecikme buyuk gorunur, kucuk degil).
    `None` artik "FD verisi bu sezon hic ulasmadi" demektir (dosya
    acilmadi — ya da acildi ama kart tasimiyor; ikisi de ayni
    fail-closed dala duser).

    `season` cagirandan gelir ve BU MODULUN kodlamasi olmalidir
    (latest_season_code: sezon AGUSTOS'ta baslar) — FD satirlarini
    `store_season` bu kodlamayla damgalar. zaman.sezon_kodu TEMMUZ'dan
    sayar; ikisi yalniz temmuzda ayrisir ve karistirilirsa sorgu bos
    doner. Canli (the-odds-api) satirin season'i NULL'dur, evren disidir.
    """
    return conn.execute(
        """SELECT MAX(match_date) FROM matches
           WHERE league = ? AND season = ? AND hy IS NOT NULL
        """, (league, season)).fetchone()[0]


def arsiv_gecikmesi(son_mac: str | None, now) -> float | None:
    """FD arsivinin en yeni macindan bu yana gecen saat (cozulemezse None).

    FD satirlari TARIH-ONLY yazar ('2026-08-20'); canli satirlar tam ISO.
    Ikisini de kabul eder — gun sonuna degil gun BASINA gore olcer, yani
    tahmin MUHAFAZAKARDIR (gecikmeyi kucuk degil buyuk gosterir).

    `None` girdi `None` doner: "dosya bu sezon hic acilmadi" ile "gecikme
    cozulemedi" cagiran tarafinda AYRI raporlanir, burada degil.
    """
    if son_mac is None:
        return None
    try:
        an = datetime.fromisoformat(str(son_mac).replace("Z", "+00:00"))
    except ValueError:
        return None
    if an.tzinfo is None:
        an = an.replace(tzinfo=timezone.utc)
    return (now - an).total_seconds() / 3600.0


def download_season(league: str, season: str) -> tuple[pd.DataFrame, str]:
    """CSV'yi indirir. (DataFrame, kaynak_adi) dondurur.

    Sira: `SEASON_URLS` (www -> apex) -> GitHub aynasi. Ana kaynagin iki
    konagi da dusmeden aynaya GECILMEZ, cunku ayna oran kolonlarini tasimaz.
    """
    fd_code = FD_CODES.get(league, league)  # feeder: E0B sitede E1'dir
    try:
        resp = _site_yanit(
            tuple(u.format(season=season, league=fd_code) for u in SEASON_URLS),
            timeout=15)
        # KAYNAK ETIKETI APEX'TE DE AYNI: `source` DB'ye yazilir ve xg /
        # twin / arsiv ufku onunla suzer. Apex'e ayri bir etiket vermek
        # IKINCI bir kaynak kimligi acar ve iki yuzey SESSIZCE ayrisirdi
        # (ayni dosyadaki O-12 notunun sinifi).
        source = "football-data.co.uk"
        raw_bytes = ingest_validation.response_bytes(resp, source)
        ingest_validation.snapshot_bytes("football-data", raw_bytes, suffix="csv")
        # Site tarihsel olarak cp1252/latin-1 sunar AMA her dosya degil: D2
        # 2025-26 UTF-8 geldi ve kosulsuz latin-1 cozumu 'Preußen Münster'i
        # 'PreuÃ\x9fen MÃ¼nster'e cevirdi — ad hicbir seye eslesmeyip AYRI bir
        # takim kimligi acti (2026-07-28, bkz. team_merge). UTF-8 once
        # denenir: gercekten cp1252 olan dosyada aksanli baytlar gecersiz
        # UTF-8'dir ve latin-1'e duser, saf ASCII'de iki cozum ayni sonucu
        # verir — yani bu sira kayipsizdir.
        try:
            raw = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raw = raw_bytes.decode("latin-1")
    except requests.RequestException:
        # 403/429/5xx de aynaya duser (O-09): eskiden yalniz baglanti
        # hatalari dusuyordu, gecici sunucu engeli tum ice aktarmayi kesiyordu
        folder = MIRROR_FOLDERS.get(league)
        if folder is None:
            raise
        resp = http_client.get(
            MIRROR_URL.format(folder=folder, season=season),
            max_response_bytes=ingest_validation.MAX_RESPONSE_BYTES)
        resp.raise_for_status()
        source = "github-mirror"
        raw_bytes = ingest_validation.response_bytes(resp, source)
        ingest_validation.snapshot_bytes("football-data-mirror", raw_bytes, suffix="csv")
        try:                                  # ayna UTF-8 sunabilir (O-09);
            raw = raw_bytes.decode("utf-8")  # olmazsa latin-1 her bayti kabul eder
        except UnicodeDecodeError:
            raw = raw_bytes.decode("latin-1")
    try:
        # on_bad_lines="skip": duzensiz satir bu kaynagin BILINEN bicim
        # ozelligidir (dosya sonu bos-virgul satiri, eksik kolonlu tek kayit).
        # "error" denendi ve geri alindi: tek satir tum lig-sezonu dusuruyor,
        # gunluk tarihsel tazeleme sessizce sifira iniyordu. Toptan bozulma
        # kapisi artik ORAN uzerinden kuruluyor (_gecerli_satirlar).
        df = pd.read_csv(io.StringIO(raw), on_bad_lines="skip")
    except (pd.errors.ParserError, UnicodeError) as exc:
        raise ingest_validation.IngestValidationError(
            f"{source}: CSV ayrisma hatasi; snapshot karantinada") from exc
    required = ["Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR"]
    missing = set(required) - set(df.columns)
    if missing:
        raise ingest_validation.IngestValidationError(
            f"{source}: zorunlu CSV kolonlari eksik: {sorted(missing)}")
    if len(df) > ingest_validation.MAX_EVENTS:
        raise ingest_validation.IngestValidationError(f"{source}: satir siniri asildi")
    _div_dogrula(df, fd_code, source)
    # read_csv'in sessizce eledigi duzensiz satirlar da ayni eleme butcesine
    # girsin: MANTIKSAL kayit sayisi ile okunan satir sayisinin farki.
    # csv.reader kullanilir, str.splitlines() DEGIL: splitlines \v, \f, \x85
    # (latin-1'e dusulen cp1252 '…' bayti) ve U+2028/2029'da da boluyor,
    # ayrica tirnak-ici satir sonunu iki kayit sayiyordu — ikisi de SAHTE
    # eleme uretip saglam sezonu toptan reddettirebilirdi (2026-08-01).
    ham_satir = max(0, sum(1 for kayit in csv.reader(io.StringIO(raw))
                           if any(h.strip() for h in kayit)) - 1)
    ayrisma_atlanan = max(0, ham_satir - len(df))
    df = _gecerli_satirlar(df, required, source, ayrisma_atlanan, ham_satir)
    return df, source


def _div_dogrula(df: pd.DataFrame, fd_code: str, source: str) -> None:
    """Inen dosya GERCEKTEN istenen ligin mi? — CSV'nin kendi `Div` kolonu.

    NEDEN VAR (2026-08-15, canlida gorunur hasar): football-data.co.uk'nin
    Apache'si OLMAYAN bir dosya istendiginde 301 ile BENZER ADLI dosyaya
    yonlendiriyor (mod_speling/MultiViews). Sezon basinda buyuk lig
    dosyalari henuz acilmamisken olculen gercek yonlendirmeler:

        mmz4281/2627/E0.csv   -> 301 -> EC.csv   (National League, 5. lig)
        mmz4281/2627/SP1.csv  -> 301 -> P1.csv   (Portekiz Primeira Liga)

    `requests` yonlendirmeyi VARSAYILAN OLARAK takip eder ve donen dosya
    bicimce KUSURSUZ bir football-data CSV'sidir: zorunlu kolonlarin
    tamami var, satirlar gecerli, oranlar dolu. Yani o gune kadarki
    dogrulamalarin HICBIRI bunu goremezdi — veri sessizce `league='E0'`
    diye yazildi. Hasar gosterimle sinirli DEGIL: `backtest.load_league`
    egitim cercevesini lig KODUNA gore havuzlar, yani National League
    maclari Premier Lig modelini egitiyordu; ayrica o takim adlari E0'in
    ad evrenine girip `map_name`/`canonical_name` kararlarini kaydirir.

    CSV her satirda ligini KENDISI soyluyor (`Div`), yani dogrulama
    bedavaydi ve yapilmiyordu. Uyusmazlikta FAIL-CLOSED: veri YAZILMAZ,
    cagiran ligi atlar — eksik sezon, YANLIS sezondan iyidir.

    SINIR: GitHub aynasi `Div` kolonu TASIMAZ (yalniz sonuc + istatistik);
    orada kontrol atlanir ve bu bilincli — aynanin kendi URL'i lig KLASORU
    ile secilir (MIRROR_FOLDERS), yani ad-benzerligi yonlendirmesi o yolda
    yapisal olarak olusamaz.
    """
    if "Div" not in df.columns:
        return                                   # ayna yolu (bkz. docstring)
    gorulen = {str(v).strip() for v in df["Div"].dropna().unique() if str(v).strip()}
    if not gorulen:
        return
    if gorulen != {fd_code}:
        raise ingest_validation.IngestValidationError(
            f"{source}: lig uyusmazligi — '{fd_code}' istendi ama dosya "
            f"{sorted(gorulen)} icin; muhtemelen sunucu benzer adli bir "
            f"dosyaya yonlendirdi (sezon dosyasi henuz acilmamis olabilir)")


def _gecerli_ad(value) -> bool:
    try:
        ingest_validation.nonempty_text(value, name="team")
    except ingest_validation.IngestValidationError:
        return False
    return True


def _gecerli_skor(value) -> bool:
    try:
        skor = ingest_validation.finite_number(
            value, name="score", minimum=0, maximum=99)
    except ingest_validation.IngestValidationError:
        return False
    return skor.is_integer()


def _gecerli_satirlar(df: pd.DataFrame, required: list[str], source: str,
                      ayrisma_atlanan: int, ham_satir: int) -> pd.DataFrame:
    """Satir bazli dogrulama: bozuk satir ELENIR, toptan bozulma REDDEDILIR.

    Guvenlik niyeti (degistirilmis/bozulmus dosyayi ice almamak) ORAN
    kapisiyla korunur; tekil bozuk satir — ertelenen macin bos skoru, dosya
    sonundaki bos satir — sezonu dusurmez. Elenen satir sayisi stdout'a
    YAZILIR: eski `dropna` davranisinin sessizligi tekrarlanmasin.
    """
    kotu = df[required].isna().any(axis=1)
    for column in ("HomeTeam", "AwayTeam"):
        kotu |= ~df[column].map(_gecerli_ad).astype(bool)
    for column in ("FTHG", "FTAG"):
        kotu |= ~df[column].map(_gecerli_skor).astype(bool)
    kotu |= ~df["FTR"].astype(str).str.strip().isin(("H", "D", "A"))
    n_elenen = int(kotu.sum()) + ayrisma_atlanan
    if ham_satir and n_elenen / ham_satir > ingest_validation.MAX_BAD_ROW_RATIO:
        raise ingest_validation.IngestValidationError(
            f"{source}: {n_elenen}/{ham_satir} satir dogrulamadan gecmedi")
    if n_elenen:
        print(f"  UYARI {source}: {n_elenen} satir dogrulamadan gecmedi, atlandi")
    return df[~kotu].reset_index(drop=True)


def _known_history_teams(conn, league: str) -> list[str]:
    """Ligin (ve varsa feeder liginin) gecmis-veri takim adlari.

    Odds-api kaynakli kayitlar HARIC tutulur: o adlar ayri bir evrendir
    (canli akis map_name ile kopruler); buradaki liste CSV adlarinin
    cevrilecegi kanonik gecmis evrenidir."""
    from .backtest import FEEDER_LEAGUE

    leagues = (league, FEEDER_LEAGUE.get(league, league))
    return [t for (t,) in conn.execute(
        """SELECT home_team FROM matches
           WHERE league IN (?, ?) AND ftr IS NOT NULL
                 AND source != 'the-odds-api'
           UNION
           SELECT away_team FROM matches
           WHERE league IN (?, ?) AND ftr IS NOT NULL
                 AND source != 'the-odds-api'""", leagues + leagues)]


def _tarih_serisi(df: pd.DataFrame) -> pd.Series:
    """FD 'Date' kolonunu cozer: once KATI ISO, NaT kalanlarda gg/aa.

    Asil kaynak gg/aa/yy, ayna YYYY-AA-GG yazar. Kati ISO kalibi gg/aa
    satirini yanlis okuyamaz (NaT birakir); eskiden ikinci deneme yalniz
    TUM seri bozuksa yapiliyordu ve karisik dosyada satirlar SESSIZCE
    dusuyordu (O-10). store_season ve _fd_xg_isle AYNI seriden okur —
    iki yol ayni df'i farkli tarih anahtarina indiremesin diye tek yerde.
    """
    dates = pd.to_datetime(df["Date"], format="%Y-%m-%d", errors="coerce")
    eksik = dates.isna()
    if eksik.any():
        dates.loc[eksik] = pd.to_datetime(df["Date"][eksik], dayfirst=True,
                                          errors="coerce")
    return dates


def store_season(conn, league: str, season: str, df: pd.DataFrame) -> tuple[int, int]:
    """DataFrame'i veritabanina yazar. (mac_sayisi, oran_sayisi) dondurur.

    Takim adlari yazilmadan once ligin mevcut gecmis-veri adlarina eslenir
    (teams.map_name): T1/B1 gecmisi api-football adlariyla (Fenerbahçe)
    kuruluyken football-data 'Fenerbahce' yazar — eslenmezse ayni takim iki
    kimlik olur, model ratingleri bolunur (3. kontrol, 2026-07-24).
    Eslesmeyen ad yeni takimdir (terfi) ve oldugu gibi yazilir; adlari
    zaten football-data evreninde olan liglerde donusum kimliktir."""
    from . import db, teams

    known = _known_history_teams(conn, league)
    _canon_cache: dict[str, str] = {}

    def _canon(name: str) -> str:
        # Kanoniklestirme teams.canonical_name'de ORTAKLASTIRILDI (2026-07-28):
        # api_football.fetch_season ayni islemi yapmadigi icin ayni kulup iki
        # kimlige bolunuyordu (bkz. team_merge). Cache lig basina burada kalir.
        if name.strip() not in _canon_cache:
            _canon_cache[name.strip()] = teams.canonical_name(name, known)
        return _canon_cache[name.strip()]

    # SESSIZ KAYNAK DEGISIMI KAPISI (2026-08-24). `row.get(col)` bir kolonun
    # DOSYADA HIC OLMAMASI ile "bu macta fiyat yok" halini AYIRT EDEMEZ.
    # Olculdu: football-data 2026-27 dosyalarindan Pinnacle kolonlarini
    # (PSH/PSD/PSA) KALDIRDI — 2526 dosyasinda VAR, 2627'de YOK (yerine
    # notes.txt'te BELGELENMEYEN `PPH` gelmis). Yani Pinnacle tarihsel 1X2
    # serisi bu sezon SESSIZCE dusuyordu ve kimse gormeyecekti. Ayni sinif
    # 2026-08-15'te lig kimliginde yasandi (E0 -> EC); ders ayni: kaynagin
    # sessiz degisimi GORUNUR kilinmali.
    #
    # UYARI, HATA DEGIL: ayna dosyalarinda oran kolonu HIC yoktur ve eski
    # sezonlarda bazi burolar bulunmaz — fail-closed yapmak mesru sezonlari
    # dusururdu. Kapi TESPIT-ODAKLIDIR (Y-10 ile ayni durus).
    #
    # KISMEN eksik olan RAPORLANIR (bir buro gitmis, otekiler duruyor =
    # saglayici bicim degisimi); TUMDEN eksikse sessiz kalir (ayna yolu,
    # oransiz eski dosya) — aksi halde her ayna cekimi gurultu uretirdi.
    for _market, _kolonlar in ORAN_GRUPLARI:
        _eksik = sorted(k for k in _kolonlar if k not in df.columns)
        if _eksik and len(_eksik) < len(_kolonlar):
            print(f"  UYARI {league}/{season}: {_market} icin yapilandirilmis "
                  f"{len(_eksik)} kolon dosyada YOK ({', '.join(_eksik)}) — "
                  "saglayici bicimi degismis olabilir, o buro(lar) bu sezon "
                  "icin SESSIZCE bos kalir")
    n_matches = n_odds = n_oran_atlanan = 0
    dates = _tarih_serisi(df)
    n_bad = int(dates.isna().sum())
    if n_bad:
        # Cozulemeyen tarih SATIR bazinda atlanir (asagidaki `continue`);
        # yalniz toptan bozulma reddedilir. Sert raise denendi ve geri
        # alindi: fetch_history bu istisnayi sarmadigi icin tek 'TBC' hucresi
        # gunluk rutinin TAMAMINI traceback ile dusuruyordu.
        if len(df) and n_bad / len(df) > ingest_validation.MAX_BAD_ROW_RATIO:
            raise ingest_validation.IngestValidationError(
                f"{league}/{season}: {n_bad}/{len(df)} satirin tarihi cozumlenemedi")
        print(f"  UYARI {league}/{season}: {n_bad} satirin tarihi "
              f"cozumlenemedi, atlandi (ornek: "
              f"{df['Date'][dates.isna()].head(3).tolist()})")
    for (_, row), match_date in zip(df.iterrows(), dates):
        if pd.isna(match_date):
            continue
        def _stat(col):
            # Istatistik kolonlari (HC/AC, HTHG/HTAG, ve 2026-08-25'ten beri
            # HY/AY/HR/AR) zorunlu DEGIL, dolayisiyla _gecerli_satirlar
            # onlari dogrulamiyor. Duz int(v) bozuk bir hucrede ValueError
            # firlatir ve bu, fetch_history'nin except listesinde OLMADIGI
            # icin lig-sezon dongusunun TAMAMINI kirardi. Istatistik kolonu
            # opsiyoneldir: cozulemeyen deger None sayilir (2026-08-01
            # denetimi). HUCRE BAZINDA calisir — HY saglam / AY bozuk bir
            # satirda kardesler AYRISIR, ve sync_match_stats'in tetigi tam
            # bu yuzden TEK temsilci kolona baglanamaz (_KOL'dan turer).
            v = row.get(col)
            if v is None or pd.isna(v):
                return None
            try:
                return int(float(v))
            except (TypeError, ValueError):
                return None

        match_id = db.upsert_match(
            conn,
            league=league,
            season=season,
            match_date=match_date.strftime("%Y-%m-%d"),
            home_team=_canon(str(row["HomeTeam"])),
            away_team=_canon(str(row["AwayTeam"])),
            fthg=int(row["FTHG"]),
            ftag=int(row["FTAG"]),
            ftr=str(row["FTR"]).strip(),
            hc=_stat("HC"),
            ac=_stat("AC"),
            hthg=_stat("HTHG"),
            htag=_stat("HTAG"),
            # Kart kolonlari (2026-08-25). HC/AC ile AYNI opsiyonel-kolon
            # sozlesmesi: _gecerli_satirlar bunlari zorunlu saymaz, cozulemeyen
            # hucre None doner ve lig-sezon dongusu kirilmaz. Notasyon FD'nin
            # kendi kolon adlaridir: HY/AY sari, HR/AR kirmizi kart.
            hy=_stat("HY"),
            ay=_stat("AY"),
            hr=_stat("HR"),
            ar=_stat("AR"),
            htr=(str(row["HTR"]).strip()
                 if row.get("HTR") is not None and pd.notna(row.get("HTR")) else None),
            status="finished",
            source="football-data.co.uk",
        )
        n_matches += 1
        # Dort grup, TEK dongu: 1X2 erken (C eksiz), totals kapanis (C'li),
        # 1X2 kapanis (C'li, 2026-09-06) ve Pinnacle 1X2 kapanisi. Ayna
        # yolunda oran kolonu HIC yoktur, hepsi `row.get` ile sessizce bos gecer.
        for market, kolonlar in ORAN_GRUPLARI:
            for col, (bookmaker, outcome) in kolonlar.items():
                price = row.get(col)
                if price is None or pd.isna(price):
                    continue
                try:
                    safe_price = ingest_validation.finite_number(
                        price, name=f"{league}.{col}",
                        minimum=ingest_validation.MIN_DECIMAL_ODDS,
                        maximum=ingest_validation.MAX_DECIMAL_ODDS)
                except ingest_validation.IngestValidationError:
                    # Aralik disi fiyat hucresi ATLANIR — eski
                    # `float(price) > 1.0` kosulunun yaptigi is. 0 / 1.00
                    # "fiyat yok" yer tutucusu bu dosyalarda gorulur; o hucre
                    # yuzunden sezonu (ve fetch_history sarmadigi icin gunluk
                    # rutini) dusurmek orantisizdi.
                    n_oran_atlanan += 1
                    continue
                db.insert_odds(conn, match_id, bookmaker, market, outcome,
                               safe_price, "closing")
                n_odds += 1
    conn.commit()
    if n_oran_atlanan:
        print(f"  UYARI {league}/{season}: {n_oran_atlanan} oran hucresi "
              f"gecerli aralik disinda, atlandi")
    return n_matches, n_odds


# --------------------------------------------------------------------------
# FD xG'SI — Adim A + B (2026-08-29, iki Hakan karari; olcum ve gerekce:
# raporlar/fd_hxg_kesif_2026-08-29.md TEK KAYNAK)
# --------------------------------------------------------------------------
# FD 2026-27 dosyalarina HxG/AxG kolonlari geldi (2526 ve oncesinde YOK).
# Iki kapsam, iki ayri gerekce:
#   - ADIM A (feeder'lar): xG'si baska hicbir kaynaktan gelmeyen dort FD
#     feeder'i — terfi eden takimin feeder gecmisi xG'siz kalinca Model B
#     onu derecelendiremiyor ve maci w_eff=0'a dusuruyordu (RAAL sinifi;
#     25880 vakasinda olculdu). Ilk dolum 2026-08-29: 83/83, 0 eslesmedi.
#   - ADIM B (T1/B1, PRO YEDEGI): FD burada api-football ile birebir
#     olcek (olculdu: r 0.994/0.998, ort |fark| 0.044/0.020 — ayni
#     saglayici ailesi). YEDEK MEKANIZMASI AYRI MOD DEGIL, fill-only
#     YARISIDIR: AF gunluk doldurur ve fiilen kazanir (FD partileri
#     haftalik ve maclardan gunlerce geride); Pro sonerse ayni kanca
#     hicbir kod degisikligi olmadan haftalik gecikmeyle akisi surdurur.
#     AF'nin bos donup damgaladigi maci (xg_af_yok sinifi) FD partisi
#     sonradan kurtarabilir; AF akarken FD'nin erken davrandigi nadir
#     mac da AF istegi tasarrufudur. 2026-09-25 Pro kararinin girdisi.
#   - ANA DORTLU YAZILMAZ: E0/SP1/I1/F1'i Understat %100 kapsiyor ve FD
#     xG'si orada BASKA modeldir (olculdu: r 0.91-0.97, ort |fark| ~0.2)
#     — karisim gurultu sokar, kazanc ~0.
#   - B1B/T1B FD'de yok (bilinen sinir), listeye giremezler.
# KADANS (2026-08-29 aksami duzeltildi): cmd_daily FD feeder'larini da
# HER GUN tazeler (cli.py fd_leagues += FEEDER_LEAGUE'in FD karsiliklari)
# — yani bu kanca feeder'lar VE T1/B1 icin her daily'de kosar; ilk yazim
# "feeder tazelemesi sezonluk/elle" sanmisti, olcum curuttu (sabah
# daily.log'unda E0B/SP1B/I1B/F1B satirlari zaten vardi). Sessiz kosum
# satir basmaz, dolu mac 'skipped' sayilir — gunluk gurultu yok.
# Yazim xg.apply_rows uzerindendir: fill-NULL-only (Understat/AF ASLA
# ezilmez) + H3 girdi kapisi (MAX_XG, elenen GORUNUR) + kaynak etiketi
# 'football-data' (xg_model.source_scales kaynak basina olcek turetir).
# store_season'a xG yazimi BILEREK sokulmadi — tek bogaz noktasi
# xg._write_xg'dir ve oraya apply_rows'tan girilir.
FD_XG_LEAGUES = frozenset({"E0B", "SP1B", "I1B", "F1B", "T1", "B1"})


def _fd_xg_isle(conn, league: str, season: str, df: pd.DataFrame) -> None:
    """FD dosyasindaki HxG/AxG'yi xg.apply_rows'a tasir.

    Kolon yoksa SESSIZ gecer (2526 ve oncesi + ayna dosyalari — beklenen
    durum, uyari gurultu olurdu). Tarih ve ad donusumu store_season ile
    AYNI yoldan gider (_tarih_serisi + canonical_name, TAZE known
    kumesiyle): iki yol ayni df'i farkli anahtara indirirse xG yanlis
    maca gider; 'eslesmedi' sayaci boyle bir ayrismayi gorunur kilar.
    Cozulemeyen hucre satiri atlar, dongu kirilmaz (_stat sozlesmesi).
    """
    if "HxG" not in df.columns or "AxG" not in df.columns:
        return
    from . import teams, xg

    known = _known_history_teams(conn, league)
    cache: dict[str, str] = {}

    def _canon(name: str) -> str:
        if name not in cache:
            cache[name] = teams.canonical_name(name, known)
        return cache[name]

    rows: list[dict] = []
    for (_, row), gun in zip(df.iterrows(), _tarih_serisi(df)):
        if pd.isna(gun) or pd.isna(row.get("HxG")) or pd.isna(row.get("AxG")):
            continue
        try:
            xh, xa = float(row["HxG"]), float(row["AxG"])
        except (TypeError, ValueError):
            continue
        rows.append({"day": gun.strftime("%Y-%m-%d"),
                     "home": _canon(str(row["HomeTeam"]).strip()),
                     "away": _canon(str(row["AwayTeam"]).strip()),
                     "xg_h": xh, "xg_a": xa})
    if not rows:
        return
    s = xg.apply_rows(conn, league, rows, source="football-data")
    # backfill'in cikti sozlesmesi: sessiz kosum basilmaz, eleme/eslesmeme
    # GORUNUR (H3 ilkesi — "saglayici yayinlamadi" ile "cekim bozuldu"
    # ayirt edilebilsin).
    if s.get("updated") or s.get("unmatched") or s.get("elenen"):
        elendi = f", {s['elenen']} ELENDI" if s.get("elenen") else ""
        print(f"  {league}/{season} FD xG: "
              f"{s['updated']} islendi, {s['unmatched']} eslesmedi{elendi}")


def fetch_history(conn, leagues: list[str], n_seasons: int) -> dict[str, int]:
    """Her lig icin kaydedilen mac sayisini dondurur (basarisiz lig: 0)."""

    from . import db

    saved: dict[str, int] = {}
    # Ek-lig kodlari AYRI semadan gelir (tek dosya = tum sezonlar) ve ayri
    # yoldan islenir; sezon-basina-dosya dongusune sokulurlarsa her sezon
    # icin 404 alirlar.
    ekler = [lg for lg in leagues if is_extra(lg)]
    if ekler:
        saved.update(fetch_extra_history(conn, ekler, n_seasons))
    for league in leagues:
        if is_extra(league):
            continue
        if not is_supported(league):
            print(f"UYARI: bilinmeyen lig kodu '{league}', atlaniyor. "
                  f"Gecerli kodlar: "
                  f"{', '.join([*LEAGUES, *FD_CODES, *EXTRA_LEAGUES])}")
            continue
        saved[league] = 0
        for season in season_codes(n_seasons):
            try:
                df, source = download_season(league, season)
                # store_season BILEREK ayni try icinde: dogrulama istisnalari
                # bu fonksiyondan da cikar ve disarida hicbir yerde
                # yakalanmiyordu — tek bozuk hucre cmd_daily'i traceback ile
                # oldururdu (2026-08-01 inceleme bulgusu).
                n_matches, n_odds = store_season(conn, league, season, df)
            except requests.HTTPError as e:
                print(f"{league} {season}: indirilemedi (HTTP {_http_durum(e)})")
                continue
            except (requests.ConnectionError, requests.Timeout):
                print(f"{league} {season}: football-data.co.uk'a baglanilamadi ve bu lig "
                      f"icin ayna kaynak yok. (Site Turkiye'den engelli olabilir.)")
                break
            except ingest_validation.IngestValidationError as exc:
                # ROLLBACK sart: store_season commit'i dongunun SONUNDA yapar.
                # Yarida kesilen sezonun upsert'leri ayni baglantida
                # BEKLEMEDE kalir ve cagiranin sonraki commit'i onlari
                # sessizce kaliciya yazardi (2026-08-01 denetimi).
                conn.rollback()
                print(f"{league} {season}: veri dogrulamasi basarisiz - {exc}")
                continue
            saved[league] += n_matches
            print(f"{league} {season}: {n_matches} mac, {n_odds} oran kaydedildi [{source}]")
            # Adim A+B: FD xG'si — yalniz izin listesindeki ligler
            # (blok yorumu FD_XG_LEAGUES ustunde). store_season'dan SONRA
            # kosar ki known kumesi yeni yazilan takimlari da icersin.
            if league in FD_XG_LEAGUES:
                _fd_xg_isle(conn, league, season, df)
    if any(saved.values()):
        db.set_meta(conn, "history_updated_at",
                    zaman.utc_now_iso())
    return saved
