"""Zaman yardimcilari — TEK KAYNAK (kod inceleme I-04, 2026-07-31).

Ilke: tum zaman damgalari UTC saklanir, YEREL saatte gosterilir. Bu modul
oncesinde UTC damga kalibi ~14 modulde elle tekrarlaniyordu ve yerel
gosterim donusumu iki ayri kopyaydi (app.local_time + notify._local_time,
farkli formatlarla). Uretim/yazim buradan gecer; settle gibi `now`
parametresi alan fonksiyonlardaki `(now or ...)` kaliplari test
enjeksiyonu icindir ve bilerek yerinde birakildi.
"""

from datetime import datetime, time, timedelta, timezone

import pandas as pd

# Gosterim saat dilimi: surecin yerel dilimi (sunucuda Europe/Istanbul).
LOCAL_TZ = datetime.now().astimezone().tzinfo

UTC_FMT = "%Y-%m-%dT%H:%M:%SZ"


def utc_now_iso() -> str:
    """DB'ye yazilan standart UTC damga: '2026-07-31T21:15:00Z'."""
    return datetime.now(timezone.utc).strftime(UTC_FMT)


def to_local(value, fmt: str = "%d.%m.%Y %H:%M") -> str:
    """UTC saklanan damgayi yerel saatte gosterir.

    pd.Timestamp uzerinden calisir ki str/datetime/Timestamp/datetime64
    girdilerin tumu ayni yoldan gecsin (app.local_time'in eski davranisi);
    bozuk/NaT girdi AYNEN metin olarak doner — gosterim yolu kirilmaz."""
    try:
        t = pd.Timestamp(value)
        if pd.isna(t):
            return str(value)
        if t.tz is None:
            t = t.tz_localize("UTC")
        return t.tz_convert(LOCAL_TZ).strftime(fmt)
    except (ValueError, TypeError):
        return str(value)


def local_day_bounds(bas: str | None,
                     bit: str | None) -> tuple[str | None, str | None]:
    """Panel tarih filtresi: YEREL gun -> UTC damga sinirlari.

    Panel filtreleri yerel gun konusur ('2026-08-14' = Istanbul'da o gun,
    kullanicinin gordugu takvim); defterde her sey UTC saklanir. Cevrim
    TEK YERDE olmali, yoksa her uc kendi gun tanimini uretir.

    Donen ikili YARI ACIKTIR — [bas gununun 00:00'i, bit gununun ERTESI
    00:00'i) — boylece bit gunu TAMAMEN dahildir ve '23:59:59' gibi bir
    ucnokta uydurmak gerekmez (23:59:59.5'te kaydedilmis bir satir
    kaybolurdu). Bos taraf None kalir: tek yonlu aralik gecerlidir.

    Gecersiz bicim ya da ters aralik ValueError; sessiz duzeltme YOK —
    cagiran uc bunu kullaniciya donuk 400'e cevirir.

    SINIR: LOCAL_TZ surecin dilimidir ve SABIT ofsettir (modul basindaki
    tanim). Turkiye'de yaz saati uygulanmadigi icin bu tam dogrudur; DST
    uygulayan bir dilimde gun sinirlari gecis gunlerinde bir saat kayar —
    to_local ile AYNI bilinen sinir.
    """
    alt = ust = None
    if bas:
        alt = datetime.combine(_gun(bas), time.min, tzinfo=LOCAL_TZ)
    if bit:
        ust = datetime.combine(_gun(bit) + timedelta(days=1), time.min,
                               tzinfo=LOCAL_TZ)
    if alt is not None and ust is not None and alt >= ust:
        raise ValueError(f"baslangic bitisten sonra: {bas} > {bit}")
    return (alt.astimezone(timezone.utc).strftime(UTC_FMT) if alt else None,
            ust.astimezone(timezone.utc).strftime(UTC_FMT) if ust else None)


def _gun(s: str):
    """'YYYY-MM-DD' -> date; baska her sey ValueError."""
    return datetime.strptime(str(s), "%Y-%m-%d").date()


# ---- Sezon penceresi (Sonuclar sayfasi, 2026-08-15) -----------------------
#
# NEDEN TARIH, NEDEN `season` KOLONU DEGIL: canli akis satirinin (source=
# 'the-odds-api') `season`'i KALICI NULL'dur — settle skoru yazarken yalniz
# fthg/ftag/ftr/status'u set eder (settle.py), sezon kodunu yazan tek yol
# football_data_uk.store_season'dir. Yani "bu sezon" filtresi season
# kolonuna dayansaydi kullanicinin GORMEK ISTEDIGI satirlarin tamami
# (sistemin bu sezon takip ettigi maclar) suzgecten duserdi.
#
# CIPA TEMMUZ — OLCULDU (yerel defter, 25.581 satir / 73 (lig,sezon) cifti):
# turetilen kod ile `season` kolonu 73/73 eslesiyor, 0 sapma. AGUSTOS
# (ay >= 8) DENENDI VE YANLIS CIKTI: 89 satir yanlis sezona duserdi —
# B1 dort sezonun DORDUNDE temmuzda basliyor (or. 2025-07-25), ayrica
# D1B/E0B/F1B 2223. Ayni sabit settle._af_season'da da 7'dir.
#
# CIPA "OLU BOLGENIN" ORTASINDA: en gec biten sezon 06-23 (SP1B 2324),
# en erken baslayan 07-15 (D1B 2223); 06-24…07-14 arasi TUM yillarda 0 mac.
# Marj asimetrik ve DAR TARAF SEZON SONU (7 gun) — cipa geri cekilemez.
#
# SINIR: bu bir AMPIRIK DUZENLILIKTIR, garanti degil. Bir lig play-off
# takvimini temmuza tasirsa kural kirilir; bu yuzden panel arsiv satirinin
# `season` kolonunu turetilen kodla KARSILASTIRIR ve sapmayi SESSIZ
# BIRAKMAZ (panel.sezon_penceresi_kullanicilari).
SEZON_BASLANGIC_AYI = 7

# Kodda bugun UC ayri sezon siniri var (football_data_uk.latest_season_code
# ve xg.apifootball_seasons 8, settle._af_season 7). DORDUNCU bir sinir
# YAZILMIYOR: burasi OKUMA/RAPOR yollari icindir. Otekilerin buraya
# tasinmasi INGEST davranisini degistirir ve AYRI KARARDIR — olculmedi.
# SERH (2026-08-28): bu yorum onceden "yalniz PANEL okumasi" diyordu ve o
# gun dogruydu; monitor.fd_tazelik eklenince ikinci bir OKUMA tuketicisi
# oldu (monitor.py, `print_monitor` uzerinden cmd_daily icinde kosar) ve
# bunu BILEREK secti — panel.season_results ile AYNI sezon tanimini
# konusmak icin. Yani ayrim "panel mi degil mi" degil, OKUMA mi INGEST mi.


def sezon_kodu(gun=None) -> str:
    """Yerel gune karsilik gelen sezon kodu: 2026-08-15 -> '2627'.

    Gun YEREL takvimden okunur (kullanicinin gordugu gun); UTC'den okumak
    31 Haziran/1 Temmuz sinirinda Istanbul'da bir gun kaydirirdi.
    """
    gun = gun or datetime.now(LOCAL_TZ).date()
    y = gun.year if gun.month >= SEZON_BASLANGIC_AYI else gun.year - 1
    return f"{y % 100:02d}{(y + 1) % 100:02d}"


def sezon_penceresi(kod: str) -> tuple[str, str]:
    """Sezon kodu -> [alt, ust) YEREL gun sinirlari (ust HARIC).

    Yari acik: '2627' -> ('2026-07-01', '2027-07-01'). Sorgu tarafinda
    `date(match_date) >= alt AND date(match_date) < ust` olarak kullanilir,
    yani 30 Haziran tamamen icerideyken 1 Temmuz sonraki sezona gider.

    TAKVIM-YILI DALI (ikinci return) BUGUN OLU KODDUR: Iskandinav ligleri
    (DK1/SE1/NO1/FI1) kapi sinavinda REDDEDILDI ve uretim defterinde 0
    satirlari var. Ileriye donuk muhafiz olarak durur; o ligler bir gun
    eklenirse burasi AYRICA dogrulanmali (data/iskandinav.db uzerinde).
    """
    s = str(kod)
    # AY BURADA IKINCI KEZ YAZILMAZ. Ilk yazimda '07-01' literaldi ve
    # SEZON_BASLANGIC_AYI ile ayrisabiliyordu: sabiti 8 yapan bir mutasyon
    # `sezon_kodu`yu degistiriyor ama pencereyi TEMMUZDA birakiyordu, yani
    # iki fonksiyon farkli sezon tanimi konusuyordu ve testler bunu
    # goremiyordu (mutasyon dogrulamasinda yakalandi).
    ay = f"{SEZON_BASLANGIC_AYI:02d}"
    if len(s) == 4 and s.isdigit() and (int(s[:2]) + 1) % 100 == int(s[2:]):
        y = 2000 + int(s[:2])
        return f"{y}-{ay}-01", f"{y + 1}-{ay}-01"
    if len(s) == 4 and s.isdigit():          # takvim yili ligleri (olu dal)
        y = int(s)
        # SIFIR DOLGU SART: f"{0}-01-01" -> '0-01-01', yani ISO OLMAYAN bir
        # damga; SQLite date() onu cozemez ve pencere sessizce her seyi
        # eler. ('0000' kodu ucta zaten reddediliyor, ama bu fonksiyon
        # public ve bozuk damga uretmemeli.)
        return f"{y:04d}-01-01", f"{y + 1:04d}-01-01"
    raise ValueError(f"cozulemeyen sezon kodu: {kod!r}")
