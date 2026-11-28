"""Gunluk rutin gunlugunun (data/daily.log) okunabilir ozeti.

Panelin "Son islemler" tablosu bugune dek veritabanindaki zaman
damgalarindan TURETILIYORDU (dort satir: son oran cekimi, son tahmin...)
cunku ayri bir is gunlugu TABLOSU yok. Ama sunucuda gercek bir rutin
gunlugu var: cron `daily` ciktisini data/daily.log'a ekliyor ve icinde
adim isaretleri, lig bazli sonuc satirlari ve KALAN API KOTASI duruyor.

Bu modul o gunlugu ayristirir. Iki bilincli sinir:

1. **Kosum siniri belirsiz.** Gunlukte 2026-07-18'e kadar
   `===== <tarih> =====` basliklari var (kaldirilan yerel kosucudan kalma),
   sonrasinda YOK. Bu yuzden kosum saati UYDURULMAZ: baslik varsa okunur,
   yoksa `zaman=None` doner ve panel "—" basar.
2. **Sure olculmuyor.** Referans ekrandaki "8dk 42sn" kolonunun kaynagi
   yok; bu modul de uretmez.

Dosya sondan okunur (gunluk buyuyebilir, tamami bellege alinmaz).
"""

import re
from pathlib import Path

# "===== Cum 17.07.2026  0:56:00,70 ===== "
_BASLIK = re.compile(r"^=====\s+(?:\w+\s+)?(\d{2}\.\d{2}\.\d{4})\s+([\d: ]+)")
# ">> Oranlar cekiliyor..."
_ADIM = re.compile(r"^>>\s*(.+?)\.*\s*$")
# "E0 (soccer_epl): 10 mac, 870 oran kaydedildi (kalan istek hakki: 394)"
_LIG = re.compile(r"^([A-Z]{1,3}\d?)\s*\(([^)]+)\):\s*(.+)$")
_KOTA = re.compile(r"kalan istek hakki:\s*(\d+)")
_HATA = re.compile(r"Traceback|Error|hata|basarisiz", re.IGNORECASE)

# Adim adlarini kullaniciya donuk basliga cevirir (gunlukteki metin
# aksansiz; panel dogru yazimi gosterir)
ADIM_ADI = {
    "oranlar cekiliyor": "Oranları çek",
    "sonuclar isleniyor": "Sonuçları işle",
    "tahminler guncelleniyor": "Tahmin üret",
    "gunluk kagit kuponlar kaydediliyor": "Kâğıt kupon kaydı",
    "nesine oranlari olculuyor": "Nesine makas ölçümü",
    "xg tarihsel dilimi": "xG tarihsel dilim",
    "gecmis veri tazeleniyor": "Geçmiş veri tazeleme",
}


def _son_satirlar(path: Path, max_bytes: int = 200_000) -> list[str]:
    """Dosyanin son max_bytes baytini satirlara boler (ilk satir kirpik
    olabilecegi icin atilir)."""
    try:
        boyut = path.stat().st_size
    except OSError:
        return []
    with path.open("rb") as f:
        if boyut > max_bytes:
            f.seek(boyut - max_bytes)
        ham = f.read()
    metin = ham.decode("utf-8", errors="replace")
    satirlar = metin.splitlines()
    return satirlar[1:] if boyut > max_bytes and satirlar else satirlar


def son_adimlar(path, limit: int = 8) -> list[dict]:
    """Gunlukten okunan SON adimlar (en yeni ustte).

    Her adim: {ad, zaman, ligler: [{lig, ozet}], kota, hata}
    zaman None olabilir (bkz. modul docstring'i, 1. sinir).
    """
    path = Path(path)
    satirlar = _son_satirlar(path)
    if not satirlar:
        return []

    adimlar: list[dict] = []
    zaman = None
    gorulen: set[str] = set()      # bu baslik altinda gorulen adimlar
    for satir in satirlar:
        satir = satir.rstrip()
        b = _BASLIK.match(satir)
        if b:
            # saat:dakika (saniye ve salise gunlukte var, panelde gereksiz)
            _hm = ":".join(b.group(2).strip().split(":")[:2])
            zaman = f"{b.group(1)} {_hm}"
            gorulen = set()
            continue
        a = _ADIM.match(satir)
        if a:
            ham = a.group(1).strip().lower()
            # Bir adim ayni baslik altinda IKINCI kez goruluyorsa, basliksiz
            # yeni bir kosuma girilmis demektir (18.07.2026'dan sonra cron
            # ciktisinda baslik yok). Eski saati tasimak, yeni kosuma YANLIS
            # zaman atfetmek olurdu — canli gunlukte bu hata olculdu; zaman
            # bilerek dusurulur ve panel "—" basar.
            if ham in gorulen:
                zaman = None
            gorulen.add(ham)
            adimlar.append({"ad": ADIM_ADI.get(ham, a.group(1).strip()),
                            "ham": ham, "zaman": zaman, "ligler": [],
                            "kota": None, "hata": False})
            continue
        if not adimlar:
            continue
        cur = adimlar[-1]
        k = _KOTA.search(satir)
        if k:
            try:
                cur["kota"] = int(k.group(1))
            except ValueError:
                pass
        lg = _LIG.match(satir)
        if lg and len(cur["ligler"]) < 12:
            ozet = _KOTA.sub("", lg.group(3)).replace("()", "").strip(" (·")
            cur["ligler"].append({"lig": lg.group(1), "ozet": ozet.strip()})
        elif _HATA.search(satir):
            cur["hata"] = True
    return list(reversed(adimlar))[:limit]


def son_kota(path) -> int | None:
    """Gunlukteki EN SON 'kalan istek hakki' degeri (yoksa None).

    Panelin kota karti oncelikle veritabanindaki olcumu (odds_api.record_quota)
    kullanir; bu fonksiyon o yazim baslamadan onceki kosumlarin gunlugunden
    okumak icin yedektir.
    """
    for satir in reversed(_son_satirlar(Path(path))):
        k = _KOTA.search(satir)
        if k:
            try:
                return int(k.group(1))
            except ValueError:
                return None
    return None
