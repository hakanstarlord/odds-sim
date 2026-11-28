"""Turkce sayi, oran, para ve tarih bicimleri — TEK kaynak.

Kaynak: yeni_panel/DESIGN.md §3.4 (onayli gorsel spesifikasyon). Bicimler
app.py'de degil burada tanimlanir ki (a) sayfalar arasinda sessizce
ayrismasin, (b) pytest paketiyle dogrulanabilsin (app.py test ortaminda
import edilemiyor — ayni gerekce panel.py icin de gecerli).

DESIGN.md §3.4 tablosu:
    Para              25.000 ₺ · +1.248 ₺ · -300 ₺
    Ondalik oran      2,05
    Pozitif yuzde     +18,9%
    Negatif yuzde     -14,0%
    Notr yuzde        58,2%
    Log-loss          0,982
    Kayit sayisi      126.556

`%+18,9`, `+%18,9`, `25,000 ₺` ve `2.05` bicimleri KULLANILMAZ. Yuzde
isareti sona yazilir: bu, referans PNG'lerdeki `+%18,9`'dan bilincli bir
sapmadir — DESIGN.md ve arayuz gecis raporu §5.3 birlikte sonda isareti
sart kosar (PNG'ler yapay uretim kaynakli).

Eksik veri 0 ile DOLDURULMAZ: None/NaN girdisi `—` doner (DESIGN.md §9.4).
"""

DASH = "—"


def _bos(v) -> bool:
    if v is None:
        return True
    try:
        return bool(v != v)  # NaN
    except TypeError:
        return False


def _tr(s: str) -> str:
    """Ingilizce `1,234.56` -> Turkce `1.234,56`."""
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def num(v, dec: int = 0) -> str:
    """Genel sayi: binlik nokta, ondalik virgul. `126.556`, `2,71`."""
    if _bos(v):
        return DASH
    return _tr(f"{float(v):,.{dec}f}")


def signed(v, dec: int = 2) -> str:
    """Isaretli sayi: `+1,25` / `-0,40`."""
    if _bos(v):
        return DASH
    return _tr(f"{float(v):+,.{dec}f}")


def odds(v) -> str:
    """Ondalik oran — her zaman iki basamak: `2,05`."""
    if _bos(v):
        return DASH
    return _tr(f"{float(v):.2f}")


def pct(v, dec: int = 1, signed_: bool = False) -> str:
    """Oran (0-1) -> yuzde. `58,2%` / `+18,9%`.

    signed_=True pozitif degerlerin basina `+` koyar (EV, CLV, ROI gibi
    yon tasiyan metrikler icin)."""
    if _bos(v):
        return DASH
    f = f"{float(v) * 100:+,.{dec}f}" if signed_ else f"{float(v) * 100:,.{dec}f}"
    return _tr(f) + "%"


def tl(v, dec: int = 0, signed_: bool = False) -> str:
    """Para: `25.000 ₺`, `+1.248 ₺`, `-300 ₺`."""
    if _bos(v):
        return DASH
    f = f"{float(v):+,.{dec}f}" if signed_ else f"{float(v):,.{dec}f}"
    return _tr(f) + " ₺"


def score(v, dec: int = 3) -> str:
    """Log-loss ve benzeri skor: `0,982`."""
    if _bos(v):
        return DASH
    return _tr(f"{float(v):.{dec}f}")


# ---- bahis sirketi adlari -------------------------------------------------
# Veritabaninda The Odds API'nin HAM anahtari saklaniyor (`betfair_ex_eu`,
# `sport888`); DESIGN.md §13 ham alan adini kullaniciya gostermeyi yasakliyor.
# API yanitinda hazir `title` alani var ama odds_api.py yalniz `key`'i
# yaziyor — sema degistirip yeniden cekmek yerine kapali kume sozlugu
# tutulur, boylece GERIYE DONUK veri de duzelir.
BOOKMAKER_NAMES = {
    "betclic_fr": "Betclic",
    "betfair_ex_eu": "Betfair Exchange",
    "betonlineag": "BetOnline",
    "betsson": "Betsson",
    "codere_it": "Codere",
    "coolbet": "Coolbet",
    "everygame": "Everygame",
    "leovegas_se": "LeoVegas",
    "marathonbet": "Marathonbet",
    "nordicbet": "NordicBet",
    "onexbet": "1xBet",
    "pinnacle": "Pinnacle",
    "pmu_fr": "PMU",
    "sport888": "888sport",
    "suprabets": "Suprabets",
    "tipico_de": "Tipico",
    "unibet_fr": "Unibet",
    "unibet_nl": "Unibet",
    "unibet_se": "Unibet",
    "williamhill": "William Hill",
    "winamax_de": "Winamax",
    "winamax_fr": "Winamax",
    "avg": "Piyasa ortalaması",
}


def bookmaker_label(key) -> str:
    """Ham sirket anahtarini okunur ada cevirir; bilinmeyende guvenli yedek.

    Yedek UYDURMAZ, yalnizca bicimlendirir: `yeni_site_uk` -> `Yeni Site Uk`.
    Yeni sirket panelde okunur gorunur, sozluge eklenene kadar da anlasilir.
    """
    if _bos(key):
        return DASH
    k = str(key)
    if k in BOOKMAKER_NAMES:
        return BOOKMAKER_NAMES[k]
    return " ".join(p.capitalize() for p in k.replace("-", "_").split("_") if p) or k


# ---- lig adlari (ADR-001 /v2 dilimi, 2026-08-10) ---------------------------
# app.py'den tasindi: /v2 API ayni etiketleri app.py'siz kullanabilsin.
# Harf-avatar isaretleri (LEAGUE_MARK) app.py'de kaldi — o bir gorsel yedek
# karari, etiket degil. LEAGUE_SHORT ONCE burada degildi ("tablo yerlesim
# karari") ama 2026-08-13'te tasindi: v2 Ozet ayni hucrede lig KODUNU
# ("SP1") gosteriyordu, v1 kisa ADI ("La Liga") — iki panel ayni satiri
# farkli adlandiriyordu. Ad kullaniciya donuktur ve tek kaynaktan gelir.
LEAGUE_NAMES = {
    "E0": "Premier Lig", "D1": "Bundesliga", "SP1": "La Liga",
    "I1": "Serie A", "F1": "Ligue 1", "T1": "Süper Lig",
    "N1": "Eredivisie", "P1": "Primeira Liga", "B1": "Pro League (Belçika)",
    "G1": "Süper Lig (Yunanistan)",
    # alt ligler: yalnizca model egitiminde kullanilir (yeni cikan takimlar icin)
    "E0B": "Championship (alt lig)", "T1B": "TFF 1. Lig (alt lig)",
    "D1B": "2. Bundesliga (alt lig)", "SP1B": "Segunda (alt lig)",
    "I1B": "Serie B (alt lig)", "F1B": "Ligue 2 (alt lig)",
    # B1B 2026-08-08'de feeder olarak eklendi ama ADI buraya yazilmamisti;
    # bilinmeyen kod oldugu gibi dondugu icin Sonuclar sayfasi besleme
    # ligleri acikken cipte ve mac satirinda ham "B1B" gosteriyordu
    # (kardeslerinin hepsi okunur ad tasirken). Kilit: test_fmt.
    "B1B": "Challenger Pro League (alt lig)",
}


TR_AYLAR = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
            "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")


def ay_label(month: str) -> str:
    """'2026-08' -> 'Ağustos 2026'. Cozulemeyen deger OLDUGU GIBI doner.

    Ay adi TEK KAYNAKTAN: v1 listeyi sayfa blogunda tutuyordu, v2 SPA'nin
    toLocaleDateString'i ise tarayici diline bagli (ve tarih-only degeri
    saate cevirme riski tasir). Panel adi UYDURMAZ, API'den okur.
    """
    try:
        yil, ay = str(month).split("-")[:2]
        return f"{TR_AYLAR[int(ay) - 1]} {yil}"
    except (ValueError, IndexError, TypeError):
        return str(month)


# Tablo hucresi ve mac karti icin KISA lig adi (DESIGN.md §7.6: lig kolonu
# dar kalir). Normal yazim bilincli: buyuk harf mono kod ("PRO LG") veritabani
# alani gibi okunuyordu; §3.3 uzun etiketlerde tamami buyuk harfi zaten
# yasakliyor.
LEAGUE_SHORT = {
    "E0": "Premier Lig", "D1": "Bundesliga", "SP1": "La Liga", "I1": "Serie A",
    "F1": "Ligue 1", "T1": "Süper Lig", "N1": "Eredivisie",
    "P1": "Primeira", "B1": "Pro League", "G1": "Süper Lig (Yun)",
}


def league_label(code) -> str:
    """Lig kodu -> kullaniciya donuk ad; bilinmeyen kod oldugu gibi doner."""
    return LEAGUE_NAMES.get(code, str(code))


def league_short(code) -> str:
    """Dar yerlesim icin kisa lig adi; bilinmeyen kod OLDUGU GIBI doner.

    Bilinmeyen kodda `league_label`e DUSMEZ: alt lig adlari uzundur
    ("Championship (alt lig)") ve tam da bu fonksiyonun kacindigi tasmayi
    yaratirdi — kod kisadir ve dogrudur."""
    return LEAGUE_SHORT.get(code, str(code))


# ---- market/secim etiketleri (ARCH-01 dilim 5, 2026-08-10) -----------------
# Kullaniciya donuk market adlari (DESIGN.md §13: h2h/totals/H/A gibi ham
# alanlar kullaniciya gosterilmez). app.py'den tasindi; /v2 API ayni
# etiketleri buradan kullanacak.
MARKET_NAMES = {
    "1x2": "Maç Sonucu", "totals": "Üst/Alt", "btts": "Karşılıklı Gol",
    "corners": "Korner", "ht_1x2": "İlk Yarı", "ht_ft": "İY/MS",
    "cards": "Kart puanı",
}


def market_label(market: str) -> str:
    """Ic model alan adi -> kullaniciya donuk market adi; bilinmeyen ham ad
    oldugu gibi doner (uydurulmaz)."""
    return MARKET_NAMES.get(market, market)


def outcome_label(market: str, outcome: str) -> str:
    """Secim etiketi. Alt/ust ve korner cizgileri outcome icinde tasinir;
    bilinmeyen deger oldugu gibi doner. Kelime sirasi markete gore farklidir
    ve bilinclidir: totals 'Üst 2.5', korner '9.5 Üst' (panel yerlesimi)."""
    o = str(outcome)
    if market == "1x2":
        return {"H": "1", "D": "X", "A": "2"}.get(o, o)
    if market == "ht_1x2":
        # Market kolonu olmayan dar tablolarda 1X2 ile karismasin
        return "İY " + {"H": "1", "D": "X", "A": "2"}.get(o, o)
    if market == "totals":
        if o.startswith("over"):
            return f"Üst {o[4:]}"
        if o.startswith("under"):
            return f"Alt {o[5:]}"
    if market in ("corners", "cards"):
        if o.startswith("over"):
            return f"{o[4:]} Üst"
        if o.startswith("under"):
            return f"{o[5:]} Alt"
    if market == "btts":
        return {"yes": "KG Var", "no": "KG Yok"}.get(o, o)
    return o


def pick_label(market: str, outcome: str) -> str:
    """Market + secim tek satirda (kupon fisi ve dar hucreler icin)."""
    return f"{market_label(market)} · {outcome_label(market, outcome)}"
