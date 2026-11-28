"""Panel fontlarini indirir ve self-host icin hazirlar.

NEDEN: app.py'deki `@import url(fonts.googleapis.com ...)` isteği Hakan'in
TELEFONUNDAN cikiyor. Split-tunnel VPN'de veya internetsiz ortamda istek
duser ve tipografi jenerik sans-serif'e iner — DESIGN.md §3.3'un tarif
ettigi gorunum kaybolur. Panel zaten WireGuard arkasinda calisiyor;
disariya tek bir istek birakmanin anlami yok.

NE YAPAR
  1. Google Fonts css2 ucundan DEGISKEN (variable) surumun @font-face
     bloklarini ceker — modern tarayici User-Agent'i ile, yoksa woff2
     yerine eski bicimler doner.
  2. Yalniz gereken alt kumeleri alir: latin + latin-ext. latin-ext SART —
     Turkce'nin ı/ğ/ş/İ karakterleri orada.
  3. woff2 dosyalarini static/fonts/ altina yazar.
  4. Ayni @font-face kurallarini, url'leri yerel statik yola cevirerek
     static/fonts/fonts.css'e yazar. app.py bu dosyayi okuyup CSS'in basina
     koyar; dosya yoksa Google @import'una zarifce duser.

DEGISKEN SURUM statik agirliklar yerine bilincli: CSS'te 400/500/600/650/700
kullaniliyor ve 650 yalnizca degisken fontta GERCEKTEN 650 olur (statikte
600 veya 700'e yuvarlanir). Dosya sayisi da 16'dan 4'e iner.

Yeniden calistirma: python arastirma/font_hazirla.py
"""
from __future__ import annotations

import pathlib
import re
import sys

import requests

KOK = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = KOK / "static" / "fonts"

# Modern tarayici UA olmadan Google woff2 DONDURMEZ (eski tarayici sanip
# truetype/eot verir) — bu satir isin kalbi.
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# (aile adi, css2 sorgusu, dosya oneki)
AILELER = [
    ("Inter", "Inter:wght@100..900", "inter"),
    ("JetBrains Mono", "JetBrains+Mono:wght@100..800", "jetbrains-mono"),
]
# panelde gereken alt kumeler — latin-ext Turkce icin ZORUNLU
ALT_KUMELER = {"latin", "latin-ext"}

BLOK = re.compile(
    r"/\*\s*([\w\-\[\]]+)\s*\*/\s*(@font-face\s*\{[^}]*\})", re.S)
URL = re.compile(r"url\((https://[^)]+\.woff2)\)")


def indir(aile: str, sorgu: str, onek: str) -> list[str]:
    css = requests.get(
        f"https://fonts.googleapis.com/css2?family={sorgu}&display=swap",
        headers={"User-Agent": UA}, timeout=30)
    css.raise_for_status()

    kurallar = []
    for alt_kume, blok in BLOK.findall(css.text):
        if alt_kume not in ALT_KUMELER:
            continue
        m = URL.search(blok)
        if not m:
            continue
        dosya = f"{onek}-{alt_kume}.woff2"
        veri = requests.get(m.group(1), headers={"User-Agent": UA}, timeout=60)
        veri.raise_for_status()
        (OUT_DIR / dosya).write_bytes(veri.content)
        print(f"  {aile:<15} {alt_kume:<10} {len(veri.content) / 1024:>6.1f} KB"
              f"  -> {dosya}")
        # url'yi Streamlit statik yoluna cevir; gerisi (weight araligi,
        # unicode-range, font-display) Google'in verdigi gibi kalir
        kurallar.append(URL.sub(f"url(app/static/fonts/{dosya})", blok).strip())
    if not kurallar:
        raise SystemExit(f"{aile}: hicbir alt kume alinamadi — css2 cikti bicimi "
                         "degismis olabilir")
    return kurallar


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    hepsi = ["/* Self-host edilmis panel fontlari — uretici:",
             "   arastirma/font_hazirla.py. ELLE DUZENLEME; betigi kosun. */"]
    for aile, sorgu, onek in AILELER:
        hepsi += indir(aile, sorgu, onek)
    (OUT_DIR / "fonts.css").write_text("\n".join(hepsi) + "\n", encoding="utf-8")

    toplam = sum(p.stat().st_size for p in OUT_DIR.glob("*.woff2"))
    print(f"\n{len(list(OUT_DIR.glob('*.woff2')))} woff2, "
          f"{toplam / 1024:.0f} KB -> {OUT_DIR}")
    print(f"kurallar -> {OUT_DIR / 'fonts.css'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
